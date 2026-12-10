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
