# Open questions

Genuine ambiguities in the official documents, found while building the
foundation. Each one records what the documents actually say, why it is
ambiguous, and the reading the team has provisionally adopted.

**Nothing here was invented silently.** Where the team has adopted a
provisional reading, it is marked as such, and it is the first thing to
revisit if the hidden nights score badly.

The documents:
`Night_Watch_Problem_Statement.pdf` (PS) and `Night_Watch_Rule_Language.pdf`
(RL).

---

## Q1. Multiple matching rules: which decision wins? — **OPEN, most important**

**What the documents say.**

PS 8.2: `matched_rules` is "Rule ids in evaluation order. [] if no rule
matched or rules were not evaluated." Nothing says what the *decision* is
when several rules match.

RL 1.2 defines `priority`: "Lower is evaluated first. Ties are broken by id
in ascending code-point order." RL 1.1 defines `stop`: "If this rule
**matches**, no later rule is evaluated."

RL 1.7 shows the stop words: `stop` is true for "don't check any further
rules" and false for "keep checking the rest".

**Why it is ambiguous.**

Two readings are possible and they give different answers.

*Reading A — first match wins.* Evaluate in priority order; the first rule
whose condition is true supplies the decision and its reason. Later rules are still evaluated (to populate `matched_rules`) unless
a stop flag cuts it short.

*Reading B — last match wins, or a merge.* Every matching rule contributes
its reason code; the most severe decision wins.

Reading B has a problem: PS 8.3 says the reason codes come "From the
matched rules, **or one system code** from the pipeline" — the singular
"one system code" is only about the pipeline, so it does not settle the
plural case. But RL 1.7 says the outcome is "always said completely, once",
which argues that each rule carries exactly one outcome, and RL 1.1
describes the rule's `then` as *the* outcome of *that* rule.

**Night 0 does not settle it.** In Night 0, at seq 6, `R-ATO-02` (priority
10, stop true) does not match — `f.out_count_10m` is 0 and the amount is
15000, below 50000 — while `R-ATO-03` (priority 20, stop false) does
match. Only one rule matches, so the night cannot discriminate between the
readings. Note also that the priority order here puts the *stopping* rule
first: had `R-ATO-02` matched, it would have ended the evaluation and
`R-ATO-03` would never have run.

**Provisional reading: A (first match wins).** The first matching rule in
evaluation order supplies the decision and reason codes. `matched_rules` lists every rule that was evaluated and matched, in
evaluation order.

**Why:** it is the reading that makes `priority` and `stop` meaningful as
written — priority decides which rule is consulted first, and stop decides
whether the rest are consulted at all. It also matches the pipeline
language in PS 10.2 step 6, which speaks of "any matched DECLINE rule"
having a freeze, implying the decision itself comes from elsewhere.

**Still to decide:** whether `reason_codes` may ever contain more than one
code when several rules match. PS 8.3 says "Order matters", which suggests
a list can be long, but the pipeline always produces exactly one code.

---

## Q2. Does a matching rule with `stop: false` continue, or is the
decision settled anyway? — **OPEN**

**What the documents say.**

RL 1.2: `stop` — "If this rule **matches**, no later rule is evaluated. A
stop rule that does not match has no effect. Always said."

RL 1.7: `stop` true is said as "and don't check any further rules"; false
is "and keep checking the rest".

**Why it is ambiguous.**

"Keep checking the rest" means later rules *are* evaluated. But it does not
say whether the later rules can *change* the decision. Two sub-readings:

* The first matching rule settles the decision; later rules only add their
  ids to `matched_rules` and their reason codes to the list.
* Later rules can override — e.g. a later DECLINE overrides an earlier
  APPROVE.

**Provisional reading:** the first matching rule settles the decision;
later matches are recorded in `matched_rules`. Freeze eligibility follows
Problem Statement 10.2 step 6 (Q14).

**Still to decide:** whether a later matching rule's reason code joins the
list.

---

## Q3. Which rules appear in `matched_rules` when a stop flag fires? — **OPEN**

**What the documents say.**

PS 8.2: `matched_rules` is "Rule ids in evaluation order. [] if no rule
matched or rules were not evaluated."

RL 1.2: a stop rule that matches means "no later rule is evaluated".

**Why it is ambiguous.**

The two readings agree that the stopping rule is in the list and the
unevaluated rules are not. They differ on a rule that *would* have matched
had it been evaluated — it is not in the list under either reading, since
it was not evaluated.

