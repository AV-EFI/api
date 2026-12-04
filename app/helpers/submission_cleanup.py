"""Retain and expire durable submission jobs."""

import asyncio
from datetime import UTC, datetime, timedelta
import logging

from ..core.config import settings
from ..core.db import get_async_session_maker
from .submission_store import SubmissionStore

log = logging.getLogger(__name__)


def _session_factory():
    return get_async_session_maker()()


def _cutoffs(now: datetime) -> tuple[datetime, datetime]:
    """Return the succeeded and failed retention cutoffs."""
    succeeded_before = now - timedelta(
        seconds=settings.SUBMISSION_RETENTION_SUCCEEDED_SECONDS
    )
    failed_before = now - timedelta(
        seconds=settings.SUBMISSION_RETENTION_FAILED_SECONDS
    )
    return succeeded_before, failed_before


async def cleanup_expired_jobs() -> int:
    """Delete terminal jobs whose retention period has elapsed."""
    succeeded_before, failed_before = _cutoffs(datetime.now(UTC))
    async with _session_factory() as db:
        deleted = await SubmissionStore(db).delete_expired_terminal_jobs(
            succeeded_before=succeeded_before,
            failed_before=failed_before,
            batch_size=settings.SUBMISSION_CLEANUP_BATCH_SIZE,
            max_batches=settings.SUBMISSION_CLEANUP_MAX_BATCHES_PER_RUN,
        )
    if deleted:
        log.info("Deleted %s expired submission jobs", deleted)
    return deleted


async def cleanup_loop() -> None:
    """Periodically expire terminal submission jobs."""
    if not settings.SUBMISSION_CLEANUP_ENABLED:
        return

    interval = max(settings.SUBMISSION_CLEANUP_INTERVAL_SECONDS, 1)
    log.info("Starting submission cleanup loop (interval: %ss)", interval)
    while True:
        try:
            await cleanup_expired_jobs()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Submission cleanup failed")
        await asyncio.sleep(interval)


def start_cleanup_task() -> asyncio.Task[None] | None:
    """Start the cleanup loop when retention is enabled."""
    if not settings.SUBMISSION_CLEANUP_ENABLED:
        return None
    return asyncio.create_task(cleanup_loop())
