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

Phase 0 -- the shared foundation. The architecture, the shared models, the
interface contracts and the module skeletons are in place; the four modules
are implemented independently from this commit.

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

Python 3.14.

```bash
python3.14 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

On Windows (PowerShell):

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1
```

Then:

```bash
curl -s localhost:8000/health
# {"status":"ok"}
```

**One worker, always.** The state of a night lives in the process memory. A
second worker would answer from a different view of the night. Scale out with
more containers, never with more workers.

## Docker

```bash
docker build -t night-watch .
docker run -p 8000:8000 --env-file .env night-watch
```

## Tests

```bash
pytest              # the whole suite
pytest tests/engine # one module's tests
```

## Before you write any code

Read, in this order:

1. `AGENTS.md` -- the rules every agent follows.
2. `docs/specifications/` -- the official documents. They are the source of
   truth; nothing in this repository overrides them.
3. `docs/CONTRACTS.md` -- the interfaces you must code against.
4. `docs/TEAM_RULES.md` -- who owns what, and how we merge.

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
