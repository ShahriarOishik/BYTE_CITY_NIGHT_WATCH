# Team rules

Four developers, four branches, one service. These rules keep the merge
boring.

---

## 1. File ownership

A file belongs to one person. **Nobody edits another person's files.** If
you need something from another module, you ask for it in the group chat, or
you call the interface that already exists.

| Path                          | Owner    |
| ----------------------------- | -------- |
| `app/main.py`                 | Member 1 |
| `app/gateway/`                | Member 1 |
| `tests/gateway/`              | Member 1 |
| `app/compiler/`               | Member 2 |
| `tests/compiler/`             | Member 2 |
| `app/features/`               | Member 3 |
| `tests/features/`             | Member 3 |
| `app/engine/`                 | Member 4 |
| `tests/engine/`               | Member 4 |
| `app/core/`                   | Team leader |
| `tests/integration/`          | Team leader |
| `docs/`                       | Team leader |
| `AGENTS.md`                   | Team leader |
| `requirements.txt`, `Dockerfile`, `.env.example`, `.gitignore`, `README.md` | Team leader |

The shared core is the team leader's because it is the one place where a
change breaks all four people at once. It is not a status symbol: it is the
blast radius.

---

## 2. Branch naming

One branch per member, created from `main`:

```
feature/gateway        # Member 1
feature/compiler       # Member 2
feature/features       # Member 3
feature/engine         # Member 4
```

Never work on `main` directly. Never branch from another member's branch —
branch from `main`, so the four branches stay independent and the merge is
a merge of four unrelated histories.

```
git checkout main
git pull
git checkout -b feature/compiler
```

---

## 3. The merge procedure

**Phase 0 (the foundation)** is merged first, by the team leader, and every
member rebases on it:

```bash
git checkout main
git pull
git rebase main
```

That gives everyone the same shared core, so the four branches differ only
in the module they own.

**While we build**, each member works on their own branch and commits
often. Small commits, each one working. A commit that breaks the tests is
worse than no commit, because the next person to rebase inherits the break.

**When a module is ready**, the order of merging matters, because of the
dependency direction:

```
core  →  features  →  compiler  →  engine  →  gateway
```

`features` first, because `engine` calls it. `compiler` next, because
`engine` calls it. `engine` before `gateway`, because the gateway calls the
engine. The gateway merges last, when everything it calls exists.

```bash
# on main, after the earlier modules have merged
git checkout main && git pull
git checkout feature/engine
git rebase main
git checkout main
git merge --no-ff feature/engine
git push
```

The team leader merges. The author does not merge their own branch: a
second pair of eyes on the merge is worth the two minutes.

**Before every merge**, the whole suite passes on the branch:

```bash
git checkout feature/engine && git rebase main
pytest
```

If it fails, fix it on the branch. Never merge a red branch and never fix
someone else's code in the merge commit — that hides which code broke.

---

## 4. Shared contract changes

`app/core/` is shared by all four modules. **Any change to it needs team
leader approval**, and the approval needs to be explicit: a message in the
group chat saying what changed and why.

Before proposing a change, check that it really is needed. Most of the time
the answer is that the existing contract already covers the case.

A change to the shared core must:

1. Be backwards compatible, or come with a plan for updating every caller
   in the same commit.
2. Update `app/core/contracts.py` and `docs/CONTRACTS.md` together.
3. Say in the commit message why it changed.

The same rule applies to the **official response format**. The response
shape is fixed by the specifications:

```json
{
  "decision": "...",
  "reason_codes": [...],
  "matched_rules": [...],
  "actions": [...],
  "balance_after": ...,
  "facts": {...},
  "explanation": "..."
}
```

Nobody renames a field, adds a required field, or drops one. "Fields not
listed here are ignored" by the grader, so an extra field is harmless — but
a *missing* or *renamed* field fails a check.

---

## 5. Coding conventions

**Python 3.14.** Type annotations on every function, including the return
type. Docstrings on every public function, with the input, the output, the
exceptions and the state-mutation rules.

**Style.**

* `ruff` defaults: 88-character lines, double quotes, four-space indent.
* `from __future__ import annotations` at the top of every module.
* Module-level constants are `UPPER_SNAKE_CASE`.
* No `print()`. Use `logging`.
* No mutable default arguments.
* No bare `except:`. Catch what you can handle.

**Imports.**

* Absolute imports: `from app.core.models import Event`.
* Never import across a module boundary in a cycle. `features` must not
  import `engine`; `compiler` must not import `features`; `core` must not
  import any of the four.
* If you need something from another module that does not exist yet, **do
  not import it speculatively**. Write against the contract in
  `docs/CONTRACTS.md` and let the import error happen at merge time, where
  it is cheap to fix.

**Errors.**

* Raise the exceptions from `app/core/exceptions.py`, never a raw
  `ValueError` or `KeyError`.
* Only the gateway turns an exception into an HTTP response.
* A missing value is `None` in the data, not an exception.

**Comments.**

* Explain *why*, not *what*. The code says what it does.
* Do not restate the specification in a comment; cite it instead
  ("Problem Statement 10.2, step 6").

---

## 6. Testing requirements

Every module owns the tests in its directory. **A module is not done until
its tests exist and pass.**

| Directory            | Owner    | Must cover                                        |
| -------------------- | -------- | ------------------------------------------------- |
| `tests/gateway/`     | Member 1 | validation, sequencing, gap timeout, idempotency, caching, concurrency, health |
| `tests/compiler/`    | Member 2 | keyword mapping, operators, nesting, outcome words, failure reporting, required facts |
| `tests/features/`    | Member 3 | each feature, time windows, missing values, aggregations |
| `tests/engine/`      | Member 4 | condition evaluation, rule order, stop flag, the pipeline, holds, verdicts, freezes |
| `tests/integration/` | Leader   | end-to-end nights, including out-of-order delivery |

Rules:

* One test, one behaviour. The name says what is being checked.
* No network, no clock, no randomness. A test that depends on the wall
  clock will fail at 2 a.m. on the night of the deadline.
* Use `httpx` / `fastapi.testclient` for the HTTP tests. No live server.
* Test the edge cases the grader will send: the missing field, the
  impossible value, the duplicate, the out-of-order event, the late event,
  the empty ruleset, the zero-amount edge.
* `Night_Watch_Night_0.json` is a **practice** night, not the test set. It
  is useful as an integration fixture; copying its answers into the code
  is cheating and scores nothing.

---

## 7. Commits

* Commit often. Every commit is small and working.
* One concern per commit.
* The message says *why*:

```
fix: count a transfer that arrives late in the window
```

not

```
fix: stuff
```

* Never commit `.env`, keys, or anything from `.gitignore`.
* Never force-push a branch that someone else has pulled.

---

## 8. When something is unclear

The specifications are the source of truth. When they do not answer a
question:

1. Look in `docs/OPEN_QUESTIONS.md` — it may already be answered.
2. If it is not, **report it** rather than inventing an answer. Write down
   what you think the right answer is and why.
3. The team leader decides, and the answer goes into
   `docs/OPEN_QUESTIONS.md` so nobody has to decide it twice.

Never silently invent behaviour. A wrong guess that is consistent inside one
module still produces wrong answers on the hidden nights, and it will not
show up until scoring.
