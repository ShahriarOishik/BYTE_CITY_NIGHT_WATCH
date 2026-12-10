# Night Watch

**Byte City AI Hackathon — RUET CSE Fest 2K27**

Night Watch is an HTTP service for a simulated bank. It receives account events and English fraud rules, applies the active ruleset, and keeps balances, holds, and freezes consistent when requests arrive late, out of order, or more than once.

## How it works

```text
HTTP request → Gateway → Banking engine → Decision
                  │          ├→ Feature engine
                  │          └→ Rule evaluator
                  └→ Compiler (session start and ruleset updates)
```

The gateway validates requests, orders events within each session, and caches replies for duplicate delivery. The compiler turns the desk’s English into a typed condition tree **locally, without external LLM APIs, credentials, or application environment variables**. The feature module computes facts from the event and its session history. The banking engine evaluates the rules and applies the ledger effects. Ruleset updates are atomic, and a failed update leaves the previous ruleset active.

The service uses Python 3.12, FastAPI, Pydantic, and Uvicorn. It runs in one process with in-memory session state. See the [architecture](docs/ARCHITECTURE.md) and [shared contracts](docs/CONTRACTS.md).

## Repository structure

| Path | Purpose |
| --- | --- |
| `app/gateway/`, `app/main.py` | HTTP endpoints, validation, sequencing, and idempotency |
| `app/compiler/` | Local English rule compiler |
| `app/features/` | Event and historical facts |
| `app/engine/` | Rule evaluation, ledger, holds, and freezes |
| `app/core/` | Shared contracts and models |
| `tests/` | Unit tests and the Night 0 integration replay |
| `docs/` | Architecture, contracts, assumptions, and official specifications |

## Run locally

```bash
git clone https://github.com/ShahriarOishik/BYTE_CITY_NIGHT_WATCH.git
cd BYTE_CITY_NIGHT_WATCH
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

## Run with Docker

```bash
docker build -t night-watch .
docker run --rm -p 8000:8000 night-watch
```

## API

| Endpoint | Behavior |
| --- | --- |
| `GET /health` | Returns HTTP 200 and `{"status":"ok"}`. |
| `POST /decide` | Validates one event and returns its acknowledgment, banking decision, or specified error. |

```bash
curl -fsS http://127.0.0.1:8000/health

curl -fsS http://127.0.0.1:8000/decide \
  -H 'Content-Type: application/json' --data-binary @- <<'JSON'
{
  "session_id": "S-example",
  "seq": 1,
  "type": "SESSION_START",
  "ts": "2026-12-10T22:30:00+06:00",
  "received_at": "2026-12-10T22:30:00+06:00",
  "config": {
    "night_start": "2026-12-10T22:30:00+06:00",
    "night_end": "2026-12-11T04:00:00+06:00",
    "hold_capacity_per_hour": 5,
    "gap_timeout_ms": 1500,
    "accounts": [{"account_id":"A-100","customer_id":"C-100","balance":80000}],
    "rules": {"version":"R-1","default":{"decision":"APPROVE","reason":"NONE"},"rules":[]}
  }
}
JSON
```

A successful session start returns `{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}`. The [official specifications](docs/specifications/) define the event types, status codes, and decision fields.

## Tests

```bash
python -m pytest
```

The suite includes Night 0 and tests its out-of-order delivery over the application’s HTTP interface. To replay the same fixture against a running service, set the base URL in the test client’s shell. The replay checks statuses, graded response fields, and request latency.

```bash
NIGHT_WATCH_BASE_URL=https://your-assigned-host python -m pytest \
  tests/integration/test_night_0.py -o log_cli=true --log-cli-level=INFO
```

## Deploy on Poridhi

In the assigned Poridhi environment, deploy the **verified full commit SHA** from the release handoff. Use the SHA even if `main` advances. From a fresh clone, build and run that exact revision.

```bash
read -r -p 'Verified release commit SHA: ' release_sha
git switch --detach "$release_sha"
docker build --label "org.opencontainers.image.revision=$release_sha" \
  -t "night-watch:$release_sha" .
docker run -d --name night-watch --restart unless-stopped \
  -p 8000:8000 "night-watch:$release_sha"
curl -fsS http://127.0.0.1:8000/health
```

Route public HTTPS to container port `8000` with an ingress timeout of at least eight seconds. Keep one worker and one replica, disable automatic redeploys, and keep the instance running through the evaluation window. Run the live Night 0 replay against the public endpoint before submission.

## Team and credits

| Git author | Main contribution |
| --- | --- |
| `MashuzoTadamake` | Gateway, shared contracts, and integration |
| `ShahriarOishik` | English rule compiler |
| `ishtiaqur` | Feature engine and shared test fixture |
| `sanbisensei` | Banking engine and rule evaluator |

The Git history also records the foundation, workflow, and integration contributions.

**AI coding assistance:** OpenAI Codex assisted development and integration. Commit trailers also credit Claude Opus 5.5 and Opus 4.8. Exact details of any additional tools or model versions used by teammates are unconfirmed.

**Dependencies and resources:** [Python](https://www.python.org/), [FastAPI](https://fastapi.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/), [Uvicorn](https://www.uvicorn.org/), and [python-dotenv](https://pypi.org/project/python-dotenv/) are installed by the image. [pytest](https://docs.pytest.org/), [pytest-asyncio](https://pytest-asyncio.readthedocs.io/), and [HTTPX](https://www.python-httpx.org/) support testing. The hackathon organisers supplied the [problem statement, rule language, and Night 0 fixture](docs/specifications/).

## Assumptions and limitations

- The official clarification uses `DECLINE > HOLD > APPROVE` and includes reasons only from matches with the winning decision. Deduplicating these reasons in evaluation order remains a team assumption. See [Q1–Q3](docs/OPEN_QUESTIONS.md).
- The deterministic compiler supports documented forms. Untested paraphrases can fail with HTTP 422 `COMPILATION_FAILED`.
- Restarts lose in-memory balances, holds, and cached responses. Use a single worker and replica throughout evaluation.
