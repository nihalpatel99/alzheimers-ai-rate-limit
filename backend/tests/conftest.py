import os

# Set these before the app is imported. Tests get their own Redis database (15),
# so they never touch your cache, rate limits or job queue in database 0.
os.environ["REDIS_URL"] = os.environ["REDIS_URL"].rsplit("/", 1)[0] + "/15"
os.environ["USE_STUB_LLM"] = "true"
os.environ["RATE_LIMIT_PER_MINUTE"] = "0"

import pytest
from fastapi.testclient import TestClient

import cache
import llm
import main

SOURCE = {"number": 1, "filename": "a.pdf", "page": 1, "score": 0.9, "text": "Text."}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(main, "search", lambda question: [SOURCE])  # no Qdrant
    monkeypatch.setattr(llm, "STUB_DELAY_SECONDS", 0)

    main.redis.flushdb()
    cache.get_redis.cache_clear()  # each test needs a fresh async connection
    with TestClient(main.app) as test_client:
        yield test_client
    main.redis.flushdb()