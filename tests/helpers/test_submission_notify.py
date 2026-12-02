import asyncio
from unittest.mock import AsyncMock, MagicMock

from app.helpers.submission_notify import (
    SUBMISSION_NOTIFY_CHANNEL,
    notify_new_job,
)


def test_notify_new_job_sends_the_channel_and_empty_payload():
    db = MagicMock()
    db.execute = AsyncMock()

    asyncio.run(notify_new_job(db))

    db.execute.assert_awaited_once()
    statement, params = db.execute.await_args.args
    assert "pg_notify" in str(statement)
    assert params == {"channel": SUBMISSION_NOTIFY_CHANNEL, "payload": ""}
