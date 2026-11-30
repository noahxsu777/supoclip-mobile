"""On-demand SupoClip API and ARQ worker for Modal."""

import asyncio
import logging
import os
from pathlib import Path
import time
from uuid import uuid4

import modal

BACKEND = Path(__file__).resolve().parent
VIDEO_QUEUE = "supoclip_tasks"
AI_QUEUE = "supoclip_ai"
LEASE_SECONDS = 180
logger = logging.getLogger(__name__)

app = modal.App("supoclip-processing")
secrets = [modal.Secret.from_name("supoclip-processing")]
runtime_secrets = [*secrets, modal.Secret.from_name("supoclip-ai-gateway")]
image = modal.Image.from_dockerfile(
    BACKEND / "Dockerfile",
    context_dir=BACKEND,
    build_args={
        "BACKEND_CPU_ONLY": "true",
        "EDGE_LISTEN_MODEL": "none",
        "TRANSCRIPTION_WHISPER_MODEL": "base",
    },
).env({
    "PYTHONPATH": "/app:/app/.venv/lib/python3.11/site-packages",
    "TEMP_DIR": "/app/uploads",
    "SELF_HOST": "true",
    "ALLOW_UNSIGNED_BACKEND_AUTH": "false",
    "CLIP_RENDER_CONCURRENCY": "1",
    "CLIP_OUTPUT_MAX_SHORT_SIDE": "720",
    "TRANSCRIPTION_PROVIDER": "whisper",
    "WHISPER_MODEL": "base",
    "FFMPEG_ENCODE_THREADS": "2",
    "OMP_NUM_THREADS": "2",
})
bootstrap_image = image.add_local_file(
    BACKEND.parent / "init.sql", remote_path="/app/init.sql", copy=True,
)
dispatch_image = modal.Image.debian_slim(python_version="3.11").pip_install("redis==5.3.1")


def _lease_key(queue):
    return f"supoclip:modal:drain:{queue}"


async def _wake(redis, queue):
    if queue not in {VIDEO_QUEUE, AI_QUEUE}:
        return False
    if not await redis.zcount(queue, "-inf", int(time.time() * 1000)):
        return False

    # Redis keeps the enqueue durable. Coalesce API and scheduled wakeups so a
    # backlog does not create hundreds of pending Modal function invocations.
    lock = redis.lock(_lease_key(queue), timeout=LEASE_SECONDS, thread_local=False)
    token = uuid4().hex
    if not await lock.acquire(blocking=False, token=token):
        return False
    try:
        await _drain.spawn.aio(queue, token)
    except Exception:
        await lock.release()
        raise
    return True


async def _renew(lock):
    while True:
        await asyncio.sleep(LEASE_SECONDS / 3)
        await lock.extend(LEASE_SECONDS, replace_ttl=True)


async def _run_queue(queue: str) -> bool:
    from arq.worker import Worker, get_kwargs

    if queue == AI_QUEUE:
        from src.workers.ai_worker import AIWorkerSettings as settings
    else:
        from src.workers.tasks import WorkerSettings as settings

    class OneJobWorker(Worker):
        async def _poll_iteration(self):
            await super()._poll_iteration()
            # ARQ burst otherwise waits indefinitely for deferred jobs or
            # leases from an interrupted worker.
            if not self.tasks:
                self.max_burst_jobs = 0

    options = get_kwargs(settings)
    options.update(
        handle_signals=False, max_jobs=1, burst=True, max_burst_jobs=1,
        queue_read_limit=1,
    )
    worker = OneJobWorker(**options)
    try:
        await worker.async_run()
        return bool(worker.jobs_complete or worker.jobs_retried or worker.jobs_failed)
    finally:
        await worker.close()


@app.function(
    image=image, secrets=runtime_secrets, cpu=2, memory=4096, timeout=11200,
    min_containers=0, max_containers=2, scaledown_window=15,
)
async def _drain(queue: str, token: str):
    from redis.exceptions import LockError
    from src.database import close_db
    from src.workers.job_queue import JobQueue

    redis = await JobQueue.get_pool()
    lease = redis.lock(_lease_key(queue), timeout=LEASE_SECONDS, thread_local=False)
    lease.local.token = token.encode()
    if not await lease.owned():
        await JobQueue.close_pool()
        return

    renewal = asyncio.create_task(_renew(lease))
    job = asyncio.create_task(_run_queue(queue))
    restart = False
    try:
        done, _ = await asyncio.wait({job, renewal}, return_when=asyncio.FIRST_COMPLETED)
        if renewal in done:
            await renewal
        restart = await job
    finally:
        for task in (job, renewal):
            task.cancel()
        await asyncio.gather(job, renewal, return_exceptions=True)
        try:
            await lease.release()
        except LockError:
            logger.warning("Modal worker lost its Redis lease")
            restart = False
        finally:
            await close_db()
            await JobQueue.close_pool()
    if restart:
        # Give the next ready job a new invocation. The periodic dispatcher
        # covers a failed notification.
        redis = await JobQueue.get_pool()
        try:
            await _wake(redis, queue)
        finally:
            await JobQueue.close_pool()


@app.function(
    image=dispatch_image, secrets=secrets, cpu=0.125, memory=128,
    schedule=modal.Period(minutes=5), timeout=30, min_containers=0, scaledown_window=2,
)
async def reconcile():
    from redis.asyncio import Redis

    use_tls = os.environ.get("REDIS_SSL", "false").strip().lower() in {"1", "true", "yes", "on"}
    async with Redis(
        host=os.environ["REDIS_HOST"],
        port=int(os.environ.get("REDIS_PORT", "6379")),
        username=os.environ.get("REDIS_USERNAME"),
        password=os.environ["REDIS_PASSWORD"],
        ssl=use_tls,
        ssl_check_hostname=use_tls,
        socket_connect_timeout=4,
        socket_timeout=4,
    ) as redis:
        for queue in (VIDEO_QUEUE, AI_QUEUE):
            await _wake(redis, queue)


@app.function(image=bootstrap_image, secrets=secrets, cpu=0.25, memory=512, timeout=120)
async def initialize_database():
    """Install the base schema once before the service takes requests."""
    from sqlalchemy import text
    from src.database import close_db, get_engine, init_db
    from src.sql_statements import split_sql_statements

    try:
        async with get_engine().begin() as connection:
            # Serialize fresh installs and retry safely after a lost response.
            await connection.execute(text("SELECT pg_advisory_xact_lock(723106418)"))
            installed = await connection.scalar(text("SELECT to_regclass('public.users')"))
            if not installed:
                schema = Path("/app/init.sql").read_text()
                for statement in split_sql_statements(schema):
                    await connection.exec_driver_sql(statement)
        await init_db()
    finally:
        await close_db()


@app.function(image=image, secrets=runtime_secrets, cpu=0.25, memory=1024, min_containers=0, scaledown_window=20)
@modal.concurrent(max_inputs=16)
@modal.asgi_app()
def api():
    from src.config import get_config
    from src.workers.job_queue import JobQueue

    config = get_config()
    if (
        config.media_storage != "s3"
        or not config.backend_auth_secret
        or config.allow_unsigned_backend_auth
    ):
        raise RuntimeError("Configure S3 media and a backend signing secret before starting SupoClip.")
    JobQueue.on_enqueue = staticmethod(_wake)

    from src.main import app as supoclip_api

    return supoclip_api
