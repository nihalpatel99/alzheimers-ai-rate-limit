import uuid
from types import SimpleNamespace

import httpx2
from openai import AsyncOpenAI
from rq import Queue

import llm
import main
import rate_limit

PDF = {"file": ("a.pdf", b"%PDF-1.7 test", "application/pdf")}


def openai_reply(text: str) -> dict:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "test",
        "status": "completed",
        "output": [
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }


def test_llm_fails_twice_then_succeeds(client, monkeypatch):
    replies = [
        httpx2.Response(503, json={"error": {"message": "unavailable"}}),
        httpx2.Response(429, json={"error": {"message": "slow down"}}),
        httpx2.Response(200, json=openai_reply("Memory loss [1].")),
    ]
    calls = []
    waits = []

    def fake_openai(request):
        calls.append(request)
        return replies[len(calls) - 1]

    async def fake_sleep(seconds):
        waits.append(seconds)

    openai_client = AsyncOpenAI(
        api_key="test",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(fake_openai)),
    )
    monkeypatch.setattr(llm, "USE_STUB", False)
    monkeypatch.setattr(llm, "_get_client", lambda: openai_client)
    monkeypatch.setattr(llm.call_llm.retry, "sleep", fake_sleep)

    response = client.post("/chat", json={"question": "What are the symptoms?"})

    assert response.status_code == 200
    assert response.json()["answer"] == "Memory loss [1]."
    assert len(calls) == 3
    assert 1 <= waits[0] <= 2  # 1 second plus up to 1 of jitter
    assert 2 <= waits[1] <= 3  # doubled, plus jitter


def test_same_idempotency_key_creates_one_job(client):
    headers = {"Idempotency-Key": str(uuid.uuid4())}

    first = client.post("/documents", files=PDF, headers=headers)
    second = client.post("/documents", files=PDF, headers=headers)

    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json() == first.json()
    assert Queue("ingest", connection=main.redis).count == 1


def test_user_over_the_limit_must_wait(client, monkeypatch):
    clock = SimpleNamespace(now=1_000_000_000)  # 40 seconds into a minute
    monkeypatch.setattr(rate_limit, "time", SimpleNamespace(time=lambda: clock.now))
    monkeypatch.setattr(rate_limit, "LIMIT_PER_MINUTE", 3)

    def ask(user_id):
        client.cookies.set("user_id", user_id)
        return client.post("/chat", json={"question": "What causes it?"})

    alice, bob = str(uuid.uuid4()), str(uuid.uuid4())

    assert [ask(alice).status_code for _ in range(3)] == [200, 200, 200]

    blocked = ask(alice)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "20"

    assert ask(bob).status_code == 200  # other users aren't affected

    clock.now += 20  # the next minute starts
    assert ask(alice).status_code == 200