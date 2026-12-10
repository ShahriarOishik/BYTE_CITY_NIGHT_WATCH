# Contracts

Every shared interface and model contract. The authoritative, executable
version of these signatures lives in `app/core/contracts.py`; the
authoritative, executable version of the models lives in
`app/core/models.py`.

**A signature here is binding.** Changing one needs team leader approval
(see `docs/TEAM_RULES.md`).

---

## Contents

- [Shared rules](#shared-rules)
- [Ownership](#ownership)
- [Models](#models)
- [Exceptions](#exceptions)
- [Compiler interface](#compiler-interface)
- [Features interface](#features-interface)
- [Engine interface](#engine-interface)
- [Gateway interface](#gateway-interface)
- [Constants](#constants)

---

## Shared rules

These hold for every module, every function.

1. **Sync unless stated.** Every function is synchronous unless its
   signature says `async`. The only `async` functions are the gateway's
   request handlers.
2. **Explicit state ownership.** A function may only mutate the state its
   module owns. See the ownership table below.
3. **Missing values are data, not errors.** A fact with no value is present
   in the map with the value `None`. It never raises and is never absent.
4. **No circular imports.** `core` imports nothing from the team modules;
   `features` imports nothing from `engine` or `gateway`; `compiler`
   imports nothing but `core`.
5. **Pure functions stay pure.** The compiler and the feature engine never
   mutate their arguments.
6. **Determinism.** The same input always gives the same output. No time,
   no randomness, no ordering that depends on anything but `seq`.
7. **Error propagation.** Only the gateway turns exceptions into HTTP
   responses. A module raises the exception from
   `app/core/exceptions.py`; it never builds an HTTP body itself.

---

## Ownership

| State                                          | Owner         |
| ---------------------------------------------- | ------------- |
| Session table (which sessions exist)            | Gateway       |
| `expected_seq`, `last_seq`                      | Gateway       |
| `pending_events`                                | Gateway       |
| `cached_responses`                              | Gateway       |
| `history`                                       | Gateway       |
| `ruleset` / `ruleset_version`                   | Gateway       |
| `accounts` (opening construction)              | Gateway       |
| `accounts` (ledger balances, `frozen`)          | Engine        |
| `holds`                                         | Engine        |
| `frozen_accounts`                               | Engine        |
| `hold_capacity_used`                            | Engine        |
| `confirmed_fraud_counterparties`                | Engine        |
| `config`                                        | Gateway       |

The gateway is the **sole owner of event sequencing, response caching and
committing events to history**. The banking engine owns **every** mutation
of balances, holds, freezes and verdicts. The compiler and the feature
engine never mutate banking state.

---

## Models

All from `app/core/models.py`. Field names match the official
specifications exactly, so a value can be traced from the wire to the wire
without renaming.

### Event

```python
class Event(BaseModel):
    # envelope -- on every event
    session_id: str
    seq: int
    type: EventType
    ts: datetime            # when it happened; strictly increasing with seq
    received_at: datetime   # when the server got it; never earlier than ts

    # type-specific fields; None when the event does not carry them
    customer: Customer | None
    account_id: str | None
    amount: int | None
    rail: Rail | None
    memo: str | None
    source: str | None
    source_country: str | None
    device_id: str | None
    geo: str | None
    agent_id: str | None
    card_id: str | None
    entry_mode: str | None
    biller_category: str | None
    old_device_id: str | None
    new_device_id: str | None
    method: str | None
    success: bool | None
    counterparty: Counterparty | None
    merchant: Merchant | None
    beneficiary: Beneficiary | None
    ref_seq: int | None
    verdict: Verdict | None
    config: SessionConfig | None     # SESSION_START
    rules: RawRuleset | None         # RULES_UPDATE
```

The gateway projects the type-specific wire schema before constructing the
model so unlisted fields cannot affect evaluation or idempotency.

### AccountState

```python
class AccountState(BaseModel):
    account_id: str
    customer_id: str
    balance: int      # the AVAILABLE balance
    frozen: bool
```

`balance` is what is left after every approved debit, every reserved hold
and every credit so far.

### SessionConfig

```python
class SessionConfig(BaseModel):
    night_start: datetime
    night_end: datetime
    hold_capacity_per_hour: int
    gap_timeout_ms: int
    accounts: list[AccountConfig]
    rules: RawRuleset | None
```

### SessionState

```python
class SessionState(BaseModel):
    session_id: str
    config: SessionConfig | None

    ruleset: CompiledRuleset | None
    ruleset_version: str | None

    expected_seq: int = 1
    last_seq: int = 0
    pending_events: dict[int, PendingEvent]
    cached_responses: dict[int, CachedResponse]

    accounts: dict[str, AccountState]
    holds: dict[int, HoldRecord]          # keyed by the creating event's seq
    frozen_accounts: set[str]
    hold_capacity_used: dict[int, int]    # keyed by the Dhaka clock hour

    confirmed_fraud_counterparties: set[str]

    history: list[HistoryEntry]           # seq order

    started: bool = False
    ended: bool = False
```

### CompiledCondition

```python
class CompiledCondition(BaseModel):
    kind: Literal["leaf", "all", "any", "not"]
    fact: str | None      # set on leaves
    op: Operator | None   # set on leaves
    value: Any            # set on leaves
    children: list[CompiledCondition]     # set on groups
```

Four shapes (Rule Language 1.3):

| Shape     | True when                                  | Empty |
| --------- | ------------------------------------------ | ----- |
| `leaf`    | the comparison of `fact` with `value` is true | —   |
| `all`     | every child is true                        | true  |
| `any`     | at least one child is true                 | false |
| `not`     | the child is false                         | —     |

### CompiledRule / CompiledRuleset

```python
class CompiledRule(BaseModel):
    id: str
    priority: int
    enabled: bool
    when: CompiledCondition
    then: CompiledOutcome
    stop: bool                      # True = "don't check any further rules"
    required_facts: frozenset[str]
    text: str                       # the original English

class CompiledRuleset(BaseModel):
    version: str
    default: CompiledOutcome
    rules: list[CompiledRule]
    required_facts: frozenset[str]  # union over the ENABLED rules
```

`CompiledRuleset.enabled_rules()` returns the enabled rules in evaluation
order: lower `priority` first, ties broken by `id` ascending.

### CompiledOutcome

```python
class CompiledOutcome(BaseModel):
    decision: Decision        # APPROVE | HOLD | DECLINE
    reason: ReasonCode = ReasonCode.NONE
    freeze: bool = False      # only meaningful on a DECLINE rule
```

### HoldRecord

```python
class HoldRecord(BaseModel):
    seq: int                      # the seq of the event that created it
    account_id: str
    amount: int
    verdict: Verdict | None
    open: bool = True
    created_ts: datetime | None
    hour: int | None              # the Dhaka clock hour, for capacity
    counterparty_account_id: str | None   # the receiver, if INTERNAL
```

### RuleResult / RuleEvaluationResult

```python
class RuleResult(BaseModel):
    rule_id: str
    matched: bool
    outcome: CompiledOutcome | None
    facts: FactsMap

class RuleEvaluationResult(BaseModel):
    matched_rules: list[str]       # in evaluation order
    decision: Decision
    reason_codes: list[ReasonCode]
    actions: list[dict[str, Any]]
    facts: FactsMap
    explanation: str
    rule_results: list[RuleResult]
```

### HTTPResult

```python
class HTTPResult(BaseModel):
    status_code: int
    body: dict[str, Any]
    is_error: bool = False
```

`HTTPResult.error(code)` builds the official error body `{"error": "<CODE>"}`
with the status from `ERROR_STATUS_CODES`. `HTTPResult.ok(body)` builds a
200.

### PendingEvent / CachedResponse / HistoryEntry

```python
class PendingEvent(BaseModel):
    event: Event
    received_at: datetime

class CachedResponse(BaseModel):
    seq: int
    payload_hash: str     # to tell a duplicate from a payload mismatch
    status_code: int
    body: dict[str, Any]

class HistoryEntry(BaseModel):
    seq: int
    type: EventType
    ts: datetime
    received_at: datetime
    account_id: str | None
    customer_id: str | None
    device_id: str | None
    card_id: str | None
    agent_id: str | None
    geo: str | None
    amount: int | None
    memo: str | None
    method: str | None
    new_device_id: str | None
    beneficiary_account_id: str | None
    counterparty_account_id: str | None
    counterparty_first_seen: date | None
    success: bool | None
    decision: Decision | None
    reason_codes: list[ReasonCode]
```

---

## Exceptions

All from `app/core/exceptions.py`. Every one carries the official
`error_code`, so the gateway can serialise it without a second mapping.

| Exception                  | Status | Error code            |
| -------------------------- | ------ | --------------------- |
| `MalformedJsonError`       | 400    | `MALFORMED_JSON`      |
| `MissingFieldError`        | 400    | `MISSING_FIELD`       |
| `InvalidFieldError`        | 400    | `INVALID_FIELD`       |
| `UnknownEventTypeError`    | 400    | `UNKNOWN_TYPE`        |
| `UnknownSessionError`      | 400    | `UNKNOWN_SESSION`     |
| `UnknownAccountError`      | 400    | `UNKNOWN_ACCOUNT`     |
| `PayloadMismatchError`     | 409    | `PAYLOAD_MISMATCH`    |
| `StaleSeqError`            | 409    | `STALE_SEQ`           |
| `CompilationFailedError`   | 422    | `COMPILATION_FAILED`  |

Plus two internal ones, which are bugs rather than grader-visible
conditions:

| Exception                  | Meaning                                                    |
| -------------------------- | ---------------------------------------------------------- |
| `ContractViolationError`   | A module broke the shared contract. Fix the code.          |
| `UnsupportedFeatureError`  | A keyword is not in the table. Never compute it yourself.   |

---

## Compiler interface

Owner: Member 2. Module: `app/compiler/compiler.py`.

```python
def compile_ruleset(raw: RawRuleset) -> CompiledRuleset
def compile_rule_text(rule_id: str, text: str) -> CompiledRule
def required_facts(ruleset: CompiledRuleset) -> frozenset[str]
```

**`compile_ruleset`** — compiles a whole ruleset. Pure. Returns the rules
in evaluation order with the union of the facts the enabled rules read.
Raises `CompilationFailedError` when a rule cannot be compiled.

**`compile_rule_text`** — compiles one rule's English. Returns the compiled
rule with `priority=0` and `enabled=True`; the caller overwrites them with
the wire values. Raises `CompilationFailedError`.

**`required_facts`** — every fact name the enabled rules read, including
`event.*` for evaluation. The HTTP facts map omits those fields.

Internal helpers: `parse_condition`, `parse_outcome`, `parse_stop_flag`,
`validate_condition`, `extract_facts`.

Contract notes:

- Never mutates `raw`; never touches session state.
- Raises **only** `CompilationFailedError`.
- Compiling counts towards the 8-second request budget, so the gateway must
  compile only on `SESSION_START` and `RULES_UPDATE`. The gateway calls the
  synchronous compiler in a worker thread.
- A rule that mentions something the keyword table does not define is
  **not** a failure: it reads a missing fact.

---

## Features interface

Owner: Member 3. Module: `app/features/features.py`.

```python
def compute_facts(
    event: Event, state: SessionState, required: frozenset[str]
) -> FactsMap

def compute_feature(
    name: str, event: Event, history: list[HistoryEntry]
) -> FactValue

def compute_builtin_fact(
    name: str, event: Event, state: SessionState
) -> FactValue

def compute_event_field(event: Event, path: str) -> FactValue
```

**`compute_facts`** — computes the requested facts. `state` is the session
state **before** the current event is committed to history. Returns a map
with every requested name present; a fact with no value is `None`. Raises
nothing. **Must not mutate `state`.**

**`compute_feature`** — one feature keyword. Returns the value or `None`.
Raises `UnsupportedFeatureError` for an unknown keyword.

**`compute_builtin_fact`** — one built-in keyword (`account.balance`,
`txn.*`, `counterparty.*`). Returns the value or `None` when it does not
apply to this event.

**`compute_event_field`** — one dotted path such as `event.amount`. A path
absent from the event, or whose value is null, is missing (`None`).

Aggregations, all pure and all taking the same shape:

```python
def count_events(history, event, event_types, key_field, window_minutes, include_current=False) -> int
def sum_amounts(history, event, event_types, key_field, window_minutes, include_current=False) -> int
def max_amount(history, event, event_types, key_field, window_minutes, include_current=False) -> FactValue
def count_distinct(history, event, event_types, key_field, value_field, window_minutes, include_current=False) -> int
def minutes_since(history, event, event_types, key_field) -> FactValue
def latest_event_field(history, event, event_types, key_field, value_field) -> FactValue
```

Registry: `is_feature(name)`, `is_builtin_fact(name)`, `is_event_field(name)`.

Contract notes:

- **Read-only.** Never mutate `state` or `history`.
- History is every valid, non-duplicated event already processed, in `seq`
  order, whatever decision it got — including events from before a
  `RULES_UPDATE`.
- A past event counts only if it has the same value as the current event at
  the feature's key. If the current event has no value there, the feature is
  missing.
- "In the W minutes before this event (both ends included)" means the
  event's `ts` lies in `[t - W, t]`, where `t` is this event's `ts`.
  Minutes are whole minutes, rounded down.
- `include_current` follows each feature's definition: most features say
  "The current event does not count"; a few say "The current event also
  counts if it qualifies."
- "Values of different types differ": a value of one type is never equal
  to a value of another type.

---

## Engine interface

Owner: Member 4. Modules: `app/engine/evaluator.py`,
`app/engine/banking.py`.

### Evaluation

```python
def evaluate_condition(condition: CompiledCondition, facts: FactsMap) -> bool
def evaluate_ruleset(ruleset: CompiledRuleset, facts: FactsMap) -> RuleEvaluationResult
def evaluate_leaf(condition: CompiledCondition, facts: FactsMap) -> bool
def compare_values(op: Operator, fact_value: object, expected: object) -> bool
def build_explanation(result: RuleEvaluationResult) -> str
```

All pure, all deterministic, none raise.

- A condition is exactly true or false. No third value.
- For every operator except `is_missing`, a leaf is **false** when the fact
  is missing, null, or of an unexpected type — including `neq` and
  `not_in`.
- Types are strict: booleans are not numbers, a string is not a number,
  and `eq`/`neq` compare strings exactly (case-sensitive, no trimming).
- `eq`/`neq` compare values of the same JSON type. `in`/`not_in` compare
  against an array; an element of a different type never equals the fact.
- `contains_any` compares after Unicode NFC normalisation and lower-casing
  both sides; an empty array is false.
- `is_missing` ignores its value: true when the fact is missing or null.
- Rules are evaluated in order: lower `priority` first, ties broken by `id`
  ascending. Disabled rules are skipped completely.
- A rule that **matches** with `stop=True` ends the evaluation. A rule that
  does not match has no effect, whatever its stop flag.
- The organizers clarified that the strictest evaluated match wins
  (`DECLINE > HOLD > APPROVE`). Keep every evaluated matching rule ID in
  `matched_rules`. Only matches with the winning decision contribute
  reasons, in evaluation order. The team provisionally deduplicates
  those reasons by first occurrence. If no rule matches, use the default
  decision and reason.

### Banking

```python
def decide(event: Event, state: SessionState) -> HTTPResult
def apply_verdict(event: Event, state: SessionState) -> HTTPResult
```

**`decide`** — runs the pipeline of Problem Statement 10.2 and applies the
money effect. **May mutate `state`**; it is the only place balances,
holds, freezes and confirmed fraud counterparties change. Raises
`UnknownAccountError` when the event's account is unknown. Returns the
response body; the gateway stores it under the `seq`.

**`apply_verdict`** — applies an `ANALYST_VERDICT`. May mutate `state`.
Returns the plain ACK.

Pipeline steps, each returning `None` when it does not apply:

```python
def step_money_in(event, state) -> HTTPResult | None
def step_frozen_account(event, state) -> HTTPResult | None
def step_insufficient_funds(event, state) -> HTTPResult | None
def step_rule_engine(event, state) -> tuple[str, list[str], list[dict], dict]
def step_hold_capacity(event, state, decision, reason_codes) -> tuple[str, list[str]]
def step_freeze(event, state, decision, actions) -> list[dict]
def step_apply_and_store(event, state, decision) -> int
```

Ledger helpers, all of which may mutate `state`:

```python
def credit_account(state, account_id, amount) -> int
def debit_account(state, account_id, amount) -> int
def reserve_hold(state, event, amount) -> int
def release_hold(state, hold_seq) -> int
def capture_hold(state, hold_seq) -> int
def freeze_account(state, account_id) -> None
def use_hold_capacity(state, event) -> int
def confirm_fraud_counterparty(state, account_id) -> None
```

Contract notes:

- Money coming in is always credited, even into a frozen account.
- `HOLD` **reserves**: the available balance drops immediately and stays
  dropped until an analyst decides.
- `DECLINE` changes nothing.
- An approved `INTERNAL` transfer credits the receiver immediately; a held
  one only on a LEGIT verdict.
- Hold capacity is counted by the Dhaka clock hour of the held event, and
  only final HOLDs use it.
- Capacity never comes back during that hour.
- When the final decision is DECLINE, any evaluated, matched DECLINE rule
  with `freeze=True` can trigger the freeze. The existing rule results and
  matched IDs carry the information needed to check the full set. A freeze
  cannot be undone.
- A `FRAUD` verdict on a transfer marks the payee as a confirmed fraudster
  for the rest of the night, whatever the decision on that transfer was.

---

## Gateway interface

Owner: Member 1. Modules: `app/gateway/service.py`,
`app/gateway/routes.py`, `app/main.py`.

```python
async def handle_event(event: Event) -> HTTPResult
def get_state(session_id: str) -> SessionState | None
```

**`handle_event`** — the whole request. Returns the response; raises
nothing, because every expected condition is expressed as an `HTTPResult`
with an error code.

**`get_state`** — the live session state, or `None`.

Session lifecycle:

```python
def get_or_create_session(session_id: str) -> SessionState
async def start_session(event: Event, state: SessionState) -> HTTPResult
def end_session(event: Event, state: SessionState) -> HTTPResult
async def update_rules(event: Event, state: SessionState) -> HTTPResult
```

Sequencing and idempotency:

```python
def payload_hash(event: Event) -> str
def check_duplicate(event: Event, state: SessionState) -> HTTPResult | None
def commit_to_history(event: Event, state: SessionState) -> None
def cache_response(event: Event, state: SessionState, result: HTTPResult) -> None
def store_pending(event: Event, state: SessionState) -> None
def drain_pending(state: SessionState) -> list[Event]
```

Concurrency:

```python
def session_lock(session_id: str) -> asyncio.Lock
async def wait_for_gap(state: SessionState, timeout_ms: int) -> bool
```

Validation:

```python
def parse_event(payload: Any) -> Event
def validate_event(event: Event) -> None
def error_response(exc: NightWatchError) -> HTTPResult
```

Contract notes:

- The gateway is the **sole owner** of event sequencing, response caching
  and committing events to history.
- The lock is **per session**, never global.
- A pending event must never block the arrival of the missing sequence
  number: the gap wait must not hold the session lock. Pending HTTP calls
  await their own event's result, and identical deliveries share it.
- A duplicate delivery gets **exactly** the response the first time gave,
  even if the rules have changed since.
- Within a session, pending and completed duplicates have the same `seq`
  and normalized payload. Ignore `received_at` for identity and compare
  every other recognized field, including `ts`. A conflicting payload
  at the same `seq` is `PAYLOAD_MISMATCH` (409).
- A `seq` behind the night with no cached response is `STALE_SEQ` (409).
- Ruleset installation is **atomic**: compile first, swap second. A failed
  update leaves the previous ruleset in force. On initial compilation
  failure the gateway installs a default-only ruleset using the supplied
  decision and reason. Both failures take their turn and are cached.
- Each invalid test event has **exactly one** problem, so the validation
  checks the fields in a fixed order and stops at the first failure.
- The whole request must fit in 8 seconds.

---

## Constants

All from `app/core/constants.py`. Frozen: they are transcribed from the
official documents.

`EventType` · `Decision` · `ReasonCode` · `ErrorCode` · `Rail` ·
`EntryMode` · `Verdict` · `Segment` · `AgeBand` · `Operator` ·
`ConditionKind`

Sets:

```python
MONEY_OUT_EVENT_TYPES  # TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY
MONEY_IN_EVENT_TYPES   # SALARY_CREDIT, REMITTANCE_IN
MONEY_EVENT_TYPES      # both together
RULE_DECISIONS         # APPROVE, HOLD, DECLINE
FRAUD_REASON_CODES     # the five fraud families
SYSTEM_REASON_CODES    # ACCOUNT_FROZEN, INSUFFICIENT_FUNDS, HOLD_CAPACITY_EXCEEDED
ARRAY_OPERATORS        # in, not_in, contains_any
NUMERIC_OPERATORS      # gt, gte, lt, lte
IGNORED_VALUE_OPERATORS  # is_missing
STRICT_OPERATORS       # every operator except is_missing
```

Maps:

```python
ERROR_STATUS_CODES     # ErrorCode -> HTTP status
OUTCOME_WORDS          # the spoken form of every outcome keyword
```

Limits:

```python
MAX_CONDITION_DEPTH = 5
REQUEST_TIMEOUT_SECONDS = 8
DEFAULT_GAP_TIMEOUT_MS = 1500
DEFAULT_HOLD_CAPACITY_PER_HOUR = 5
HEALTH_READINESS_SECONDS = 90
TIMEZONE_OFFSET = "+06:00"
```

Prefixes: `EVENT_FACT_PREFIX = "event"`, `FEATURE_FACT_PREFIX = "f"`,
`BUILTIN_FACT_PREFIX = "txn"`.