Earlier non-stopping matches can come before a stopping match. The
unresolved choice of final decision in Q1 does not determine which rules
were evaluated.

**Provisional reading:** `matched_rules` contains exactly the rules that
were evaluated *and* matched, in evaluation order. A rule that was never
evaluated is not in it, whatever it would have matched.

---

## Q4. Does a `HOLD` rule's hold count against the analyst capacity? — **OPEN, but probably answered**

**What the documents say.**

PS 10.3: "The analysts take at most `hold_capacity_per_hour` holds in each
hour, by the Dhaka clock, in which the held events happened. **Only final
HOLDs use capacity**; a HOLD turned into an APPROVE at step 5 does not."

PS 10.2 step 5: when capacity is used up, the decision becomes APPROVE with
`HOLD_CAPACITY_EXCEEDED`, and `matched_rules` does not change.

**Reading.** This one is actually clear: a HOLD that survives step 5 is a
final HOLD and consumes capacity; a HOLD demoted to APPROVE at step 5 does
not consume capacity. It is recorded here because the phrase "Only final
HOLDs use capacity" is easy to misread as "only HOLDs that were never
demoted count", which is the same thing — but the ordering matters for the
implementation: check capacity **after** the rule engine, and only consume
capacity for the HOLD that survives.

**Open sub-question:** does the capacity check happen per event (so the
Nth hold in an hour is demoted) or is it "the hour's capacity is full" in
aggregate? PS 10.3 says "Capacity never comes back during that hour, not
even when an analyst resolves a hold", which implies a counter that only
goes up.

---

## Q5. Is `account.balance` read before or after the current event's effect? — **OPEN**

**What the documents say.**

RL 1.5: `account.balance` — "What the customer could still spend from
account_id just before this event. Money-out events only."

PS 10.2 step 3 compares "the available balance" with the amount, and step 7
applies the money effect afterwards.

**Reading.** "Just before this event" is explicit: `account.balance` is the
available balance **before** the current event's effect, and before the
step 3 funds check. That is the same value the funds check uses.

**Recorded because** it is the kind of thing that is easy to get wrong by
accident: the feature engine is given the pre-event session state, so the
value it reads is naturally the pre-event balance. The risk is in the
engine *also* passing a post-debit balance.

---

## Q6. Which events does `f.out_count_{N}m` count as "outgoing payments"? — **ANSWERED, recorded for safety**

**What the documents say.**

RL keyword table: `f.out_count_{N}m` — "Number of earlier transfers, MFS
cash-outs, card payments or bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN,
BILL_PAY) of the same account (account_id)".

RL 1.7 confirms it: "the number of outgoing payments (transfers, MFS
cash-outs, card payments or bill payments) from the same account the 10
minutes before this one" is `f.out_count_10m`.

**Reading.** The four money-out event types, keyed on `account_id`. Not
`LOGIN`, not `SALARY_CREDIT`.

---

## Q7. Do features keyed on `customer_id` use the event's customer or the account's customer? — **OPEN**

**What the documents say.**

RL keyword table: `f.failed_logins_{N}m` — "of the same customer
(customer_id)"; `f.dev_fail_30m` — "of the same device (device_id)"; and so
on. Each feature names its own key explicitly.

**Why it is ambiguous.**

The key is named, so the feature is not ambiguous in itself. The ambiguity
is in a corner case: a money event carries `customer.id`, but does it always
match the `customer_id` of the account it comes from? PS 7.5 says "Each
customer owns exactly one account", so they should always agree. But if an
event's `customer` block were ever inconsistent with `config.accounts`, the
two readings would differ.

**Provisional reading:** use the event's own field for the key — the
`customer.id` on a customer-keyed feature, the `account_id` on an
account-keyed feature. The specifications say "of the same customer
(customer_id)" and name the field, so the event's field is the key.

---

## Q8. `counterparty.first_seen_days` — counted from which midnight? — **OPEN**

**What the documents say.**

RL keyword table: `counterparty.first_seen_days` — "How many days ago,
counted on a calendar in Dhaka, the customer first paid this payee.
Missing if first_seen is null. Transfers only."

RL 1.5: "Full minutes that had passed..." (for the other counterparty
feature) — the days feature is not specified in minutes.

**Why it is ambiguous.**

"Counted on a calendar in Dhaka" — days are calendar days, so a
`first_seen` of yesterday is 1, not 0. But relative to *which* midnight,
and relative to *which* moment? The event's `ts`? The session's
`night_start`? Midnight at the start of the day containing `ts`?

