import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.helpers.submission_notify import (
    JobWaiter,
    asyncpg_dsn,
    notify_new_job,
)
from app.helpers.submission_store import SubmissionStore

pytestmark = pytest.mark.postgres


def run(coro):
    return asyncio.run(coro)


async def _create(maker, token: str = "job-1"):
    async with maker() as db:
        await SubmissionStore(db).create_queued_job(
            token=token,
            submitter_principal="SDK",
            provider_handle="21.11155/A",
            prefix="21.11155",
            issuer_profile={"has_issuer_name": "X", "has_issuer_id": "Y"},
            payload=[{"category": "avefi:WorkVariant"}],
            payload_digest="d" * 64,
            record_count=1,
            normalisation_count=0,
            payload_bytes=100,
        )


def test_created_job_notifies_a_listener(postgres_url):
    async def scenario():
        engine = create_async_engine(postgres_url, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        waiter = JobWaiter(dsn=asyncpg_dsn(postgres_url))
        try:
            assert await waiter.wait(0.2) is False

            await _create(maker, "job-1")

            assert await waiter.wait(5) is True
        finally:
            await waiter.close()
            await engine.dispose()

    run(scenario())


def test_rolled_back_notification_is_not_delivered(postgres_url):
    async def scenario():
        engine = create_async_engine(postgres_url, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        waiter = JobWaiter(dsn=asyncpg_dsn(postgres_url))
        try:
            assert await waiter.wait(0.2) is False

            async with maker() as db:
                await notify_new_job(db)
                await db.rollback()

            assert await waiter.wait(0.5) is False
        finally:
            await waiter.close()
            await engine.dispose()

    run(scenario())
