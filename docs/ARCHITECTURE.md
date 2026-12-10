# Architecture

How Night Watch fits together, and why it is built this way.

The official documents in `docs/specifications/` are the source of truth.
Where this document paraphrases them, the official text wins.

---

## 1. System architecture

Night Watch is a single HTTP service. It holds the state of every simulated
night in memory and answers one request per event.

```
                    ┌──────────────────────────────┐
                    │        The grader            │
                    │  streams many nights at once │
                    └──────────────┬───────────────┘
                                   │ HTTPS
                                   ▼
                    ┌──────────────────────────────┐
                    │         FastAPI app          │
                    │   GET /health  POST /decide  │
                    └──────────────┬───────────────┘
                                   │
              ┌────────────────────▼────────────────────┐
              │              app.gateway                 │
              │  routing · validation · sessions        │
              │  sequencing · caching · history          │
              └──┬──────────────┬──────────────┬────────┘
                 │              │              │
    ┌────────────▼───┐  ┌───────▼────────┐  ┌──▼──────────────┐
    │  app.compiler  │  │ app.features   │  │   app.engine    │
    │   English→AST  │  │ facts/features │  │ eval + banking  │
    └────────────────┘  └───────┬────────┘  └──┬──────────────┘
                                 │              │
                                 └──────────────┘
                                    engine uses
                                    features
                          ┌────────────────────┐
                          │     app.core       │
                          │ models · constants │
                          │ contracts · excs   │
                          └────────────────────┘
```

Four modules, four owners, one shared core.

| Module      | Owner    | Owns                                                      |
| ----------- | -------- | --------------------------------------------------------- |
| `core`      | Leader   | The models, constants, contracts and exceptions everyone codes against |
| `gateway`   | Member 1 | HTTP, validation, sessions, sequencing, caching, history   |
| `compiler`  | Member 2 | English → AST, keyword mapping, failure reporting          |
| `features`  | Member 3 | Built-in facts, historical features, time windows          |
| `engine`    | Member 4 | Condition evaluation, the decision pipeline, the ledger    |

### The dependency direction

```
gateway ──> compiler
      ├──> features
      └──> engine ──> features
                    └──> core
```

`core` imports nothing from the four modules. `features` never imports
`engine` or `gateway`. `compiler` never imports `features`, `engine` or
`gateway`. `engine` never imports `gateway`.

This is the whole reason the import graph stays acyclic, and it is the reason
the contract files can declare every signature in one place: nobody has to
guess who calls whom.

### Why the split is where it is

The split follows the **mutation boundary**, not the layering intuition:

* The gateway owns *sequencing* state: which `seq` is next, what is cached,
  what is in the history.
* The engine owns *banking* state: balances, holds, freezes, verdicts.
* The features module owns *no* state at all. It is a pure function of
  (event, history, session) → facts.
* The compiler owns *no* state at all. It is a pure function of
  ruleset → compiled ruleset.

The two pure modules are the easiest to test and the hardest to get subtly
wrong, so they get clean interfaces with no side effects. The two stateful
modules each have exactly one owner, so no two people can disagree about
who writes what.

---

## 2. Request lifecycle

One `POST /decide` call, end to end.

```
  grader
    │  POST /decide  {event JSON}
    ▼
  ┌───────────────────────────────────────────────┐
  │ 1. Parse the body                             │
  │    not JSON / not an object → 400 MALFORMED_ │
  │    JSON                                    │  ┌──────────────────┐
  │                                              │  │ 400 MALFORMED_   │
  ├───────────────────────────────────────────────┤  │ 400 MISSING_     │
  │ 2. Validate against the request schema      │  │ 400 INVALID_     │
  │    missing/null field  → 400 MISSING_FIELD   │  │ 400 UNKNOWN_TYPE │
  │    impossible value   → 400 INVALID_FIELD    │  │ 400 UNKNOWN_     │
  │    unknown type       → 400 UNKNOWN_TYPE     │  │ 400 UNKNOWN_     │
  │                                              │  │ 409 PAYLOAD_     │
  │    Each invalid event has exactly ONE        │  │ 409 STALE_SEQ    │
  │    problem, so the checks run in order and   │  │ 422 COMPILATION_ │
  │    stop at the first failure.                │  │                  │
  ├───────────────────────────────────────────────┤  │  every 4xx has  │
  │ 3. Take the session lock                     │  │  the body       │
  │    per session, never global.                │  │  {"error": "..."}│
  ├───────────────────────────────────────────────┤  └──────────────────┘
  │ 4. Is this a duplicate of a seq we answered? │
  │    same payload  → return the cached body    │
  │    other payload → 409 PAYLOAD_MISMATCH      │
  │    behind the night → 409 STALE_SEQ          │
  ├───────────────────────────────────────────────┤
  │ 5. Is this seq's turn?                       │
  │    yes → process it                          │
  │    no  → queue it and await its own response │
  ├───────────────────────────────────────────────┤
  │ 6. Process the event                         │
  │    SESSION_START → config + accounts + rules │
  │    RULES_UPDATE  → compile, then swap        │
  │    money event   → the decision pipeline    │
  │    other         → plain ACK                │
  ├───────────────────────────────────────────────┤
  │ 7. Commit to history, cache the response     │
  │    under the seq, drain any pending events   │
  │    that now have their turn.                 │
  └───────────────────────────────────────────────┘
                   │
                   ▼
        200 + the decision body
```