The difference is one day at the boundary. If `first_seen` is
2026-12-09 and the event's `ts` is 2026-12-10T00:30, then:

* counting calendar days from `first_seen` to the day of `ts` gives **1**;
* counting whole 24-hour periods gives **1** too (24.5 hours);
* but at `ts` = 2026-12-10T00:10 the whole-period count is **1** while the
  calendar-day count is also **1**...

The genuine disagreement is at exactly midnight: at `ts` =
2026-12-10T00:00:00, is `first_seen` = 2026-12-09 one day ago or zero days
ago? The calendar-day reading says the date difference is 1; a
"midnight-to-midnight" reading that treats the current day as day 0 says 0.

**Provisional reading:** the difference in calendar dates, `date(ts) -
date(first_seen)`, in Dhaka time. So `first_seen` = 2026-12-09 and
`ts` = 2026-12-10T00:30 gives 1, and `ts` = 2026-12-10T00:00 also gives 1.

**Still to decide:** whether the day of the event counts as day 0 or day 1.
The reading above says the day of the event is day 0, i.e. a payee first
seen *today* is 0 days ago.

---

## Q9. `f.mins_since_*` — from the event's `ts` or from `received_at`? — **ANSWERED**

**What the documents say.**

PS 7.2: `ts` is "When the event happened. Strictly increasing with seq";
`received_at` is "When the bank server received it. Never earlier than ts,
but delayed by the network by different amounts, so it has no order. No rule
and no pipeline step uses it."

RL 1.6 item 4: "the event's ts. Minutes 'since' are whole minutes, rounded
down."

**Reading.** All time windows and all "minutes since" use `ts`.
`received_at` is never used in a decision. This is explicit and settles it.

---

## Q10. Does the `facts` response include facts of rules that did not match? — **ANSWERED**

**What the documents say.**

PS 8.2: "Every response that reached the rule engine carries the value of
every feature and every built-in fact that **an enabled rule of the live
ruleset reads**, computed for this event, with null for a missing value. Do
not echo `event.*` fields, disabled rules' facts, or features no rule reads."

**Reading.** The set is the union over the *enabled* rules of the live
ruleset, whether or not the rule matched. This is exactly
`CompiledRuleset.required_facts` minus the `event.*` paths.

Note that this makes the response's `facts` depend on the ruleset in force,
so a `RULES_UPDATE` changes the fact set of later events.

---

## Q11. What is the `explanation` for a non-money event? — **ANSWERED**

**What the documents say.**

PS 8.2: "`explanation` (string, required on every money event)". And: "For
every non-money event, the correct response is: {"decision": "ACK",
"reason_codes": ["NONE"], "matched_rules": [], "actions": []}".

**Reading.** The explanation is required on money events and is omitted on
non-money events, whose response is exactly the four-field ACK.

---

## Q12. Does a `RULES_UPDATE` affect the ruleset for events already pending? — **OPEN**

**What the documents say.**

PS 6: "The ruleset in force for an event is the one from SESSION_START or
from the latest RULES_UPDATE before it." RL 1.7: "A feature sees everything
that already happened tonight, including events from before the RULES_UPDATE
whose ruleset was live when they arrived."

**Why it is ambiguous.**

"Before it" means before the event in **seq order**, or before the event in
**arrival order**? These differ when a `RULES_UPDATE` arrives out of order.

The gap timeout makes this reachable: a `RULES_UPDATE` with `seq = 5` can
arrive after a `TRANSFER` with `seq = 6`. If the ruleset is chosen by
arrival order, the transfer is judged by the old ruleset; if by seq order,
the transfer waits for seq 5 and is judged by the new ruleset.

**Provisional reading:** **seq order**. The gateway processes events in
`seq` order — that is the whole point of the sequencing machinery — so the
ruleset in force for an event is determined by the rulesets installed by
earlier `seq` numbers. This also matches "a feature sees everything that
already happened tonight", which is a statement about the seq-ordered
history.

**Still to decide:** whether a `RULES_UPDATE` that arrives early (as a
pending event) takes effect at its own `seq` position or immediately on
arrival. Seq order says the former, and that is what the provisional
reading assumes.

---

## Q13. `HOLD_CAPACITY_EXCEEDED` — does `matched_rules` keep the HOLD rule? — **ANSWERED**

**What the documents say.**

