# Night Watch

The bank's real-time rule engine. Every event of the night passes through it:
the rules are read live, evaluated, and the bank's state is kept exactly right
while thousands of customers transact at once.

**RUET CSE Fest 2K27 -- Byte City AI Hackathon, Mission 01.**

The service exposes two endpoints:

| Method | Path       | Purpose                                              |
| ------ | ---------- | ---------------------------------------------------- |
| `GET`  | `/health`  | `{"status": "ok"}`, HTTP 200. Ready in under 90 s.  |
| `POST` | `/decide`  | One event in, one response out, within 8 seconds.   |

## Status

The team collaborates directly on `main`. Follow the
[GitHub workflow](docs/TEAM_GITHUB_WORKFLOW.md) and edit only the paths
assigned to your module.

## Layout

```
app/
  core/        shared models, constants, contracts, exceptions   (team leader)
  gateway/     HTTP, sessions, sequencing, caching              (Member 1)
  compiler/    English -> AST                                    (Member 2)
  features/    built-in facts and historical features            (Member 3)
  engine/      evaluation and banking mechanics                  (Member 4)
tests/
  gateway/ compiler/ features/ engine/ integration/
docs/
  ARCHITECTURE.md   how the system fits together
  CONTRACTS.md      every shared interface and model
  TEAM_RULES.md     how the four of us work together
  OPEN_QUESTIONS.md the ambiguities we found in the specifications
  specifications/   the official documents, unmodified
AGENTS.md           the rules every coding agent follows
```

## Running it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Then:

```bash
curl -s localhost:8000/health
# {"status":"ok"}
```

**One worker and one replica.** The service holds its session state in
process memory. Restarting the instance loses active sessions and their caches.

## Docker

```bash
docker build -t night-watch .
docker run --rm -p 8000:8000 night-watch
```

### Poridhi deployment

1. Sign in to the [assigned Poridhi environment](https://ai.poridhi.io/login)
   and open its lab or VM terminal. Confirm that the environment can stay up
   until 10 PM Bangladesh time on 12 December 2026.
2. From that terminal, build and run the verified release.

   ```bash
   git clone https://github.com/ShahriarOishik/BYTE_CITY_NIGHT_WATCH.git
   cd BYTE_CITY_NIGHT_WATCH
   git switch --detach 20177850b2cf00a0571babce2b38b340332960f7
   docker build -t night-watch:2017785 .
   docker run -d --name night-watch --restart unless-stopped -p 8000:8000 night-watch:2017785
   curl -fsS http://127.0.0.1:8000/health
   ```

3. Use the platform's public HTTPS routing to forward traffic to port
   `8000`. Use `GET /health` for readiness and an ingress timeout of at least
   eight seconds. Keep one replica and disable automatic builds and deploys.
   Confirm that the environment stays awake throughout evaluation.
4. Copy the public HTTPS base URL and run the live replay below. Pin the
   verified release for the submission deadline at 10 PM Bangladesh time
   on 10 December 2026.

The runtime needs no environment variables, API keys, or provider account.
Rule compilation uses a local, deterministic English parser. The validated
local load test used one CPU and 256 MiB of container memory. Hosting usage
and plan duration need confirmation in the assigned Poridhi account.

## Tests and live verification

```bash
python -m pytest
```

The live replay checks readiness, HTTP statuses and all graded fields. It
sends Night 0 seq 4 before seq 3 and logs the latency of every delivery.

```bash
NIGHT_WATCH_BASE_URL=https://your-assigned-host python -m pytest \
    tests/integration/test_night_0.py -o log_cli=true --log-cli-level=INFO
```

Release `2017785` passed 300 tests. An HTTP run against its production image
passed Night 0 and two concurrent 30-request debit bursts. Peak burst
latency was 0.297 s. The intentional missing-sequence wait took 1.544 s.
A three-rule English update completed in 0.110 s during that run. These
are local measurements.

## Assumptions and credits

- Each process keeps its sessions in memory. Restarts lose active sessions
  and their cached replies.
- Rule severity and reason deduplication are team assumptions. The parser
  has representative English coverage and untested paraphrases can fail.
  See [Open Questions](docs/OPEN_QUESTIONS.md) and the
  [compiler handoff](app/compiler/HANDOFF.md).
- The Night Watch team developed the service with assistance from OpenAI
  Codex and Anthropic Claude Opus 5.5. The runtime calls no AI model.
- Runtime dependencies include Python, FastAPI, Uvicorn, and Pydantic.
  HTTPX, pytest, and pytest-asyncio support verification. The organisers
  supplied the problem statement, rule language, and Night 0 fixture.

## Before you write any code

Read, in this order:

1. `AGENTS.md` -- the rules every agent follows.
2. `docs/specifications/` -- the official documents. They are the source of
   truth; nothing in this repository overrides them.
3. `docs/CONTRACTS.md` -- the interfaces you must code against.
4. `docs/TEAM_RULES.md` -- file ownership and synchronization.

## The official documents

`docs/specifications/` holds the three files the organisers released,
unmodified:

* `Night_Watch_Problem_Statement.pdf` -- the API contract, the bank
  mechanics, the scoring.
* `Night_Watch_Rule_Language.pdf` -- the rule language, the keyword table.
* `Night_Watch_Night_0.json` -- one practice night with the exact expected
  response to every delivery.

Night 0 is **not** the test set. It shows the format and the conventions; the
hidden nights use other accounts, rulesets and thresholds.
