import asyncio
from dataclasses import dataclass
import hashlib
import json
import logging
from typing import Annotated
import uuid

from avefi_validate import FileCheck, NormalisationResult
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import settings
from ..core.db import get_db
from ..core.jsoncodec import dumpb
from ..helpers.submission_auth import (
    InvalidSubmissionCredentials,
    SubmissionAuthUnavailable,
    SubmissionAuthUnexpected,
    SubmissionIdentity,
    require_service_credentials,
    resolve_submission_identity,
)
from ..helpers.submission_payload import raw_record_count
from ..helpers.submission_store import QueueLimitReached, SubmissionStore
from ..helpers.submission_validation import (
    check_submission,
    invalid_envelope,
    normalise_payload,
    rejection_envelope,
    validation_fingerprint,
)
from ..models.submission import SubmissionJob
from ..schemas.meta import ValidationFingerprint
from ..schemas.submissions import (
    SubmissionAccepted,
    SubmissionJournalEntry,
    SubmissionJournalPage,
    SubmissionNormalisation,
    SubmissionStatus,
    SubmissionValidated,
)

log = logging.getLogger(__name__)
router = APIRouter()

_basic = HTTPBasic(auto_error=False)


def _deny() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Basic"},
    )


async def get_submission_identity(
    credentials: Annotated[HTTPBasicCredentials | None, Depends(_basic)],
) -> SubmissionIdentity:
    """Resolve and authenticate a submission principal from Basic Auth."""
    if credentials is None:
        raise _deny()
    try:
        return await asyncio.to_thread(
            resolve_submission_identity,
            credentials.username,
            credentials.password,
        )
    except InvalidSubmissionCredentials:
        raise _deny() from None
    except SubmissionAuthUnavailable:
        raise HTTPException(
            status_code=503, detail="Service Unavailable"
        ) from None
    except SubmissionAuthUnexpected:
        raise HTTPException(
            status_code=500, detail="Internal Server Error"
        ) from None


Identity = Annotated[SubmissionIdentity, Depends(get_submission_identity)]
Session = Annotated[AsyncSession, Depends(get_db)]


def _store(db: AsyncSession) -> SubmissionStore:
    return SubmissionStore(db)


def _to_job_status(
    job: SubmissionJob, completed: int, failed: int
) -> SubmissionStatus:
    def ts(value) -> int | None:
        return int(value.timestamp()) if value else None

    return SubmissionStatus(
        token=job.token,
        status=job.status,
        record_count=job.record_count,
        completed_operations=completed,
        failed_operations=failed,
        created_at=ts(job.created_at),
        started_at=ts(job.started_at),
        finished_at=ts(job.finished_at),
        updated_at=ts(job.updated_at),
        failure_code=job.failure_code,
        failure_message=job.failure_message,
    )


@dataclass(frozen=True)
class PreparedSubmission:
    """Normalised payload and validation outcome for one request."""

    normalised: NormalisationResult
    payload: bytes
    check: FileCheck


async def _prepare_submission(
    request: Request,
) -> PreparedSubmission | JSONResponse:
    """Read, normalise and validate a submission body.

    A JSON response is returned when the body is rejected; exceeding
    the body limit raises ``413``.
    """
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > settings.SUBMISSION_MAX_BODY_BYTES:
                raise HTTPException(
                    status_code=413, detail="Payload Too Large"
                )
        except ValueError:
            pass

    raw = await request.body()
    if len(raw) > settings.SUBMISSION_MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Payload Too Large")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return JSONResponse(
            status_code=422, content=rejection_envelope("Invalid JSON")
        )

    if raw_record_count(data) > settings.SUBMISSION_MAX_RECORDS:
        return JSONResponse(
            status_code=422,
            content=rejection_envelope("Record limit exceeded"),
        )

    normalised = normalise_payload(data)
    payload = dumpb(normalised.document)

    check = await asyncio.to_thread(check_submission, payload)
    if not check.report.passed:
        return JSONResponse(
            status_code=422, content=invalid_envelope(check.report)
        )

    return PreparedSubmission(
        normalised=normalised, payload=payload, check=check
    )