PS 10.2 step 5: "The decision becomes APPROVE and reason_codes becomes
["HOLD_CAPACITY_EXCEEDED"]. **matched_rules does not change.**"

**Reading.** The rule that asked for the HOLD stays in `matched_rules`. The
response says a rule matched, but the pipeline overrode the decision. This
is also what makes the "keep checking the rest" case visible: the ids
still say which rule wanted to hold.

---

## Q14. Which matches can trigger a freeze? — **ANSWERED**

**What the documents say.**

PS 10.2 step 6: "The final decision is DECLINE and any matched DECLINE rule
has `freeze: true`: actions = [{"type": "FREEZE", "account_id":
"<account_id>"}] and the account is frozen."

**Reading.** When the final decision is DECLINE, any evaluated and matched
DECLINE rule requesting a freeze is sufficient. The evaluator and banking
engine already share `rule_results` and `matched_rules` for this check.
Q1 and Q2 still govern the separate choice of decision and reasons.

---

## Q15. Does an `ANALYST_VERDICT` for an unknown `ref_seq` error out? — **OPEN**

**What the documents say.**

PS 10.4: "An ANALYST_VERDICT names an earlier event by ref_seq. If your
stored decision for that event was HOLD and the hold is still open ... In
every other case the verdict has no money effect: the event was not a HOLD,
was already resolved, was never processed, was given up, or is still in the
future, or it is not a money event."

PS 8.4's error list has no code for a bad `ref_seq`.

**Reading.** The sentence explicitly lists "was never processed" and "is
still in the future" as cases with **no money effect**. So an unknown or
not-yet-processed `ref_seq` is not an error: the verdict is accepted and has
no effect. It is still a valid event that takes its `seq` turn and is
committed to history.

**Recorded because** the natural instinct is to reject a dangling
`ref_seq`, and the error list has no code for it.

---

## Q16. Which events are "money events" for the `balance_after` and `facts` fields? — **ANSWERED**

**What the documents say.**

PS 8.2: "`balance_after`: integer — Available balance of account_id after
this event. **Money events only**; omit it to send null otherwise."

PS 8.2 also: "`facts`: object — The facts the live rules read" and "Every
response that reached the rule engine carries ..."

**Reading.** "Money events" means SALARY_CREDIT, REMITTANCE_IN, TRANSFER,
MFS_CASHOUT, CARD_TXN and BILL_PAY. These are the events that carry an
`amount` and move money. `ANALYST_VERDICT` moves money indirectly (a
release or a capture), but it is not a money event in the sense of the
response schema — PS 10.4 describes it as resolving an earlier event, and
PS 8.2 says "For every non-money event, the correct response is: {ACK...}".

**Recorded because** an `ANALYST_VERDICT` that releases money changes the
balance, and it is tempting to include `balance_after` on it. The reading is
that the response stays the plain ACK.

---

## Q17. Does a `SESSION_START` for an unknown session create the session, or is it an error? — **ANSWERED**

**What the documents say.**

PS 8.4: `UNKNOWN_SESSION` (400) — "The session_id has had no SESSION_START."

**Reading.** `SESSION_START` is what *creates* the session. The error is for
any other event type arriving before the `SESSION_START` has been accepted.
A `SESSION_START` for a session that already exists is a duplicate of
`seq = 1` and is handled by the idempotency path.

---

## Q18. Can a `SESSION_START` arrive after other events of the same night? — **OPEN, probably not**

**What the documents say.**

PS 6: "Within a night, events are numbered seq = 1..N. seq = 1 is always
SESSION_START ... The grader sends SESSION_START alone and waits for your
ACK before sending anything else in that night."

**Reading.** The grader never sends events before the `SESSION_START` ACK.
The implementation should still handle the case defensively — the natural
behaviour is to reject those events with `UNKNOWN_SESSION` (400) and let
the `SESSION_START` arrive later, since an invalid event "changes no state,
is not stored, and does not take its seq turn".

**Recorded because** the gateway has to decide whether to create the
session table entry before or after validating the `SESSION_START`.

---

## Summary

