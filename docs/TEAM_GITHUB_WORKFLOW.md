# Night Watch GitHub workflow

Everyone works directly on `main` in the shared GitHub repository. Follow
the ownership table in [Team Rules](TEAM_RULES.md). The team leader owns
shared contracts, fixtures and integration tests. Report cross-module
problems to the owner and record contract questions in
[Open Questions](OPEN_QUESTIONS.md).

## Start work

From a clean working tree, synchronize before editing.

```bash
git switch main
git fetch origin
git merge --ff-only origin/main
```

## Commit only your own changes

Use explicit paths. The compiler paths below are an example.

```bash
git status --short
git add app/compiler/ tests/compiler/
git diff --cached --check
git diff --cached
git commit -m "Implement English rule compilation"
```

Keep commits small and keep credentials out of Git.

## Synchronize, verify and push

```bash
git fetch origin
git merge --no-edit origin/main
python -m pytest
git push origin main
```

If the merge conflicts, stop and coordinate with the owners of the
affected paths. Preserve both sides' work and stage the resolved paths
explicitly. Push only after the synchronized suite passes. If GitHub
rejects the push because a teammate pushed first, repeat synchronization
and verification. Never force-push or rewrite shared history.

## Integration and submission

Run Night 0 once the compiler, features and banking engine are integrated.
Deliver seq 4 before seq 3 without awaiting seq 4's response. Check the
expected status and body for every event. Record which dependencies remain
if the replay cannot run.

Deploy the verified commit after the team leader approves. Smoke-test both
endpoints at the public HTTPS URL and record the deployed commit hash.
