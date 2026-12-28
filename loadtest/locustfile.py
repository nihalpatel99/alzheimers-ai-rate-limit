import csv
import random
import sys
import uuid
from datetime import datetime
from pathlib import Path

import requests
from locust import HttpUser, between, events, task

from questions import QUESTIONS, WEIGHTS

STUB_ANSWER = "Stub answer"
RESULTS_DIR = Path("results")
SUMMARY_FILE = RESULTS_DIR / "cache_comparison.csv"

RESULTS_DIR.mkdir(exist_ok=True)


class ChatUser(HttpUser):
    wait_time = between(1, 3)  # seconds spent reading before the next question

    def on_start(self):
        # each simulated person gets their own rate limit
        self.client.cookies.set("user_id", str(uuid.uuid4()))

    @task
    def ask(self):
        question = random.choices(QUESTIONS, weights=WEIGHTS)[0]
        with self.client.post(
            "/chat", json={"question": question}, timeout=30, catch_response=True
        ) as response:
            # list cached and uncached answers separately in the results
            if "X-Cache" in response.headers:
                response.request_meta["name"] = f"/chat {response.headers['X-Cache']}"
            if response.status_code != 200:
                response.failure(f"status {response.status_code}")
            elif response.json()["answer"] != STUB_ANSWER:
                response.failure("not a stub answer")
            elif not response.json()["sources"]:
                response.failure("no sources returned")


@events.init.add_listener
def require_stub(environment, **kwargs):
    """Stop before the test starts if questions would reach the paid LLM."""
    try:
        response = requests.post(
            f"{environment.host}/chat", json={"question": QUESTIONS[0]}, timeout=60
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        sys.exit(f"Load test stopped: the API check failed: {exc}")
    if response.json()["answer"] != STUB_ANSWER:
        sys.exit("Load test stopped: set USE_STUB_LLM=true and recreate the API.")


@events.quitting.add_listener
def save_summary(environment, **kwargs):
    stats = environment.stats.total
    if stats.num_requests == 0:
        return
    hits = environment.stats.get("/chat HIT", "POST").num_requests
    row = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "users": environment.parsed_options.num_users,
        "requests": stats.num_requests,
        "p50_ms": round(stats.get_response_time_percentile(0.50)),
        "p95_ms": round(stats.get_response_time_percentile(0.95)),
        "p99_ms": round(stats.get_response_time_percentile(0.99)),
        "requests_per_second": round(stats.total_rps, 2),
        "error_rate_percent": round(stats.fail_ratio * 100, 2),
                "cache_hit_rate_percent": round(hits / stats.num_requests * 100, 2),
    }
    is_new = not SUMMARY_FILE.exists()
    with SUMMARY_FILE.open("a", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=row)
        if is_new:
            writer.writeheader()
        writer.writerow(row)
    print(f"\nSaved to {SUMMARY_FILE}: {row}")