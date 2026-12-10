# Night Watch — Team GitHub Workflow

Use one GitHub repository, four feature branches, and `main` as the integration branch.

**Repository:** https://github.com/ShahriarOishik/BYTE_CITY_NIGHT_WATCH

Share this guide and [`MEMBER_TASK.md`](MEMBER_TASK.md) with every teammate and coding agent. Use **role and branch name** to identify assignments; the teammate numbers in `MEMBER_TASK.md` are inconsistent.

## 1. Branches and ownership

| Role | Branch | Owned scope |
| --- | --- | --- |
| Gateway / integration lead | `feature/gateway` | API, validation, sequencing, session handling, integration tests, CI, and deployment. Confirm exact paths in the scaffold. |
| Natural-language rule compiler (Teammate 1) | `feature/compiler` | `app/compiler/`, `tests/compiler/` |
| Facts and historical features | `feature/features` | `app/features/`, `tests/features/` |
| Rule evaluator and banking engine | `feature/engine` | `app/engine/`, `tests/engine/` |

The gateway lead initializes the repo once, invites teammates, and lands the starter scaffold on `main`. The scaffold includes module stubs, a test command, and `docs/contracts.md`. Agree on what each module accepts and returns, who owns mutable state, and how compilation failures move through the system. Record unresolved spec questions there so agents don't implement competing assumptions.

The lead opens one GitHub issue per role with owned paths, dependencies, and acceptance tests. If another module isn't ready, use a stub in your tests based on the shared contract. If the contract needs to change, raise it in the issue and agree with affected owners before editing shared code.

## 2. Clone, branch, and sync

Clone the shared repo once. In the commands below, replace the URL and folder name with the team's values. The compiler branch is the example; other members substitute theirs.

```bash
git clone https://github.com/ShahriarOishik/BYTE_CITY_NIGHT_WATCH.git
cd BYTE_CITY_NIGHT_WATCH
git fetch origin
git switch -c feature/compiler origin/main
```

If your branch already exists on GitHub, use `git switch --track origin/feature/compiler` instead of creating it. If it already exists locally, use `git switch feature/compiler`.

At the start of a work session, after a teammate merges a dependency, and before asking for PR review, sync your feature branch with `main`. Start with a clean working tree:

```bash
git status --short --branch
git fetch origin
git merge origin/main
```

Use merges for shared feature branches so nobody has to rewrite published history. If the merge conflicts, run `git status`, coordinate with the owner of any shared file, and resolve each conflict deliberately. Stage the resolved files and run the tests before `git merge --continue`. If you're unsure, use `git merge --abort` and ask the owner. Never force-push to resolve a conflict.

## 3. Test, commit, and open a PR

Keep commits small and descriptive, and stage only your intended files. Example for the compiler role:

```bash
python -m pytest tests/compiler
git diff --check
git add app/compiler/ tests/compiler/
git diff --cached
git commit -m "Implement English rule compilation"
git push -u origin feature/compiler
```

Use `git push` for later updates. Open a draft PR early with **base `main`** and your **feature branch as the head**. Include:

- The linked issue, what changed, and any contract changes or dependencies.
- The tests you ran and their results; call out any test you couldn't run.
- Any assumptions still awaiting clarification and who needs to review them.

Before marking the PR ready, run `python -m pytest` from the repo root (or the scaffold's documented test command). GitHub Actions should run the same suite on PRs; mock model/provider calls in CI so tests do not depend on live keys or network access. Keep `.env` files, API keys, and deployment credentials out of Git.

Ask one teammate to review, preferably an owner who calls or is called by your module. The gateway lead squash-merges reviewed PRs once CI passes and interface concerns are resolved. Only merge through a PR; keep `main` deployable. Use the issue or PR to post your branch, latest test result, and any blocker so teammates can pick up changes quickly.

## 4. Copy this brief into your coding agent

> Implement GitHub issue **#ISSUE** on branch **BRANCH**. First read `TEAM_GITHUB_WORKFLOW.md`, your role in `MEMBER_TASK.md`, `docs/contracts.md`, and the relevant official spec. Verify the current branch and inspect existing changes. Edit only paths owned by this issue and preserve teammate edits. Use contract-based stubs or mocks when another module is unfinished. Flag required cross-module changes or unclear behavior in your report rather than changing other modules or guessing. Add tests for the acceptance criteria, run the relevant tests, and report files changed, test results, and blockers. Leave commits, pushes, PR merges, and deployments to the teammate unless explicitly requested.

## 5. Integration and submission checklist

- [ ] Gateway lead deploys a working HTTPS `/health` early and keeps a known-good `main` deployable.
- [ ] Module owners verify their contracts together on `main`; the integration suite replays Night 0 over HTTP, sending seq 4 then seq 3 without awaiting seq 4 first.
- [ ] Test duplicates, missing/late events, simultaneous nights, and a burst of debits. Verify `/decide` stays under the 8-second grader limit.
- [ ] Deploy the tested commit. Smoke-test both endpoints at the **public HTTPS URL** and record the deployed commit SHA.
- [ ] Submit the HTTPS base URL, accessible GitHub repository, and explanation video before the lock. No commits or redeploys after the lock; keep the service up throughout the 48-hour evaluation window.