Two things are worth noticing.

**The lock is per session.** Several nights run at the same time; only one
event may mutate a given session at a time. A global lock would serialise
the whole service and lose the concurrency marks.

**The whole request must fit in 8 seconds**, including compiling the
ruleset. Compiling is fast, but the gateway must not compile on every
event: only on `SESSION_START` and `RULES_UPDATE`.

---

## 3. Session lifecycle

A session is one simulated night. Nights are fully isolated: no state
carries over from one to another.

```
  POST /decide  SESSION_START  (seq 1)
        │
        ▼
  ┌─────────────────┐
  │ session created │
  │                 │   config.accounts → AccountState, one per A- account,
  │                 │   each with its opening balance
  │                 │
  │   rules compiled│   the ruleset is compiled here, once
  │   (or not)      │   if compilation fails: 422, the night keeps its
  │                 │   config and accounts but has NO rules
  └────────┬────────┘
           │
           │  LOGIN, SIM_SWAP, TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY,
           │  SALARY_CREDIT, REMITTANCE_IN, ANALYST_VERDICT, DEVICE_CHANGE,
           │  PASSWORD_RESET, BENEFICIARY_ADD
           ▼
  ┌─────────────────┐
  │ the night runs  │   balances change, holds open and close,
  │                 │   freezes stick, history grows
  │                 │
  │   RULES_UPDATE  │   a new ruleset replaces the old one, atomically
  │   (any time)    │   the old one stays in force if the new one fails
  └────────┬────────┘
           │
           │  POST /decide  SESSION_END  (seq N)
           ▼
  ┌─────────────────┐
  │ night over      │   the state may stay in memory for the rest of the
  │                 │   evaluation window; nothing leaks into another night
  └─────────────────┘
```

`SESSION_START` is always `seq = 1` and `SESSION_END` is always `seq = N`.
The grader sends `SESSION_START` alone and waits for the ACK before sending
anything else in that night.

### Ruleset installation is atomic

```
  RULES_UPDATE arrives
        │
        ▼
  compile the new ruleset        ← may fail
        │
    ┌───┴────┐
    │        │
  success   failure
    │        │
    │        └──► 422 {"error": "COMPILATION_FAILED"}
    │             the PREVIOUS ruleset stays in force
    │             the event still takes its seq turn
    │             a duplicate of it gets the same 422
    ▼
  swap the ruleset in
```

On failed `SESSION_START` compilation, the gateway retains the config and
opening accounts and installs a ruleset with zero rules and the supplied
default decision and reason. The synchronous compiler runs in a worker
thread so other sessions can continue during compilation.

---

## 4. Event sequencing

Events of a night may arrive out of order, twice, late, or never.

```
  time ──────────────────────────────────────────────►

  seq:  1     2     3     4     5     6     7
        │     │     │     │     │     │     │
  arrive │     │  ┌──┘  ┌──┘     │     │     │
        │     │  │     │        │     │     │
        ▼     ▼  ▼     ▼        ▼     ▼     ▼
        ✓     ✓  wait  ✓        wait  ✓     ✓
        proc  proc ↑     proc    ↑     proc  proc
                    │           │
                    └── later ──┘
```

