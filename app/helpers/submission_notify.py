"""Wake the submission worker when a job is accepted.

The worker polls the queue anyway. A notification only shortens the
delay between acceptance and the claim, so every failure here degrades
to polling instead of stopping the worker.
"""

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

#: Channel used for new-submission notifications. LISTEN and NOTIFY
#: must agree, so it is not configurable.
SUBMISSION_NOTIFY_CHANNEL = "submission_jobs"


async def notify_new_job(db: AsyncSession) -> None:
    """Notify listeners about a job inserted in the current transaction.

    PostgreSQL delivers the notification when the transaction commits,
    so a rejected or rolled back submission is never announced.
    """
    await db.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": SUBMISSION_NOTIFY_CHANNEL, "payload": ""},
    )
