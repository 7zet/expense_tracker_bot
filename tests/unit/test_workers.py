import pytest

from app.services import DraftService
from app.workers import jobs, stt
from app.workers.common import JOBS_QUEUE, STT_QUEUE


async def test_heartbeat_task() -> None:
    assert await jobs.heartbeat({"job_id": "x"}, note="hi") == "pong:hi"


async def test_stt_heartbeat_task() -> None:
    assert await stt.stt_heartbeat({}) == "stt:pong"


def test_workers_use_separate_queues() -> None:
    assert JOBS_QUEUE != STT_QUEUE
    assert jobs.WorkerSettings.queue_name == JOBS_QUEUE
    assert stt.WorkerSettings.queue_name == STT_QUEUE
    assert jobs.heartbeat in jobs.WorkerSettings.functions


def test_jobs_worker_has_draft_cleanup_cron() -> None:
    assert jobs.cleanup_expired_drafts in jobs.WorkerSettings.functions
    [cron] = [
        c for c in jobs.WorkerSettings.cron_jobs if c.coroutine is jobs.cleanup_expired_drafts
    ]
    assert cron.minute == 7
    assert cron.run_at_startup


async def test_cleanup_task_commits(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock, MagicMock

    session = AsyncMock()
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=None)
    expire = AsyncMock(return_value=3)
    monkeypatch.setattr(DraftService, "expire_stale", expire)

    assert await jobs.cleanup_expired_drafts({"session_factory": factory}) == 3
    session.commit.assert_awaited_once()


def test_stt_worker_settings() -> None:
    from app.workers.common import TRANSCRIBE_JOB

    assert stt.transcribe in stt.WorkerSettings.functions
    assert stt.transcribe.__name__ == TRANSCRIBE_JOB
    assert stt.WorkerSettings.max_jobs == 2
    assert stt.WorkerSettings.job_timeout > stt.TRANSCRIBE_TIMEOUT_SEC