**Pending events.** An event whose `seq` is not yet its turn is *pending*.
It waits without blocking anything: the gateway keeps accepting events for
that session, and the moment the missing `seq` arrives, the pending event is
drained and processed in `seq` order.

A pending request must never block the arrival of the missing sequence
number. In practice this means the wait for a gap must not hold the session
lock.

**Gap timeout.** When a gap has been open longer than `gap_timeout_ms`
(1500 ms by default, configurable per night), the night gives up on the gap
and moves past it. Otherwise one lost event would freeze the whole night and
every later check on it would fail.

**Duplicates.** Within a session and sequence, compare the validated
payload, ignoring `received_at`. Pending duplicates share a response
future. The gateway caches the original status and body under its `seq`
for replay after rules change or the session ends.

**Payload mismatch.** The same `seq` with a *different* payload is a
`PAYLOAD_MISMATCH` (409). The night continues.

**Stale seq.** An event whose `seq` is behind the night's current position
and is not in the cache is a `STALE_SEQ` (409).

---

## 5. Rule compilation

The desk speaks rules; the engine runs them. The compiler is the bridge.

```
  spoken English                      the exact rule
  ─────────────────                   ───────────────
  "If the customer's SIM was swapped  {id: "R-ATO-02",
   60 minutes ago or less, and it's a   when: {all: [
   transfer to a payee they have never     {fact: "f.mins_since_sim_swap",
   paid before, and on top of both of        op: "lte", value: 60},
   those either the amount is 50000       {fact: "counterparty.is_new",
   Taka or more or the account has           op: "eq", value: true},
   already sent 1 or more outgoing         {any: [
   payments ... in the 10 minutes             {fact: "event.amount",
   before this one, then decline it as        op: "gte", value: 50000},
   an account takeover, freeze the            {fact: "f.out_count_10m",
   account, and don't check any further       op: "gte", value: 1}]}]},
   rules."                             then: {decision: "DECLINE",
                                           reason: "ACCOUNT_TAKEOVER",
                                           freeze: true},
                                        stop: true}
```

The output is exactly the rule language's own shape (Rule Language 1.1):
a condition tree of leaves and `all`/`any`/`not` groups, an outcome, and a
stop flag.

Three things about the compiler:

**It is pure.** Ruleset in, compiled ruleset out. It never touches a
session. This is what makes the 422 path safe: a failed compilation leaves
the previous ruleset exactly as it was.

**The wording is free; the meaning is fixed.** The same rule may be said
differently after an update, with the outcome first or last, in one sentence
or two. The compiler has to survive that. The keyword table in Rule Language
section 2 is the vocabulary; the conventions in 1.7 are the grammar.

**It never invents a fact.** A rule that mentions something the table does
not define reads a *missing* fact. It is not a compilation failure
(Rule Language 1.1 and 1.6 item 5).

The compiler also reports the **required facts**: every fact name the
enabled rules read. That set includes any event fields read by the rules. The HTTP response
omits `event.*` paths from its facts map.

---

## 6. Feature computation

```
  event + history + session
            │
            ▼
   ┌──────────────────┐
   │  compute_facts   │   only the facts the enabled rules read
   └────────┬─────────┘
            │
   ┌────────┴───────────────────────────────┐
   │                                        │
   ▼                                        ▼
 built-in facts                    historical features
 account.balance                   f.out_count_10m
 txn.hour                          f.mins_since_sim_swap
 txn.geo_is_home                   f.failed_logins_45m
 txn.amount_pct_of_monthly_avg     f.last_memo
 counterparty.is_new               ...
 counterparty.first_seen_days
 counterparty.confirmed_fraud
 counterparty.mins_since_beneficiary_add
```

