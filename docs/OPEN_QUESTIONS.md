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

## Q1. Which decision and reasons win when several rules match? — **PROVISIONALLY RESOLVED**

The team leader adopted severity order `DECLINE > HOLD > APPROVE`.
Use the highest severity among the evaluated matches. Collect each reason
code once, in the order of its first matching rule. Use the ruleset's
default decision and reason when no rule matches.

Decision severity and reason deduplication are team assumptions. PS 8.2
specifies that reasons come from matched rules and that their order
matters. The official documents leave the aggregation policy unspecified,
and Night 0 has only one matching rule on its evaluated transaction.

---

## Q2. Can later matching rules change the decision? — **PROVISIONALLY RESOLVED**

The team leader confirmed that a later match can raise the decision
severity and contribute a reason under Q1. Evaluate enabled rules by
ascending priority and then ascending rule ID, as specified in RL 1.2.
Continue until a rule both matches and has `stop=true`. The official HOLD
capacity override and freeze eligibility still apply after evaluation
(PS 10.2, Q13–Q14).

---

## Q3. Which rules appear in matched_rules when a stop flag fires? — **PROVISIONALLY RESOLVED**

The team leader confirmed that `matched_rules` contains every evaluated
match in evaluation order, including the match that stops evaluation.
An unmatched rule with `stop=true` leaves evaluation running. This follows
PS 8.2 and RL 1.2.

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
| 1 | Which decision wins when several rules match?         | provisional — highest severity, unique reasons in order |
| 2 | Can a later matching rule change the decision?        | provisional — a later match can raise severity |
| 3 | Which rules appear in `matched_rules` after a stop?   | provisional — all evaluated matches, including the stop match |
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
compiled ruleset with zero rules. The team leader's provisional
aggregation policy is recorded in Q1–Q3.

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
