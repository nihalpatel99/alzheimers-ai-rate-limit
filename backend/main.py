import hashlib
import logging
import os
import uuid
from pathlib import Path
from typing import Annotated, Literal
from fastapi import Depends, FastAPI, Header, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool

from pydantic import BaseModel, StringConstraints

from redis import Redis
from cache import get_answer, make_key, save_answer
from idempotency import run_once
from ingest import get_qdrant
from jobs import enqueue_ingest, get_job, has_failed
from llm import call_llm, LLMError
from rate_limit import rate_limit
from prompts import INSTRUCTIONS, build_prompt
from retrieve import search

logger = logging.getLogger("uvicorn.error")

UPLOAD_DIR = Path("/data/uploads")
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

app = FastAPI()
redis = Redis.from_url(os.environ["REDIS_URL"])

@app.get("/health")
def health():
    checks = {"redis": redis.ping, "qdrant": get_qdrant().get_collections}
    failed = []
    for name, check in checks.items():
        try:
            check()
        except Exception:
            logger.exception("Health check failed: %s", name)
            failed.append(name)
    if failed:
        raise HTTPException(503, f"Unavailable: {', '.join(failed)}")
    return {"status": "ok"}


class UploadResponse(BaseModel):
    job_id: str


class JobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "started", "finished", "failed"]
    chunks: int | None
    error: str | None


@app.post(
    "/documents",
    status_code=202,
    response_model=UploadResponse,
    dependencies=[Depends(rate_limit)],
)
def upload_document(
    file: UploadFile,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=100)] = None,
):
    if idempotency_key is None:
        return save_and_enqueue(file)
    return run_once(
        redis,
        idempotency_key,
        action=lambda: save_and_enqueue(file),
        has_failed=lambda saved: has_failed(redis, saved["job_id"]),
    )


def save_and_enqueue(file: UploadFile) -> dict:
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 20 MB")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "Only PDF files are supported")

    # same bytes -> same id, so re-uploading replaces instead of duplicating
    document_id = str(uuid.UUID(hashlib.sha256(data).hexdigest()[:32]))
    filename = file.filename or "untitled.pdf"

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / f"{document_id}.pdf"
    path.write_bytes(data)

    return {"job_id": enqueue_ingest(redis, str(path), document_id, filename)}


@app.get("/jobs/{job_id}", response_model=JobResponse)
def read_job(job_id: str):
    job = get_job(redis, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job

class ChatRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class Source(BaseModel):
    number: int
    filename: str
    page: int
    score: float
    text: str


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]


@app.post("/chat", response_model=ChatResponse, dependencies=[Depends(rate_limit)])
async def chat(request: ChatRequest, response: Response):
    # build the key before searching, so an upload during this request
    # can't leave an old answer stored under the new index version
    key = await make_key(request.question)
    cached = await get_answer(key) if key else None
    if cached:
        response.headers["X-Cache"] = "HIT"
        return cached
    response.headers["X-Cache"] = "MISS"

    sources = await run_in_threadpool(search, request.question)
    if not sources:
        return {"answer": "No documents have been uploaded yet.", "sources": []}

    try:
        answer = await call_llm(INSTRUCTIONS, build_prompt(request.question, sources))
    except LLMError as exc:
        logger.exception("LLM call failed")
        raise HTTPException(502, "The language model is unavailable") from exc

    result = {"answer": answer, "sources": sources}
    if key:
        await save_answer(key, result)
    return result