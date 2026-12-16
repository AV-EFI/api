"""Validate submitted records with the packaged AVefi validator."""

from functools import lru_cache
import logging
from typing import Any

from avefi_schema import model_pydantic_v2 as efi
from avefi_validate import (
    REPORT_CONTRACT_VERSION,
    CheckResult,
    FileCheck,
    FileReport,
    NormalisationResult,
    check_bytes,
    get_schema_validator,
    load_schema,
    normalise_document,
    pass_checks,
    schema_fingerprint,
)

from app.core.config import settings

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _validator():
    """Return the packaged schema validator, built once per process."""
    return get_schema_validator()


@lru_cache(maxsize=1)
def _schema_document() -> dict:
    """Return the packaged JSON Schema, loaded once per process."""
    return load_schema()


def normalise_payload(data: Any) -> NormalisationResult:
    """Return the payload with safe schema repairs applied."""
    return normalise_document(data, schema=_schema_document())


@lru_cache(maxsize=1)
def validation_fingerprint() -> dict:
    """Return the validator and schema identity recorded on jobs."""
    return {
        **schema_fingerprint(),
        "report_contract": REPORT_CONTRACT_VERSION,
    }


def check_records(
    records: list[efi.MovingImageRecord],
) -> CheckResult:
    """Run the full submission rules against already-parsed records."""
    return pass_checks(
        records,
        _validator(),
        placeholder_issuer_id=settings.SUBMISSION_PLACEHOLDER_ISSUER_ID,
    )


def check_submission(raw: bytes) -> FileCheck:
    """Check a normalised submission payload as a file.

    Unlike :func:`check_records`, this parses the payload tolerantly, so
    an item that cannot be decoded becomes a ``record.unparseable``
    diagnostic instead of aborting the whole check. Nothing is removed:
    ``repair`` is off, so invalid records and their dependants are only
    reported.
    """
    return check_bytes(
        raw,
        name="<submission>",
        schema_validator=_validator(),
        repair=False,
        normalise=False,
        placeholder_issuer_id=settings.SUBMISSION_PLACEHOLDER_ISSUER_ID,
    )


def invalid_envelope(result: CheckResult | FileReport) -> dict:
    """Return the 422 body for records the validator rejected."""
    limit = settings.SUBMISSION_VALIDATION_MAX_DIAGNOSTICS
    diagnostics = [diagnostic.to_dict() for diagnostic in result.diagnostics]
    return {
        "detail": "Submission contains invalid AVefi records",
        "invalid": result.invalid,
        "dependants": result.dependants,
        "truncated": len(diagnostics) > limit,
        "validator": validation_fingerprint(),
        "diagnostics": diagnostics[:limit],
    }


def rejection_envelope(detail: str) -> dict:
    """Return the flat 422 body for a request rejected before validation."""
    return {
        "detail": detail,
        "invalid": 0,
        "dependants": 0,
        "truncated": False,
        "validator": validation_fingerprint(),
        "diagnostics": [],
    }