@router.post(
    "",
    response_model=SubmissionAccepted,
    status_code=202,
    summary="Submit a chunk of AVefi records",
)
async def create_submission(
    identity: Identity,
    db: Session,
    request: Request,
):
    try:
        await asyncio.to_thread(require_service_credentials, identity.prefix)
    except SubmissionAuthUnavailable:
        raise HTTPException(
            status_code=503, detail="Service Unavailable"
        ) from None

    prepared = await _prepare_submission(request)
    if isinstance(prepared, JSONResponse):
        return prepared

    normalised = prepared.normalised
    stored_payload = prepared.payload
    check = prepared.check

    store = _store(db)
    token = str(uuid.uuid4())
    try:
        await store.create_queued_job(
            token=token,
            submitter_principal=identity.submitter_principal,
            provider_handle=identity.provider_handle,
            prefix=identity.prefix,
            issuer_profile=identity.profile,
            payload=normalised.document,
            payload_digest=hashlib.sha256(stored_payload).hexdigest(),
            record_count=len(check.records),
            normalisation_count=len(normalised.changes),
            validation_fingerprint=validation_fingerprint(),
            payload_bytes=len(stored_payload),
        )
    except QueueLimitReached:
        raise HTTPException(
            status_code=409, detail="Provider queue limit reached"
        ) from None

    return SubmissionAccepted(
        token=token,
        status="queued",
        status_url=f"/rest/v1/submissions/{token}",
        normalisation_count=len(normalised.changes),
        normalisations=[
            SubmissionNormalisation(**change.to_dict())
            for change in normalised.changes
        ],
    )


@router.post(
    "/validate",
    response_model=SubmissionValidated,
    summary="Validate AVefi records without queueing them",
)
async def validate_submission(request: Request):
    """Run intake validation without enqueueing a job."""
    prepared = await _prepare_submission(request)
    if isinstance(prepared, JSONResponse):
        return prepared

    check = prepared.check
    return SubmissionValidated(
        record_count=len(check.records),
        normalisation_count=len(prepared.normalised.changes),
        normalisations=[
            SubmissionNormalisation(**change.to_dict())
            for change in prepared.normalised.changes
        ],
        validator=ValidationFingerprint(**validation_fingerprint()),
    )


async def _authorized_job(
    store: SubmissionStore, token: str, identity: SubmissionIdentity
) -> SubmissionJob:
    job = await store.get_job(token)
    if job is None:
        raise HTTPException(status_code=404, detail="Not found")
    if (
        job.authentication_method != "basic"
        or job.submitter_principal != identity.submitter_principal
    ):
        raise _deny()
    return job


@router.get(
    "/{token}",
    response_model=SubmissionStatus,
    summary="Read submission status",
)
async def submission_status(
    token: str,
    identity: Identity,
    db: Session,
):
    store = _store(db)
    job = await _authorized_job(store, token, identity)
    completed, failed = await store.get_journal_counts(token)
    return _to_job_status(job, completed, failed)


@router.get(
    "/{token}/journal",
    response_model=SubmissionJournalPage,
    summary="Read the submission journal with cursor pagination",
)
async def submission_journal(
    token: str,
    identity: Identity,
    db: Session,
    after: int = 0,
    limit: int = settings.SUBMISSION_JOURNAL_PAGE_SIZE,
):
    store = _store(db)
    await _authorized_job(store, token, identity)
    page_size = max(1, min(limit, settings.SUBMISSION_JOURNAL_PAGE_SIZE))
    entries = await store.get_journal(token, after=after, limit=page_size)

    def ts(value) -> int | None:
        return int(value.timestamp()) if value else None

    return SubmissionJournalPage(
        entries=[
            SubmissionJournalEntry(
                sequence=entry.sequence,
                outcome=entry.outcome,
                action=entry.action,
                pid=entry.pid,
                local_id=entry.local_id,
                record_type=entry.record_type,
                error_code=entry.error_code,
                error_message=entry.error_message,
                created_at=ts(entry.created_at),
            )
            for entry in entries
        ],
        next_after=(
            entries[-1].sequence if len(entries) == page_size else None
        ),
    )
