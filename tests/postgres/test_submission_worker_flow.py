"""End-to-end worker runs against a live PostgreSQL database."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from avefi_schema import model_pydantic_v2 as efi
from httpx2 import ConnectError
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import worker
from app.helpers.submission_store import SubmissionStore
from app.models.submission import SubmissionJob

pytestmark = pytest.mark.postgres

CLAIM = {
    "lease_seconds": 300,
    "max_attempts": 3,
    "retry_base_seconds": 10,
    "retry_cap_seconds": 600,
}


def run(coro):
    """Run one async scenario."""
    return asyncio.run(coro)


def _local(identifier):
    return {"category": "avefi:LocalResource", "id": identifier}


def _records():
    """Return a work/manifestation/item hierarchy."""
    return [
        {
            "category": "avefi:WorkVariant",
            "type": "Monographic",
            "has_primary_title": {
                "type": "PreferredTitle",
                "has_name": "Test",
            },
            "has_identifier": [_local("w1")],
        },
        {
            "category": "avefi:Manifestation",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("m1")],
            "is_manifestation_of": [_local("w1")],
        },
        {
            "category": "avefi:Item",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("i1")],
            "is_item_of": _local("m1"),
        },
    ]


def _maker(url):
    engine = create_async_engine(url, poolclass=NullPool)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


class FakeClient:
    """Handle client stand-in that records and replays records."""

    def __init__(self, fail=None):
        self.calls = []
        self.records = {}
        self.fail = fail

    def __enter__(self):
        """Return the client used as a context manager."""
        return self

    def __exit__(self, *exc_info):
        """Let exceptions propagate out of the client context."""
        return False

    def _call(self, operation, pid, record):
        self.calls.append((operation, pid, record))
        if self.fail is not None:
            self.fail(operation, pid, record)

    def create(self, record, pid=None):
        self._call("CREATE", pid, record)
        self.records[pid] = record
        return ("PUT", pid)

    def update(self, pid, record):
        self._call("UPDATE", pid, record)
        self.records[pid] = record
        return ("PUT", pid)

    def get(self, pid):
        self._call("GET", pid, self.records.get(pid))
        return ("GET", pid)

    def efi_from_response(self, response, unvalidated_json=False):
        _, pid = response
        record = self.records[pid]
        if not any(
            identifier.id == pid
            for identifier in record.has_identifier
            if isinstance(identifier, efi.AVefiResource)
        ):
            record.has_identifier.append(efi.AVefiResource(id=pid))
        if unvalidated_json:
            return pid, record.model_dump(mode="json", exclude_none=True)
        return pid, record


async def _create(maker):
    records = _records()
    async with maker() as db:
        await SubmissionStore(db).create_queued_job(
            token="job-1",
            submitter_principal="SDK",
            provider_handle="21.11155/SDK",
            prefix="21.11155",
            issuer_profile={"has_issuer_name": "X", "has_issuer_id": "Y"},
            payload=records,
            payload_digest="d" * 64,
            record_count=len(records),
            normalisation_count=0,
            payload_bytes=100,
        )


async def _claim(maker, worker_id):
    async with maker() as db:
        job = await SubmissionStore(db).claim_job(worker_id=worker_id, **CLAIM)
        if job is None:
            return None
        return {
            "token": job.token,
            "worker_id": worker_id,
            "prefix": job.prefix,
            "issuer_profile": job.issuer_profile,
            "payload": job.payload,
        }


async def _run(maker, client, job):
    with (
        patch.object(worker, "_session_factory", maker),
        patch.object(worker, "create_service_client", return_value=client),
    ):
        await asyncio.to_thread(
            worker._run_job, job, asyncio.get_running_loop()
        )


async def _job(maker):
    async with maker() as db:
        return await db.get(SubmissionJob, "job-1")


async def _journal(maker):
    async with maker() as db:
        return await SubmissionStore(db).get_all_journal_entries("job-1")


async def _plan(maker):
    async with maker() as db:
        return await SubmissionStore(db).get_pid_plan("job-1")


async def _make_eligible(maker):
    async with maker() as db:
        await db.execute(
            update(SubmissionJob)
            .where(SubmissionJob.token == "job-1")
            .values(next_attempt_at=(datetime.now(UTC) - timedelta(seconds=1)))
        )
        await db.commit()


def test_worker_completes_a_submission(postgres_url):
    async def scenario():
        engine, maker = _maker(postgres_url)
        client = FakeClient()
        try:
            await _create(maker)
            job = await _claim(maker, "worker-1")
            assert job is not None

            await _run(maker, client, job)

            stored = await _job(maker)
            entries = await _journal(maker)
            plan = await _plan(maker)
        finally:
            await engine.dispose()

        assert stored.status == "succeeded"
        assert stored.finished_at is not None
        assert stored.failure_code is None
        assert stored.attempt_count == 1
        assert [entry.sequence for entry in entries] == [1, 2, 3, 4]
        assert [entry.outcome for entry in entries] == ["succeeded"] * 4
        assert [entry.action for entry in entries] == [
            "CREATE",
            "CREATE",
            "CREATE",
            "UPDATE",
        ]
        assert [entry.local_id for entry in entries] == [
            "w1",
            "m1",
            "i1",
            "m1",
        ]
        assert [entry.record_type for entry in entries] == [
            "WorkVariant",
            "Manifestation",
            "Item",
            "Manifestation",
        ]
        assert len(plan) == 3

    run(scenario())


def test_worker_retries_and_skips_completed_tasks(postgres_url):
    async def scenario():
        engine, maker = _maker(postgres_url)
        failed = []

        def fail_on_first_item_create(operation, pid, record):
            if (
                operation == "CREATE"
                and isinstance(record, efi.Item)
                and not failed
            ):
                failed.append(pid)
                raise ConnectError("handle unavailable")

        client = FakeClient(fail=fail_on_first_item_create)
        try:
            await _create(maker)
            first = await _claim(maker, "worker-1")
            assert first is not None

            await _run(maker, client, first)

            after_first = await _job(maker)
            first_entries = await _journal(maker)
            assert after_first.status == "queued"
            assert after_first.next_attempt_at is not None

            await _make_eligible(maker)
            second = await _claim(maker, "worker-2")
            assert second is not None

            await _run(maker, client, second)

            stored = await _job(maker)
            entries = await _journal(maker)
            plan = await _plan(maker)
        finally:
            await engine.dispose()

        assert [entry.outcome for entry in first_entries] == [
            "succeeded",
            "succeeded",
            "failed",
        ]
        assert first_entries[-1].error_code == "dependency_unavailable"

        assert stored.status == "succeeded"
        assert stored.attempt_count == 2
        assert [entry.outcome for entry in entries] == [
            "succeeded",
            "succeeded",
            "failed",
            "succeeded",
            "succeeded",
        ]
        assert [entry.action for entry in entries] == [
            "CREATE",
            "CREATE",
            "CREATE",
            "CREATE",
            "UPDATE",
        ]
        assert len(plan) == 3

        item_calls = [
            call
            for call in client.calls
            if call[0] == "CREATE" and isinstance(call[2], efi.Item)
        ]
        assert len(item_calls) == 2
        assert item_calls[0][1] == item_calls[1][1]

    run(scenario())


def test_worker_fails_terminal_payload_errors(postgres_url):
    async def scenario():
        engine, maker = _maker(postgres_url)

        def reject(operation, pid, record):
            raise ValueError("handle is not KIP compliant")

        client = FakeClient(fail=reject)
        try:
            await _create(maker)
            job = await _claim(maker, "worker-1")
            assert job is not None

            await _run(maker, client, job)

            stored = await _job(maker)
            entries = await _journal(maker)
        finally:
            await engine.dispose()

        assert stored.status == "failed"
        assert stored.failure_code == "invalid_payload"
        assert stored.failure_message == "Submission payload is invalid"
        assert stored.finished_at is not None
        assert len(entries) == 1
        assert entries[0].outcome == "failed"
        assert entries[0].action == "CREATE"
        assert entries[0].error_code == "invalid_payload"
        assert entries[0].error_message == "Submission payload is invalid"

    run(scenario())
