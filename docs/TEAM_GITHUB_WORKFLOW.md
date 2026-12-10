# Team GitHub Workflow

This repository is the shared Night Watch implementation. The repository's
`AGENTS.md` and `docs/TEAM_RULES.md` are authoritative for ownership and
branching. This file gives the practical workflow for people and coding
agents.

## Ownership

| Member | Branch | Implementation | Tests |
| --- | --- | --- | --- |
| Member 1 | `feature/gateway` | `app/gateway/`, `app/main.py` | `tests/gateway/` |
| Member 2 | `feature/compiler` | `app/compiler/` | `tests/compiler/` |
| Member 3 | `feature/features` | `app/features/` | `tests/features/` |
| Member 4 | `feature/engine` | `app/engine/` | `tests/engine/` |

The team leader owns `app/core/`, integration tests, documentation, and
project configuration. Do not edit another member's implementation or test
directory. Contract changes require explicit team-leader approval and updates
to both `app/core/contracts.py` and `docs/CONTRACTS.md`.

## Before Coding

Read these files in order:

1. `AGENTS.md`
2. `docs/specifications/`
3. `docs/CONTRACTS.md`
4. `docs/TEAM_RULES.md`
5. `docs/ARCHITECTURE.md`
6. `docs/OPEN_QUESTIONS.md`

The official PDFs are the source of truth. Never hardcode Night 0 answers.
Use the existing shared models and function signatures. If a contract does
not fit, report the problem instead of changing it independently.

## Clone and Branch

Clone the repository and create your assigned branch from `main`:

```bash
git clone https://github.com/ShahriarOishik/BYTE_CITY_NIGHT_WATCH.git
cd BYTE_CITY_NIGHT_WATCH
git fetch origin
git switch -c feature/compiler origin/main
```

Replace `feature/compiler` with your assigned branch. If the branch already
exists remotely, use:

```bash
git switch --track origin/feature/compiler
```

Never work directly on `main` and never branch from another member's branch.

## Daily Sync

Start with a clean worktree and sync with the latest `main`:

```bash
git status --short --branch
```

Resolve conflicts only in files you own. If a conflict involves `app/core/`,
another member's module, or a shared contract, stop and coordinate with the
owner and team leader. Do not force-push a branch that teammates have pulled.

## Agent Instructions

Give your coding agent a narrow issue and this brief:

> Work on the assigned issue and branch. Read `AGENTS.md`, `docs/CONTRACTS.md`,
> `docs/TEAM_RULES.md`, `docs/TEAM_GITHUB_WORKFLOW.md`, the official
> specification, and the owned module before editing. Edit only the assigned
> implementation and test directories. Use existing contracts and models.
> Do not hardcode Night 0 or change another member's files. Add focused tests,
> run them, run `git diff --check`, and report changed files, test results,
> assumptions, and blockers. Do not commit, push, merge, or deploy unless the
> teammate explicitly asks.

Agents must preserve existing teammate changes, avoid broad refactors, and
report contract problems in the PR description and `docs/OPEN_QUESTIONS.md`
through the team leader.

## Test and Commit

Run the owned tests and then the complete suite before opening a PR:

```bash
pytest tests/compiler
pytest
```

Use small, working commits with a reason-focused message:

```bash
```

Never commit `.env`, credentials, API keys, or generated secrets.

## Pull Requests and Merge Order

Open a PR from the feature branch into `main`. Include the issue, files
changed, tests run, contract dependencies, assumptions, and unresolved
questions. At least one teammate reviews it. The team leader merges it; the
author does not merge their own PR.

Merge dependencies in this order:

```text
core -> features -> compiler -> engine -> gateway
```

Before merging, rebase the feature branch onto current `main` and run the
whole suite. Never merge a red branch. Keep `main` deployable after every
merge.

## Integration and Release

- Run the end-to-end Night 0 replay without copying its expected answers.
- Test duplicates, payload mismatches, out-of-order events, missing and late
  sequence numbers, simultaneous sessions, and concurrent debits.
- Confirm `/health` returns HTTP 200 with `{"status":"ok"}`.
- Confirm `/decide` responds within the 8-second limit.
- Run the deployed smoke test against the public HTTPS URL.
- Record the final deployed commit SHA before submission.
- Submit the service URL, accessible repository, and explanation video before
  the deadline.

The service must remain available for the complete evaluation window. Use one
Uvicorn worker because session state is held in process memory.