Facts are computed against **pre-event state**: the session state as it is
*before* the current event is committed to the history. The current event
participates only where the specification says so — some features count it
("The current event also counts if it qualifies"), most do not ("The
current event does not count").

Two rules that are easy to get wrong:

**History is everything already processed.** Every valid, non-duplicated
event, in `seq` order, *whatever decision it got*. Including events from
before a `RULES_UPDATE` — a rule that arrives mid-night still sees
everything that happened before it.

**A missing fact is data, not an error.** A feature that has no value
("Missing if there is none") is present in the facts map with the value
`null`. It is never absent from the map, and it never raises. A rule leaf
reading it with any operator except `is_missing` is then **false**.

---

## 7. The banking decision pipeline

Every valid, new money event goes through these steps in this order. The
first step that produces a response ends the pipeline, except that steps
5-7 always follow step 4.

```
  money event
      │
      ▼
  ┌─────────────────────────────────────────┐
  │ 1. MONEY COMING IN                      │  SALARY_CREDIT, REMITTANCE_IN
  │    credit the amount, APPROVE, [NONE]   │  → the pipeline ends here
  ├─────────────────────────────────────────┤
  │ 2. FROZEN ACCOUNT                       │  DECLINE, [ACCOUNT_FROZEN]
  │    the account is frozen                │
  ├─────────────────────────────────────────┤
  │ 3. FUNDS                               │  DECLINE, [INSUFFICIENT_FUNDS]
  │    available balance < amount           │
  ├─────────────────────────────────────────┤
  │ 4. RULE ENGINE                         │  evaluate the live ruleset
  │    facts → conditions → decision        │
  ├─────────────────────────────────────────┤
  │ 5. HOLD CAPACITY                       │  HOLD but this hour is full
  │    → APPROVE, [HOLD_CAPACITY_EXCEEDED]  │  matched_rules does not change
  ├─────────────────────────────────────────┤
  │ 6. FREEZE                              │  final DECLINE + any matched freeze
  │    actions += [FREEZE]                  │
  ├─────────────────────────────────────────┤
  │ 7. APPLY AND STORE                     │  apply the money effect,
  │    debit / reserve / nothing            │  set balance_after,
  └─────────────────────────────────────────┘  store the response
```

Non-money events skip all of it and get the plain ACK.

### The ledger

| Event                | APPROVE                | HOLD                        | DECLINE |
| -------------------- | ----------------------- | --------------------------- | ------- |
| Money in             | credit the amount      | —                           | —       |
| Money out            | debit the amount       | reserve the amount          | nothing |
| Money out, frozen    | —                       | —                           | nothing |
| Money out, no funds  | —                       | —                           | nothing |

The **available balance** is what is left after every approved debit, every
reserved hold and every credit so far. A hold lowers it immediately and
keeps it lowered until an analyst decides.

Money always comes in, even into a frozen account.

An approved `INTERNAL` transfer credits the receiving `A-` account
immediately. A held one credits it only if an analyst later says LEGIT.

### Holds and analyst capacity

The analysts take at most `hold_capacity_per_hour` holds in each hour, by
the Dhaka clock, in which the held events happened. Only **final** HOLDs use
capacity; a HOLD turned into an APPROVE at step 5 does not.

Capacity never comes back during that hour — not even when an analyst
resolves a hold.

### Analyst verdicts

An `ANALYST_VERDICT` names an earlier event by `ref_seq`.

| The referenced event        | FRAUD                 | LEGIT                        |
| --------------------------- | --------------------- | ---------------------------- |
| was HOLD, still open        | release the amount    | capture it; credit the receiver if INTERNAL |
| anything else               | no money effect       | no money effect              |

A `FRAUD` verdict on a `TRANSFER` also marks the payee as a confirmed
fraudster, whatever the decision on that transfer was. From then on
`counterparty.confirmed_fraud` is true for every transfer to that payee. A
repeated verdict changes nothing more.

### Freeze

A freeze lasts for the rest of the night and cannot be undone. Every later
money-out event from a frozen account is declined at step 2. Money coming in
is not affected.

---

## 8. The response

```
  {
    "decision":      "APPROVE" | "HOLD" | "DECLINE" | "ACK",
    "reason_codes":  ["ACCOUNT_TAKEOVER", ...],
    "matched_rules": ["R-ATO-03", ...],       in evaluation order
    "actions":       [{"type": "FREEZE", "account_id": "A-113"}],
    "balance_after": 65000,                   money events only
    "facts":         {"f.mins_since_sim_swap": 15, ...},
    "explanation":   "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: ..."
  }
```

Every non-money event answers exactly:

```json
{"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
```

The `facts` map carries the value of **every feature and every built-in fact
that an enabled rule of the live ruleset reads**, with `null` for a missing
value. It must **not** echo `event.*` fields, must not include disabled
rules' facts, and must not include features no rule reads. Each value is
graded separately, so the names have to be exactly right.

The explanation is required on every money event and is not scored. It
should be faithful to the rules and facts that produced the decision.
