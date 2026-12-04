"""Retention cutoffs and cleanup task gating."""

import asyncio
from datetime import UTC, datetime, timedelta

from app.core.config import settings
from app.helpers.submission_cleanup import (
    _cutoffs,
    cleanup_loop,
    start_cleanup_task,
)


def test_cutoffs_follow_the_configured_retention(monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr(
        settings, "SUBMISSION_RETENTION_SUCCEEDED_SECONDS", 30 * 24 * 60 * 60
    )
    monkeypatch.setattr(
        settings, "SUBMISSION_RETENTION_FAILED_SECONDS", 90 * 24 * 60 * 60
    )

    succeeded_before, failed_before = _cutoffs(now)

    assert succeeded_before == now - timedelta(days=30)
    assert failed_before == now - timedelta(days=90)


def test_start_cleanup_task_is_disabled(monkeypatch):
    monkeypatch.setattr(settings, "SUBMISSION_CLEANUP_ENABLED", False)

    assert start_cleanup_task() is None


def test_cleanup_loop_returns_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "SUBMISSION_CLEANUP_ENABLED", False)

    asyncio.run(cleanup_loop())