| # | Question                                              | Status       |
| - | ----------------------------------------------------- | ------------ |
| 1 | Which decision wins when several rules match?         | **OPEN** — provisional: first match wins |
| 2 | Can a later matching rule change the decision?        | **OPEN** — provisional: no |
| 3 | Which rules appear in `matched_rules` after a stop?   | **OPEN** — provisional: evaluated and matched only |
| 4 | Which HOLDs consume analyst capacity?                 | answered     |
| 5 | Is `account.balance` pre- or post-event?              | answered     |
| 6 | Which events count as outgoing payments?              | answered     |
| 7 | Customer key: event's customer or the account's?      | **OPEN** — provisional: the event's field |
| 8 | `counterparty.first_seen_days` day counting           | **OPEN** — provisional: calendar date difference |
| 9 | `ts` or `received_at` for time windows?               | answered     |
| 10 | Which facts appear in the response?                   | answered     |
| 11 | Explanation on non-money events?                      | answered     |
| 12 | Ruleset selection: seq order or arrival order?        | **OPEN** — provisional: seq order |
| 13 | `matched_rules` after a capacity override?            | answered     |
| 14 | Which matches can trigger a freeze?                   | answered     |
| 15 | Verdict with an unknown `ref_seq`?                    | answered     |
| 16 | Which events are "money events"?                      | answered     |
| 17 | Does `SESSION_START` create the session?              | answered     |
| 18 | Events before `SESSION_START`?                        | **OPEN** — provisional: 400 |

**Q1, Q2 and Q3 are the ones that matter most.** They are the "multiple
matching rule aggregation" the task brief calls out, and they affect every
night on which two rules match the same event. If the hidden nights score
badly on `matched_rules` or on the decision, revisit these three first.

## Phase 1 gateway contract corrections

**Contract problem: missing historical fields**

**Where:** app/core/contracts.py :: compute_feature and compute_builtin_fact

**The case:** Password reset method, new device ID and beneficiary account
ID were unavailable in committed history.

**What I did:** Added optional `HistoryEntry.method`,
`HistoryEntry.new_device_id` and `HistoryEntry.beneficiary_account_id`.
The gateway populates them on commit.

**What I think should change:** Member 3 should read these fields for
`f.last_reset_method`, `f.new_device` and
`counterparty.mins_since_beneficiary_add`. Existing constructors remain valid.

**Contract problem: pending delivery and synchronous compilation**

**Where:** app/core/contracts.py :: handle_event and compile_ruleset,
and the gateway lifecycle signatures in CONTRACTS.md

**The case:** The architecture suggested an immediate ACK for an early event.
Awaiting a sequence gap or calling a synchronous compiler inline would
prevent timely processing of other requests.

**What I did:** The gateway gives each accepted event one response future.
Identical in-flight deliveries share it. It waits for gaps outside the
session lock and runs the synchronous compiler in a worker thread. Gateway
helpers `start_session` and `update_rules` are now async.

**What I think should change:** Keep the compiler synchronous and pure. The
HTTP contract and the callable compiler interface are unchanged. Await the
gateway lifecycle helpers in any direct gateway callers.

**Contract problem: fallback default and freeze eligibility**

**Where:** app/core/contracts.py :: compile_ruleset, evaluate_ruleset and decide

**The case:** Failed initial compilation still needs the supplied default
decision and reason. A freeze can come from a later evaluated DECLINE
match when the final decision is DECLINE.

**What I did:** The gateway installs a default-only ruleset after an initial
failure and preserves the previous ruleset after a failed update. The
contract now states how to use the existing per-rule results or matched
IDs for eligibility.

**What I think should change:** Member 4 should apply Q14 and support a
compiled ruleset with zero rules. The provisional and unresolved decision
and reason aggregation in Q1–Q3 needs team review.

**Contract problem: internal rule facts and the missing-value negation**

**Where:** app/core/contracts.py :: required_facts and evaluate_condition

**The case:** The compiler stub includes event paths in required facts,
but the executable contract excluded them. AGENTS.md also contradicted
Rule Language 1.4 about negating a false leaf on a missing fact.

**What I did:** Aligned both descriptions with evaluation requirements.
The gateway strips `event.*` paths from response facts.

**What I think should change:** Members 2–4 should keep event paths, compute
them internally, and apply normal boolean negation after a leaf is evaluated.

## Delivery details outside the graded protocol

The grader uses identical payloads for duplicates and treats SESSION_END
as the final event. The gateway compares the recognized wire fields,
including `received_at`, after normalization. Missing and null optional
`memo` are equivalent. An unseen delivery after SESSION_END returns
`STALE_SEQ`; accepted deliveries still replay. For a buffered event whose
timestamp conflicts with a newly committed predecessor, validation is
rechecked before dispatch. The rejected event leaves its sequence available
for a corrected delivery.
