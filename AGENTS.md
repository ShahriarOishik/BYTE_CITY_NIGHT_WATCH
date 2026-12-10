# AGENTS.md

Instructions for every coding agent working on Night Watch.

Night Watch is a hackathon service with a hard deadline. The rules below
exist because four agents work at once, in parallel, on a codebase where a
wrong answer is invisible until the scoring runs.

---

## 1. Before you write any code

Read these, in this order. Do not skip ahead.

1. **This file.**
2. **`docs/specifications/`** — the three official documents. They are the
   source of truth. Nothing in this repository overrides them. When this
   repository and the official documents disagree, the official documents
   win, and you report the disagreement.
3. **`docs/CONTRACTS.md`** — the interfaces you must code against.
4. **`docs/TEAM_RULES.md`** — ownership, synchronization, commits, conventions.
5. **`docs/ARCHITECTURE.md`** — how the pieces fit together.
6. **`docs/OPEN_QUESTIONS.md`** — the ambiguities already found.

Then read the code of the module you own. The signatures and contracts
are binding.

---

## 2. Your assignment

Each agent works on exactly one module and one test directory:

| Agent    | Implementation    | Tests              |
| -------- | ----------------- | ------------------ |
| Member 1 | `app/gateway/`, `app/main.py` | `tests/gateway/` |
| Member 2 | `app/compiler/`   | `tests/compiler/`  |
| Member 3 | `app/features/`   | `tests/features/`  |
| Member 4 | `app/engine/`     | `tests/engine/`    |

**Work exclusively in paths you own.** The team leader also owns shared
core, shared fixtures, integration tests, documentation and deployment
configuration. See `docs/TEAM_RULES.md` for the full list. Do not edit
another member's implementation. Use its published contract and mock
unfinished dependencies in your own tests.

---

## 3. The rules

These are not suggestions.

**Use the existing shared models and interfaces.** Import them from
`app.core.models`, `app.core.constants`, `app.core.contracts` and
`app.core.exceptions`. Do not redefine them.

**Never create a duplicate shared model.** If you need a field that does
not exist, that is a contract change — see the next rule.

**Never silently change a shared function signature.** If the contract does
not fit what you need, report it. Do not edit `app/core/contracts.py` to
make your code compile.

**Never change the official response formats.** The response shape is fixed
by Problem Statement section 8. Field names, the enum values, the error
bodies — all fixed.

**Never implement fake banking decisions.** Do not hardcode the Night 0
answers. Do not special-case a rule id, an account id or a night. The
hidden nights use other accounts, other rulesets and other thresholds.

**Never introduce unnecessary dependencies.** No database, no ORM, no
message queue, no frontend, no new pip package without asking. The service
needs FastAPI, Uvicorn, Pydantic and the test tools, and that is all.

**Report contract problems instead of independently changing the
architecture.** If a contract is wrong, ambiguous or missing, say so —
in `docs/OPEN_QUESTIONS.md` and to the affected owners. A wrong
architecture is much more expensive to unwind than a wrong function.

**Write tests for your own component.** Every function you implement gets
tests. The suite must pass before you push.

**Collaborate directly on `main`.** Fetch and synchronize before editing
and again before pushing. Stage explicit owned paths and inspect the staged
diff. Keep each commit focused, run the suite on the synchronized result
and push normally. Never force-push or rewrite shared history.

**Do not delete or rewrite another member's work.** Not even a typo fix.
Ask the owner to make changes in their module.

---

## 4. The state ownership rules

These are the ones that break integration if you get them wrong.

**The gateway is the sole owner of event sequencing, response caching and
committing events to history.** Only `app/gateway/` writes to
`SessionState.history`, `SessionState.cached_responses`,
`SessionState.pending_events`, `SessionState.expected_seq` and
`SessionState.last_seq`.

**The banking engine owns every mutation of balances, holds, freezes and
verdicts.** The gateway constructs opening account state from the session config.
Only `app/engine/` mutates the ledger in `SessionState.accounts`,
`SessionState.holds`, `SessionState.frozen_accounts`,
`SessionState.hold_capacity_used` and
`SessionState.confirmed_fraud_counterparties`.

**The compiler and the feature engine never mutate banking state.** They
are pure functions.

**The feature engine computes facts against pre-event state** and the
history of the events already processed, explicitly including the current
event only where the specification requires it.

**The evaluator receives event fields and historical facts internally, but
`event.*` fields must never be echoed in the HTTP `facts` response.**

**Ruleset installation must be atomic.** A failed update must preserve the
previous ruleset.

**Only one event may mutate a session at a time**, while different
sessions proceed concurrently. The lock is per session.

**Pending requests must never block the arrival of missing sequence
numbers.** The gap wait must not hold the session lock.

---

## 5. Missing values

The specifications distinguish three kinds of "no value". Do not collapse
them.

| Situation                                       | Representation |
| ----------------------------------------------- | -------------- |
| The field is absent, or its value is null       | `None`         |
| The fact cannot be computed ("Missing if there is none") | `None` in the facts map |
| A model field not set yet                       | `None`         |

A missing fact is **present in the map** with the value `None`. It is never
absent from the map, and it never raises.

For every operator except `is_missing`, a leaf comparing a missing fact is
**false**. This includes `neq` and `not_in`. A surrounding `not` turns that false into true, as specified in
Rule Language 1.4.

---

## 6. What not to do

* Do not add a database, a cache server, a queue or a frontend.
* Do not add a second Uvicorn worker. The state lives in the process
  memory.
* Do not use `datetime.now()` in a decision path. Use the event's `ts`.
* Do not catch exceptions broadly and continue. If the state is inconsistent,
  fail loudly.
* Do not use `print()`. Use `logging`.
* Do not add a helper for something used once. Three similar lines beat a
  premature abstraction.
* Do not write a comment that restates the code.
* Do not commit `.env`, keys or any real secret.
* Do not modify the files in `docs/specifications/`. They are the official
  documents.

---

## 7. Definition of done

Your module is done when:

1. Every stub raises `NotImplementedError` no more — the behaviour is
   implemented.
2. The signatures are exactly as the contract declares them. Not renamed,
   not reordered, not made optional.
3. The docstrings state the input, the output, the exceptions and the
   state-mutation rules.
4. The tests in your directory cover your module and pass.
5. `pytest` passes on the synchronized `main` before you push.
6. Your staged changes are limited to your owned paths.
7. You have written down any contract problem you hit, instead of working
   around it.

---

## 8. Reporting a contract problem

When the contract does not fit, report it like this:

```
**Contract problem: <what>**

**Where:** app/core/contracts.py :: <function>

**The case:** <the situation that does not fit>

**What I did:** <the workaround, or "blocked">

**What I think should change:** <the proposal, and why>
```

Record it in `docs/OPEN_QUESTIONS.md` and notify the affected owners.
The team leader coordinates shared contract changes.
