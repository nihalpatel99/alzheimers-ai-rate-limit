from pathlib import Path

from pypdf.errors import PyPdfError
from redis import Redis
from rq import Queue, get_current_job
from rq.exceptions import NoSuchJobError
from rq.job import Job

from ingest import ingest_document

QUEUE_NAME = "ingest"  # must match the worker command in docker-compose.yml
JOB_TIMEOUT = 600      # seconds a job may run
KEEP_SECONDS = 86400   # how long finished and failed jobs stay readable

# RQ has more states than the frontend needs
PUBLIC_STATUS = {
    "started": "started",
    "finished": "finished",
    "failed": "failed",
    "stopped": "failed",
    "canceled": "failed",
}


def ingest_upload(path: str, document_id: str, filename: str) -> int:
    """Runs in the worker. Returns the number of chunks."""
    try:
        return ingest_document(path, document_id, filename)
    except (ValueError, PyPdfError) as exc:
        Path(path).unlink(missing_ok=True)
        job = get_current_job()
        job.meta["error"] = f"Could not read this PDF: {exc}"
        job.save_meta()
        raise


def enqueue_ingest(redis: Redis, path: str, document_id: str, filename: str) -> str:
    job = Queue(QUEUE_NAME, connection=redis).enqueue(
        ingest_upload,
        path,
        document_id,
        filename,
        job_timeout=JOB_TIMEOUT,
        result_ttl=KEEP_SECONDS,
        failure_ttl=KEEP_SECONDS,
    )
    return job.id


def get_job(redis: Redis, job_id: str) -> dict | None:
    try:
        job = Job.fetch(job_id, connection=redis)
    except NoSuchJobError:
        return None

    status = PUBLIC_STATUS.get(job.get_status(), "queued")
    result = {"job_id": job_id, "status": status, "chunks": None, "error": None}
    if status == "finished":
        result["chunks"] = job.return_value()
    elif status == "failed":
        result["error"] = job.meta.get("error", "This document could not be processed.")
    return result


def has_failed(redis: Redis, job_id: str) -> bool:
    job = get_job(redis, job_id)
    return job is None or job["status"] == "failed"