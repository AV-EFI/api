"""Wake the submission worker when a job is accepted.

The worker polls the queue anyway. A notification only shortens the
delay between acceptance and the claim, so every failure here degrades
to polling instead of stopping the worker.
"""

import asyncio
import contextlib
import logging
import time

import asyncpg
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import settings

log = logging.getLogger(__name__)

#: Channel used for new-submission notifications. LISTEN and NOTIFY
#: must agree, so it is not configurable.
SUBMISSION_NOTIFY_CHANNEL = "submission_jobs"

#: Upper bound for the delay between listener reconnection attempts.
_RECONNECT_CAP_SECONDS = 60.0


def asyncpg_dsn(url: str) -> str:
    """Return a plain asyncpg DSN for a SQLAlchemy database URL."""
    return (
        make_url(url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )


async def notify_new_job(db: AsyncSession) -> None:
    """Notify listeners about a job inserted in the current transaction.

    PostgreSQL delivers the notification when the transaction commits,
    so a rejected or rolled back submission is never announced.
    """
    await db.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": SUBMISSION_NOTIFY_CHANNEL, "payload": ""},
    )


class JobWaiter:
    """Wait for a new-submission notification, falling back to polling.

    The waiter owns one dedicated connection so that LISTEN does not
    consume or disturb a pooled SQLAlchemy connection. Connection
    problems are logged and retried with a capped backoff; ``wait``
    always returns, so the worker keeps polling.
    """

    def __init__(self, *, dsn: str | None = None):
        self._dsn = dsn
        self._connection: asyncpg.Connection | None = None
        self._events: asyncio.Queue[None] = asyncio.Queue()
        self._retry_at = 0.0
        self._failures = 0

    async def wait(self, timeout: float) -> bool:
        """Wait up to ``timeout`` seconds for a queued submission.

        Returns True when a notification arrived, and False on timeout
        or while the listener is unavailable.
        """
        if await self._ensure_connection() is None:
            await asyncio.sleep(timeout)
            return False
        try:
            await asyncio.wait_for(self._events.get(), timeout)
        except TimeoutError:
            return False
        return True

    async def close(self) -> None:
        """Close the listener connection, if one is open."""
        connection, self._connection = self._connection, None
        if connection is not None:
            await connection.close()

    async def _ensure_connection(self) -> "asyncpg.Connection | None":
        """Return an open listener connection, connecting if needed."""
        if self._connection is not None:
            if not self._connection.is_closed():
                return self._connection
            log.warning("Submission notification listener disconnected")
            self._connection = None
        if time.monotonic() < self._retry_at:
            return None
        connection = None
        try:
            dsn = self._dsn or asyncpg_dsn(settings.DATABASE_URL)
            connection = await asyncpg.connect(dsn)
            await connection.add_listener(
                SUBMISSION_NOTIFY_CHANNEL, self._on_notify
            )
        except Exception as exc:  # noqa: BLE001 - polling must survive
            if connection is not None:
                with contextlib.suppress(Exception):
                    await connection.close()
            self._failures += 1
            delay = min(
                settings.SUBMISSION_WORKER_POLL_SECONDS
                * 2 ** (self._failures - 1),
                _RECONNECT_CAP_SECONDS,
            )
            self._retry_at = time.monotonic() + delay
            log.warning(
                "Cannot listen for submission notifications; polling for"
                " %ss: %s",
                delay,
                type(exc).__name__,
            )
            return None
        self._failures = 0
        self._connection = connection
        log.info(
            "Listening for submission notifications on %s",
            SUBMISSION_NOTIFY_CHANNEL,
        )
        return connection

    def _on_notify(self, connection, pid, channel, payload) -> None:
        """Queue one wake-up for the worker loop."""
        self._events.put_nowait(None)
