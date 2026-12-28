# Alzheimer's answers

[![CI](https://github.com/nihalpatel99/alzheimers-ai-rate-limit/actions/workflows/ci.yml/badge.svg)](https://github.com/nihalpatel99/alzheimers-ai-rate-limit/actions/workflows/ci.yml)

Demo link: https://drive.google.com/file/d/19oqWenvulf-4iu4lX-Wf69KuPGIqy4Xx/view?usp=sharing

A web app that answers questions about Alzheimer's disease from PDFs you upload. Each answer cites the document and page it came from.

The project focuses on what happens around the LLM call: caching, rate limiting, retries, safe upload retries and background processing, with load tests to measure the effect of the cache.

It gives general information, not medical advice.

## Architecture

```mermaid
flowchart LR
    browser["Browser<br/>React + TypeScript"]
    api["API<br/>FastAPI"]
    worker["Worker<br/>RQ"]
    redis[("Redis<br/>cache, limits, keys, jobs")]
    qdrant[("Qdrant<br/>text chunks + vectors")]
    files[("Uploads volume<br/>PDF files")]
    llm["LLM<br/>OpenAI or stub"]

    browser -->|"ask, upload, poll job"| api
    api -->|"cache, count, enqueue"| redis
    api -->|"find top 5 chunks"| qdrant
    api -->|"ask, with retries"| llm
    api -->|"save PDF"| files
    redis -->|"next job"| worker
    files -->|"read PDF"| worker
    worker -->|"store chunks"| qdrant
```

**Asking a question** (`POST /chat`)

1. Count the request against the user's limit. Over the limit, return `429` with `Retry-After`.
2. Look for a cached answer in Redis. If there is one, return it.
3. Embed the question with FastEmbed and find the 5 closest chunks in Qdrant.
4. Send the question and chunks to the LLM, then cache the answer.

**Uploading a document** (`POST /documents`)

1. Count the request against the same limit, then check the `Idempotency-Key`. A repeated key returns the first response.
2. Save the PDF, queue a job and return `202` with a `job_id`.
3. The worker splits the PDF into chunks, embeds them and stores them in Qdrant.
4. The browser polls `GET /jobs/{id}` until the job finishes or fails.

### How failures are handled

| Problem | What happens |
|---|---|
| The LLM times out, or returns a 429 or 5xx | Up to 4 attempts, with exponential backoff and jitter |
| The LLM returns any other error | Fails straight away with `502` |
| An upload is sent twice with the same key | One job runs, and both requests get the same `job_id` |
| An upload's job fails | The key is freed, so the user can try again |
| A document changes | The index version goes up, so old cached answers are no longer used |
| Redis is down | Chat still works, without the cache or rate limit. Uploads fail |

The cache key is a hash of the normalized question, the model, the prompt version and the index version.

## Results

Load tested with Locust, using the stubbed LLM, which always takes 2 seconds. Each run lasted 60 seconds and had no errors.

| Users | Cache | p50 | p95 | p99 | Requests/s | Hit rate |
|---:|---|---:|---:|---:|---:|---:|
| 200 | Off | 2,014 ms | 2,300 ms | 2,900 ms | 49.5 | 0% |
| 200 | On | 3 ms | 6 ms | 2,600 ms | 99.0 | 98.0% |
| 400 | Off | 2,600 ms | 3,600 ms | 3,900 ms | 85.1 | 0% |
| 400 | On | 4 ms | 8 ms | 34 ms | 198.4 | 99.9% |

With 400 users, caching cut the median response time from 2.6 s to 4 ms and raised throughput from 85 to 198 requests per second.

**How to read these numbers**

- **The hit rate is higher than real users would see.** The test repeats 50 exact questions, and real people word things differently.
- **They measure this system, not OpenAI.** Real LLM response times vary, and OpenAI has its own rate limits.
- **With the cache on, 198 requests per second isn't the maximum.** Each simulated user waits 1 to 3 seconds between questions, so 400 users can't send much more than 200 per second.
- **With the cache off, 400 users is past the limit.** Keeping up would have taken about 100 requests per second.
- **Everything ran on one computer,** including Locust, with 12 CPU threads and about 8 GB of memory available to Docker.

The raw results are in [`loadtest/results`](loadtest/results).

## Running it

You need Docker. Create a `.env` file in the project root:

```
USE_STUB_LLM=true
OPENAI_API_KEY=
OPENAI_MODEL=gpt-6-luna
```

Then start everything:

```
docker compose up -d --build
```

Open http://localhost:5173 and add a PDF. The PDFs used in testing aren't included in this repo. The first upload is slower, because it downloads the embedding model.

For real answers, set `USE_STUB_LLM=false`, add your OpenAI key and run `docker compose up -d api`.

| Setting | Default | What it does |
|---|---|---|
| `USE_STUB_LLM` | `true` | Uses the stub in place of OpenAI |
| `OPENAI_MODEL` | `gpt-6-luna` | The model used for real answers |
| `RATE_LIMIT_PER_MINUTE` | `10` | Requests per user per minute. `0` turns the limit off |
| `CACHE_ENABLED` | `true` | Turns the answer cache on or off |
| `CACHE_TTL_SECONDS` | `86400` | How long answers are cached (24 hours) |

## Testing

### The stubbed LLM

All LLM calls go through one function, `call_llm()` in [`backend/llm.py`](backend/llm.py). With `USE_STUB_LLM=true`, it waits 2 seconds and returns `Stub answer` without calling OpenAI. This makes tests free and repeatable, while search, caching, limits and queues all run for real.

The stub can also fail on demand. Add one of these to a question:

| Marker | Effect |
|---|---|
| `[fail]` | Every attempt fails, so the request ends in a `502` |
| `[flaky]` | Each attempt has a 50% chance of failing, so retries usually recover |

Stub answers are cached separately from real ones, so they can't appear once the stub is off.

### Failure tests

```
docker compose exec api pip install -r requirements-dev.txt
docker compose exec api python -m pytest tests -v
```

| Test | What it checks |
|---|---|
| The LLM fails twice, then succeeds | A 503 and a 429 are retried with growing waits, and the third attempt's answer is returned |
| The same idempotency key is sent twice | Both requests get the same `job_id`, and only one job is queued |
| A user exceeds the limit | They get `429` with the right `Retry-After`, other users aren't affected, and it resets the next minute |

The tests use a real Redis, in a separate database. Search is replaced with a fixed result. The retry test runs the real OpenAI client against a fake network, so it covers the actual error handling.

### Load tests

Locust sends 50 questions, weighted so that the 8 most popular make up about 55% of the traffic. It refuses to start unless the stub is on, so it can't run up an OpenAI bill.

1. In `.env`, set `RATE_LIMIT_PER_MINUTE=100` and `CACHE_ENABLED=false`, then run `docker compose up -d api`.
2. Run the test:

   ```
   docker compose run --rm locust -u 400 -r 50
   ```

3. Set `CACHE_ENABLED=true` and run `docker compose up -d api` again.
4. Clear the cache, then repeat the test:

   ```
   docker compose exec redis redis-cli INCR index_version
   docker compose run --rm locust -u 400 -r 50
   ```

Each run adds a row to `loadtest/results/cache_comparison.csv`.

### Continuous integration

On every pull request and every push to `main`, GitHub Actions runs the failure tests, lints and builds the frontend, and then builds both Docker images.

## Why RQ and not Celery

Both would work, and both can use Redis as their queue. RQ fits this project better because the job is simple: one kind of task, on one queue.

- **Less to set up.** A job is an ordinary Python function, and the worker is a single command. There's no app object or separate result store to configure.
- **Job status is built in.** `GET /jobs/{id}` reads the status, result and error message from the Redis instance the app already uses.
- **A crash stays contained.** RQ's default worker runs each job in its own process. When a job was killed partway through in testing, it was marked as failed, the worker kept running and the retry succeeded.

**What this costs**

- Each job starts a new process and reloads the embedding model, so a small PDF takes about 5 seconds rather than 2 to 3.
- RQ needs Redis or a compatible server, so changing the broker would mean changing the job library.
- RQ's default worker doesn't run natively on Windows. Here it runs in a Linux container.

Celery would be the better choice if the project needed a different broker such as RabbitMQ, multi-step workflows, or complex routing across many kinds of task.

## Known limitations

- **No logins.** Users are identified by a cookie, so the rate limit prevents accidental overuse but not deliberate abuse.
- **Identical new questions aren't combined.** If many people ask the same uncached question at once, each one calls the LLM.
- **Redis data isn't kept if its container is recreated.** That clears the cache and any waiting jobs.
- **Scanned PDFs aren't supported,** because reading them needs OCR.
- **This is a development setup.** It uses auto-reload and the Vite development server, and has no HTTPS.
