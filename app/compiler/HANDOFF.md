# Night Watch compiler — Member 2 handoff

## Interface and ownership

`app/compiler/compiler.py` implements the synchronous compiler behind
`app.core.contracts.compile_ruleset(raw)`. It uses the existing shared models,
is deterministic, and does not mutate the raw ruleset or session state. It
does not need an external model, network call, API key, or new dependency.

- `compile_ruleset(raw)` produces a complete `CompiledRuleset` or raises
  `CompilationFailedError`. The AST preserves condition grouping, literal
  values, the outcome, and the stop flag. The raw text is kept on each rule.
- Rules are ordered by ascending `(priority, id)`. Disabled rules remain in
  the compiled ruleset, but are skipped during evaluation and do not
  contribute to the ruleset-wide fact set.
- `rule.required_facts` covers all leaves of that rule. The ruleset-wide set
  is the union across enabled rules, including rules that do not match or
  are not reached because an earlier rule stops evaluation. It is an
  **internal** fact set and includes `event.*` and undefined names.
- A syntactically valid comparison against an undefined subject compiles to
  `unknown.<normalized subject>` (for example, `unknown.risk score`). This
  is an internal identifier for a missing fact, not a new feature. Do not
  rely on its spelling as a public keyword.

## What each owner needs to know

**Member 1 — Gateway.** Compile once when processing `SESSION_START` or
`RULES_UPDATE`, within the request deadline. The gateway already calls the
sync compiler from a worker thread. Install the compiled result only after
success. On `CompilationFailedError`, return and cache
`422 {"error":"COMPILATION_FAILED"}` and advance sequencing. A failed
update leaves the previous ruleset in force; a failed start retains the
opening accounts and the supplied default with zero rules. The exception's
`rule_id` and `details` are for diagnostics, not the response body.

**Member 3 — Features.** Pass the full internal fact set to `compute_facts`
against pre-event state. `event.*` values are required for evaluation. Each
requested key must be present; undefined `unknown.*` keys resolve to `None`
without calling `compute_feature` or raising. The current feature dispatch
already does this. Unsupported windows stay missing; do not map them to a
nearby supported window. Keep include-current and exclude-current variants
distinct (for example, `f.out_sum_30m_inc` and `f.out_sum_30m`).

**Member 4 — Evaluator and banking.** Evaluate the AST as compiled, against
the unfiltered internal map. Missing/null facts make every leaf operator
except `is_missing` false, including `neq` and `not_in`. A surrounding `not`
inverts that result. A stop flag only takes effect on a match. Preserve
strict literal types: `1` and `true` are different; membership lists can
mix types. Keep exact string equality, and apply NFC normalization and
lowercasing for `contains_any` during evaluation.

**Public `facts` (Members 1 and 4).** Send the official features and built-in
facts read by enabled rules, including `null` when missing. Keep `event.*`
out of the public map. Problem Statement §8.2 permits undefined names to be
omitted **or** sent as `null`. The current pipeline emits `unknown.*` as
`null`, which is valid; no response change is required. Filtering them out
is optional and must happen after evaluation.

## Verification and remaining risk

Run from the repository root with Python 3.12 and `requirements.txt` installed:

```bash
python -m pytest tests/compiler
python -m pytest tests/integration/test_night_0.py
python -m pytest
git diff --check
```

Compiler regression tests check the exact ASTs of both official Night 0
rulesets, the Section 2 fact keys and supported windows, operator/literal
types, negation scope, and invalid input. The HTTP replay delivers sequence
4 before 3 and checks the expected responses. A separate local HTTP check
confirmed that an invalid rules update returns the same `422` on duplicate
delivery and keeps the previous rule active.

The parser uses deterministic English templates for the documented forms.
The tests establish representative wording for the supported fact keys;
they cannot guarantee coverage of every paraphrase in the hidden nights.
If a valid rule fails or compiles to the wrong AST, send Member 2 the exact
rule text, expected AST/fact key, and observed error or AST so the wording
can be added as a regression case.

## Landing

The current [team workflow](../../docs/TEAM_GITHUB_WORKFLOW.md) lands changes
on synchronized `main`. The changes were prepared and verified locally on
`feature/compiler` with the current upstream integration code. Before
landing, sync again and review only `app/compiler/` and `tests/compiler/`.
