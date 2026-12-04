"""Retention cleanup against a live PostgreSQL database."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.helpers import submission_cleanup
from app.helpers.submission_cleanup import cleanup_expired_jobs
from app.helpers.submission_store import SubmissionStore
from app.models.submission import (
    SubmissionJob,
    SubmissionJournalEntry,
    SubmissionPidPlan,
)

pytestmark = pytest.mark.postgres


def run(coro):
    """Run one async scenario."""
    return asyncio.run(coro)


async def _create(maker, token: str) -> None:
    async with maker() as db:
        await SubmissionStore(db).create_queued_job(
            token=token,
            submitter_principal="SDK",
            provider_handle="21.11155/SDK",
            prefix="21.11155",
            issuer_profile={"has_issuer_name": "X", "has_issuer_id": "Y"},
            payload=[{"category": "avefi:WorkVariant"}],
            payload_digest="d" * 64,
            record_count=1,
            normalisation_count=0,
            payload_bytes=100,
        )


async def _mark(
    maker,
    token: str,
    status: str,
    *,
    finished_at: datetime | None,
    with_children: bool = True,
) -> None:
    async with maker() as db:
        await db.execute(
            update(SubmissionJob)
            .where(SubmissionJob.token == token)
            .values(
                status=status,
                finished_at=finished_at,
                lease_expires_at=None,
                next_attempt_at=None,
            )
        )
        if with_children:
            db.add(
                SubmissionJournalEntry(
                    submission_token=token,
                    sequence=1,
                    outcome="succeeded",
                    created_at=finished_at or datetime.now(UTC),
                )
            )
            db.add(
                SubmissionPidPlan(
                    submission_token=token,
                    identifier_category="avefi:LocalResource",
                    identifier_id="local-1",
                    planned_pid="21.11155/PLANNED",
                    created_at=finished_at or datetime.now(UTC),
                )
            )
        await db.commit()


async def _exists(maker, token: str) -> bool:
    async with maker() as db:
        return await db.get(SubmissionJob, token) is not None


async def _child_tokens(maker) -> set[str]:
    async with maker() as db:
        journal = set(
            (
                await db.execute(
                    select(SubmissionJournalEntry.submission_token)
                )
            ).scalars()
        )
        plan = set(
            (
                await db.execute(select(SubmissionPidPlan.submission_token))
            ).scalars()
        )
    return journal | plan


def test_cleanup_expires_only_terminal_jobs_past_retention(
    postgres_url, monkeypatch
):
    now = datetime.now(UTC)
    monkeypatch.setattr(
        settings, "SUBMISSION_RETENTION_SUCCEEDED_SECONDS", 30 * 24 * 60 * 60
    )
    monkeypatch.setattr(
        settings, "SUBMISSION_RETENTION_FAILED_SECONDS", 90 * 24 * 60 * 60
    )

    async def scenario():
        engine = create_async_engine(postgres_url, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(submission_cleanup, "_session_factory", maker)
        try:
            await _create(maker, "old-succeeded")
            await _create(maker, "old-failed")
            await _create(maker, "recent-succeeded")
            await _create(maker, "recent-failed")
            await _create(maker, "old-queued")
            await _create(maker, "old-running")
            await _create(maker, "terminal-null-finished")

            await _mark(
                maker,
                "old-succeeded",
                "succeeded",
                finished_at=now - timedelta(days=31),
            )
            await _mark(
                maker,
                "old-failed",
                "failed",
                finished_at=now - timedelta(days=91),
            )
            await _mark(
                maker,
                "recent-succeeded",
                "succeeded",
                finished_at=now - timedelta(days=29),
            )
            await _mark(
                maker,
                "recent-failed",
                "failed",
                finished_at=now - timedelta(days=89),
            )
            await _mark(
                maker,
                "old-running",
                "running",
                finished_at=None,
            )
            async with maker() as db:
                await db.execute(
                    update(SubmissionJob)
                    .where(SubmissionJob.token == "old-running")
                    .values(
                        lease_expires_at=now + timedelta(hours=1),
                    )
                )
                await db.commit()
            await _mark(
                maker,
                "terminal-null-finished",
                "failed",
                finished_at=None,
                with_children=False,
            )

            deleted = await cleanup_expired_jobs()

            assert deleted == 2
            assert await _exists(maker, "old-succeeded") is False
            assert await _exists(maker, "old-failed") is False
            for token in (
                "recent-succeeded",
                "recent-failed",
                "old-queued",
                "old-running",
                "terminal-null-finished",
            ):
                assert await _exists(maker, token) is True

            tokens = await _child_tokens(maker)
            assert "old-succeeded" not in tokens
            assert "old-failed" not in tokens
            assert "recent-succeeded" in tokens
            assert "recent-failed" in tokens
        finally:
            await engine.dispose()

    run(scenario())
