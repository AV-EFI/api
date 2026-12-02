import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.helpers.submission_notify import (
    SUBMISSION_NOTIFY_CHANNEL,
    JobWaiter,
    asyncpg_dsn,
    notify_new_job,
)


def _connection():
    connection = MagicMock()
    connection.is_closed.return_value = False
    connection.add_listener = AsyncMock()
    connection.close = AsyncMock()
    return connection


def _waiter(connection=None):
    connection = connection or _connection()
    connect = AsyncMock(return_value=connection)
    patcher = patch(
        "app.helpers.submission_notify.asyncpg.connect", new=connect
    )
    return connection, connect, patcher


def test_asyncpg_dsn_strips_the_sqlalchemy_driver():
    assert (
        asyncpg_dsn("postgresql+asyncpg://u:p@h:5432/db")
        == "postgresql://u:p@h:5432/db"
    )


def test_notify_new_job_sends_the_channel_and_empty_payload():
    db = MagicMock()
    db.execute = AsyncMock()

    asyncio.run(notify_new_job(db))

    db.execute.assert_awaited_once()
    statement, params = db.execute.await_args.args
    assert "pg_notify" in str(statement)
    assert params == {"channel": SUBMISSION_NOTIFY_CHANNEL, "payload": ""}


def test_wait_returns_true_when_notified():
    async def scenario():
        connection, _, patcher = _waiter()
        with patcher:
            waiter = JobWaiter(dsn="postgresql://u@h/db")
            assert await waiter.wait(0.01) is False

            callback = connection.add_listener.await_args.args[1]
            callback(connection, 1, SUBMISSION_NOTIFY_CHANNEL, "")

            assert await waiter.wait(0.01) is True

    asyncio.run(scenario())


def test_wait_returns_false_on_timeout():
    async def scenario():
        _, _, patcher = _waiter()
        with patcher:
            waiter = JobWaiter(dsn="postgresql://u@h/db")
            assert await waiter.wait(0.01) is False

    asyncio.run(scenario())


def test_wait_falls_back_to_sleeping_when_connect_fails():
    async def scenario():
        connect = AsyncMock(side_effect=OSError("no route to host"))
        sleeps = []

        async def sleep(seconds):
            sleeps.append(seconds)

        with (
            patch(
                "app.helpers.submission_notify.asyncpg.connect", new=connect
            ),
            patch("app.helpers.submission_notify.asyncio.sleep", new=sleep),
        ):
            waiter = JobWaiter(dsn="postgresql://u@h/db")
            assert await waiter.wait(2) is False
            assert await waiter.wait(2) is False

        assert sleeps == [2, 2]
        connect.assert_awaited_once()

    asyncio.run(scenario())


def test_wait_closes_a_connection_that_fails_to_subscribe():
    async def scenario():
        connection = _connection()
        connection.add_listener.side_effect = RuntimeError("subscribe failed")
        connect = AsyncMock(return_value=connection)
        sleeps = []

        async def sleep(seconds):
            sleeps.append(seconds)

        with (
            patch(
                "app.helpers.submission_notify.asyncpg.connect", new=connect
            ),
            patch("app.helpers.submission_notify.asyncio.sleep", new=sleep),
        ):
            waiter = JobWaiter(dsn="postgresql://u@h/db")
            assert await waiter.wait(1) is False

        connection.close.assert_awaited_once()

    asyncio.run(scenario())


def test_close_closes_the_listener_once():
    async def scenario():
        connection, _, patcher = _waiter()
        with patcher:
            waiter = JobWaiter(dsn="postgresql://u@h/db")
            await waiter.wait(0.01)

            await waiter.close()
            connection.close.assert_awaited_once()

            await waiter.close()
            connection.close.assert_awaited_once()

    asyncio.run(scenario())


def test_wait_reconnects_after_the_listener_closes():
    async def scenario():
        first = _connection()
        second = _connection()
        connect = AsyncMock(side_effect=[first, second])
        with patch(
            "app.helpers.submission_notify.asyncpg.connect", new=connect
        ):
            waiter = JobWaiter(dsn="postgresql://u@h/db")
            await waiter.wait(0.01)

            first.is_closed.return_value = True
            await waiter.wait(0.01)

        assert connect.await_count == 2

    asyncio.run(scenario())
