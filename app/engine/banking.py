"""Banking mechanics: the decision pipeline, ledger, holds and freezes.
**Owner: Member 4.**

This module owns every mutation of banking state: balances, holds, freezes
and confirmed fraud counterparties.

Responsibilities
----------------
* The banking decision pipeline (Problem Statement 10.2).
* The ledger.
* Account freezes.
* Holds and analyst capacity.
* Analyst verdicts.
* Internal transfers.
* Response generation.

Contract
--------
* **Owns all banking state mutations.** The gateway, the compiler and the
  feature engine never mutate balances, holds, freezes or confirmed fraud
  counterparties.
* The gateway is the sole owner of event sequencing, response caching and
  committing events to history.
* Must not import ``app.gateway``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.constants import (
    ACTION_TYPE_FREEZE,
    DEFAULT_HOLD_CAPACITY_PER_HOUR,
    Decision,
    EventType,
    MONEY_IN_EVENT_TYPES,
    Rail,
    ReasonCode,
    Verdict,
)
from app.core.exceptions import UnknownAccountError
from app.core.models import (
    AccountState,
    Event,
    HTTPResult,
    HoldRecord,
    RuleEvaluationResult,
    SessionState,
)
from app.engine.evaluator import evaluate_ruleset
from app.features.features import compute_facts

_DHAKA_TZ = timezone(timedelta(hours=6))


def _dhaka_hour(ts: datetime) -> int:
    """Return the Dhaka clock hour (0-23) for an event timestamp."""
    if ts.tzinfo is not None:
        return ts.astimezone(_DHAKA_TZ).hour
    return ts.hour


def _require_account(state: SessionState, account_id: str | None) -> AccountState:
    """Look up an account in session state or raise UnknownAccountError."""
    if account_id is None:
        raise UnknownAccountError("Missing account_id", account_id="")
    account = state.account(account_id)
    if account is None:
        raise UnknownAccountError(
            f"Unknown account: {account_id}",
            account_id=account_id,
        )
    return account


def _evaluate_rules_for_event(
    event: Event,
    state: SessionState,
) -> RuleEvaluationResult:
    """Compute required facts and evaluate the live ruleset for an event."""
    if state.ruleset is None:
        return RuleEvaluationResult(
            matched_rules=[],
            decision=Decision.APPROVE,
            reason_codes=[ReasonCode.NONE],
            actions=[],
            facts={},
            explanation="APPROVE by default (NONE).",
            rule_results=[],
        )

    facts = compute_facts(event, state, state.ruleset.required_facts)
    result = evaluate_ruleset(state.ruleset, facts)

    if result.decision == Decision.DECLINE and event.account_id is not None:
        should_freeze = any(
            rr.matched
            and rr.outcome is not None
            and rr.outcome.decision == Decision.DECLINE
            and rr.outcome.freeze
            for rr in result.rule_results
        )
        if should_freeze:
            result.actions = [
                {"type": ACTION_TYPE_FREEZE, "account_id": event.account_id}
            ]
    return result


def decide(event: Event, state: SessionState) -> HTTPResult:
    """Run the decision pipeline for a money event and apply it.

    Parameters
    ----------
    event:
        The money event being processed.
    state:
        The live session state. **This call may mutate it**: it is the only
        place where balances, holds, freezes and confirmed fraud
        counterparties change.

    Returns
    -------
    HTTPResult
        The response body, with the decision, reason codes, matched rules,
        actions, ``balance_after``, the facts and the explanation.

    Raises
    ------
    UnknownAccountError
        When the event's account (or ``INTERNAL`` transfer counterparty) is
        not in the session's accounts.

    Notes
    -----
    The gateway stores the returned response under its ``seq``.
    """
    _require_account(state, event.account_id)
    if (
        event.type == EventType.TRANSFER
        and event.rail == Rail.INTERNAL
        and event.counterparty is not None
    ):
        _require_account(state, event.counterparty.account_id)

    # Step 1: Money coming in.
    money_in_result = step_money_in(event, state)
    if money_in_result is not None:
        return money_in_result

    # Step 2: Frozen account.
    frozen_result = step_frozen_account(event, state)
    if frozen_result is not None:
        return frozen_result

    # Step 3: Insufficient funds.
    funds_result = step_insufficient_funds(event, state)
    if funds_result is not None:
        return funds_result

    # Step 4: Rule engine.
    eval_result = _evaluate_rules_for_event(event, state)
    decision_str = eval_result.decision.value
    reason_strs = [code.value for code in eval_result.reason_codes]
    actions = list(eval_result.actions)
    facts = dict(eval_result.facts)

    # Step 5: Hold capacity.
    decision_str, reason_strs = step_hold_capacity(
        event,
        state,
        decision_str,
        reason_strs,
    )

    # Step 6: Freeze.
    actions = step_freeze(event, state, decision_str, actions)

    # Step 7: Apply and store.
    balance_after = step_apply_and_store(event, state, decision_str)

    explanation = eval_result.explanation
    if reason_strs == [ReasonCode.HOLD_CAPACITY_EXCEEDED.value]:
        explanation = (
            f"APPROVE by hold capacity override ({ReasonCode.HOLD_CAPACITY_EXCEEDED.value})."
        )

    return HTTPResult.ok(
        {
            "decision": decision_str,
            "reason_codes": reason_strs,
            "matched_rules": list(eval_result.matched_rules),
            "actions": actions,
            "balance_after": balance_after,
            "facts": facts,
            "explanation": explanation,
        }
    )


def apply_verdict(event: Event, state: SessionState) -> HTTPResult:
    """Apply an ``ANALYST_VERDICT`` event.

    Parameters
    ----------
    event:
        The verdict event, naming an earlier event by ``ref_seq``.
    state:
        The live session state. May be mutated.

    Returns
    -------
    HTTPResult
        The plain ``ACK`` response. A verdict is not a money event, so it
        carries no balance, no facts and no explanation.

    Raises
    ------
    Nothing.

    Notes
    -----
    A ``FRAUD`` verdict on a ``TRANSFER`` also marks the payee as a
    confirmed fraudster for the rest of the night.
    """
    ref_seq = event.ref_seq
    verdict = event.verdict

    if ref_seq is not None and verdict is not None:
        hold = state.holds.get(ref_seq)
        if hold is not None and hold.open:
            if verdict == Verdict.FRAUD:
                release_hold(state, ref_seq)
            elif verdict == Verdict.LEGIT:
                capture_hold(state, ref_seq)

        if verdict == Verdict.FRAUD:
            for entry in state.history:
                if entry.seq == ref_seq:
                    if (
                        entry.type == EventType.TRANSFER
                        and entry.counterparty_account_id is not None
                    ):
                        confirm_fraud_counterparty(
                            state,
                            entry.counterparty_account_id,
                        )
                    break

    return HTTPResult.ok(
        {
            "decision": Decision.ACK.value,
            "reason_codes": [ReasonCode.NONE.value],
            "matched_rules": [],
            "actions": [],
        }
    )


# ---------------------------------------------------------------------------
# Pipeline steps
# ---------------------------------------------------------------------------

def step_money_in(event: Event, state: SessionState) -> HTTPResult | None:
    """Step 1: credit the amount of a money-in event.

    Parameters
    ----------
    event:
        The event.
    state:
        The live session state. May be mutated.

    Returns
    -------
    HTTPResult | None
        The ``APPROVE`` response for a money-in event, or ``None`` when the
        event is not a money-in event and the pipeline must continue.

    Raises
    ------
    UnknownAccountError
        When the event's account is not in the session's accounts.

    Notes
    -----
    Money is always credited, even into a frozen account.
    """
    if event.type not in MONEY_IN_EVENT_TYPES:
        return None
    amount = event.amount or 0
    balance_after = credit_account(state, event.account_id or "", amount)
    return HTTPResult.ok(
        {
            "decision": Decision.APPROVE.value,
            "reason_codes": [ReasonCode.NONE.value],
            "matched_rules": [],
            "actions": [],
            "balance_after": balance_after,
            "facts": {},
            "explanation": f"APPROVE money-in {event.type.value} ({ReasonCode.NONE.value}).",
        }
    )


def step_frozen_account(event: Event, state: SessionState) -> HTTPResult | None:
    """Step 2: decline a money-out event from a frozen account.

    Parameters
    ----------
    event:
        The event.
    state:
        The live session state.

    Returns
    -------
    HTTPResult | None
        The ``DECLINE`` response with ``["ACCOUNT_FROZEN"]``, or ``None``
        when the account is not frozen.

    Raises
    ------
    UnknownAccountError
        When the event's account is not in the session's accounts.

    Notes
    -----
    The response has ``matched_rules: []`` and ``actions: []``.
    """
    account = _require_account(state, event.account_id)
    if not (account.frozen or state.is_frozen(account.account_id)):
        return None
    return HTTPResult.ok(
        {
            "decision": Decision.DECLINE.value,
            "reason_codes": [ReasonCode.ACCOUNT_FROZEN.value],
            "matched_rules": [],
            "actions": [],
            "balance_after": account.balance,
            "facts": {},
            "explanation": f"DECLINE ({ReasonCode.ACCOUNT_FROZEN.value}).",
        }
    )


def step_insufficient_funds(event: Event, state: SessionState) -> HTTPResult | None:
    """Step 3: decline a money-out event the account cannot afford.

    Parameters
    ----------
    event:
        The event.
    state:
        The live session state.

    Returns
    -------
    HTTPResult | None
        The ``DECLINE`` response with ``["INSUFFICIENT_FUNDS"]``, or ``None``
        when there are enough funds.

    Raises
    ------
    UnknownAccountError
        When the event's account is not in the session's accounts.

    Notes
    -----
    The available balance is what is left after every approved debit, every
    reserved hold and every credit so far.
    """
    account = _require_account(state, event.account_id)
    amount = event.amount or 0
    if account.balance >= amount:
        return None
    return HTTPResult.ok(
        {
            "decision": Decision.DECLINE.value,
            "reason_codes": [ReasonCode.INSUFFICIENT_FUNDS.value],
            "matched_rules": [],
            "actions": [],
            "balance_after": account.balance,
            "facts": {},
            "explanation": f"DECLINE ({ReasonCode.INSUFFICIENT_FUNDS.value}).",
        }
    )


def step_rule_engine(
    event: Event,
    state: SessionState,
) -> tuple[str, list[str], list[dict], dict]:
    """Step 4: evaluate the live ruleset against the event.

    Parameters
    ----------
    event:
        The event.
    state:
        The live session state.

    Returns
    -------
    tuple
        ``(decision, reason_codes, actions, facts)`` -- the decision, the
        reason codes, the actions and the facts map for the response.

    Raises
    ------
    Nothing.

    Notes
    -----
    Calls ``compute_facts`` for the facts the enabled rules read, then
    ``evaluate_ruleset``. ``event.*`` fields are excluded from ``facts``.
    """
    result = _evaluate_rules_for_event(event, state)
    return (
        result.decision.value,
        [code.value for code in result.reason_codes],
        list(result.actions),
        dict(result.facts),
    )


def step_hold_capacity(
    event: Event,
    state: SessionState,
    decision: str,
    reason_codes: list[str],
) -> tuple[str, list[str]]:
    """Step 5: turn a HOLD into an APPROVE when the hour's capacity is used up.

    Parameters
    ----------
    event:
        The event.
    state:
        The live session state.
    decision:
        The decision the rule engine produced.
    reason_codes:
        The reason codes the rule engine produced.

    Returns
    -------
    tuple
        The decision and the reason codes, possibly changed. ``matched_rules``
        does not change.

    Raises
    ------
    Nothing.

    Notes
    -----
    The hour is the Dhaka clock hour in which the held event happened. Only
    final HOLDs use capacity; a HOLD turned into an APPROVE here does not.
    """
    if decision != Decision.HOLD.value:
        return decision, reason_codes

    hour = _dhaka_hour(event.ts)
    used = state.hold_capacity_used.get(hour, 0)
    capacity = (
        state.config.hold_capacity_per_hour
        if state.config is not None
        else DEFAULT_HOLD_CAPACITY_PER_HOUR
    )
    if used >= capacity:
        return Decision.APPROVE.value, [ReasonCode.HOLD_CAPACITY_EXCEEDED.value]
    return decision, reason_codes


def step_freeze(
    event: Event,
    state: SessionState,
    decision: str,
    actions: list[dict],
) -> list[dict]:
    """Step 6: freeze the account when a matching DECLINE rule says so.

    Parameters
    ----------
    event:
        The event.
    state:
        The live session state. May be mutated.
    decision:
        The final decision.
    actions:
        The actions so far.

    Returns
    -------
    list[dict]
        The actions, with the ``FREEZE`` action preserved when it applies,
        or empty if the final decision is not ``DECLINE``.

    Raises
    ------
    UnknownAccountError
        When freezing an unknown account.

    Notes
    -----
    The action is ``{"type": "FREEZE", "account_id": "<account_id>"}``. A
    freeze lasts for the rest of the night and cannot be undone.
    """
    if decision != Decision.DECLINE.value:
        return []

    has_freeze = any(action.get("type") == ACTION_TYPE_FREEZE for action in actions)
    if not has_freeze or event.account_id is None:
        return list(actions)

    freeze_account(state, event.account_id)
    return [{"type": ACTION_TYPE_FREEZE, "account_id": event.account_id}]


def step_apply_and_store(
    event: Event,
    state: SessionState,
    decision: str,
) -> int:
    """Step 7: apply the money effect and report the balance afterwards.

    Parameters
    ----------
    event:
        The event.
    state:
        The live session state. May be mutated.
    decision:
        The final decision.

    Returns
    -------
    int
        The account's ``balance_after``.

    Raises
    ------
    UnknownAccountError
        When the event's account is unknown.

    Notes
    -----
    ``APPROVE`` debits the amount (and credits receiver on ``INTERNAL``),
    ``HOLD`` consumes capacity and reserves the amount, ``DECLINE``
    changes nothing.
    """
    account = _require_account(state, event.account_id)
    amount = event.amount or 0

    if decision == Decision.APPROVE.value:
        balance_after = debit_account(state, account.account_id, amount)
        if (
            event.type == EventType.TRANSFER
            and event.rail == Rail.INTERNAL
            and event.counterparty is not None
        ):
            credit_account(state, event.counterparty.account_id, amount)
        return balance_after

    if decision == Decision.HOLD.value:
        use_hold_capacity(state, event)
        return reserve_hold(state, event, amount)

    return account.balance


# ---------------------------------------------------------------------------
# Ledger, holds and freezes
# ---------------------------------------------------------------------------

def credit_account(state: SessionState, account_id: str, amount: int) -> int:
    """Credit an account and return its new available balance.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    account_id:
        The account to credit.
    amount:
        The positive amount to add.

    Returns
    -------
    int
        The new available balance.

    Raises
    ------
    UnknownAccountError
        When the account is unknown.

    Notes
    -----
    Money always comes in, even into a frozen account.
    """
    account = _require_account(state, account_id)
    account.balance += amount
    return account.balance


def debit_account(state: SessionState, account_id: str, amount: int) -> int:
    """Debit an account and return its new available balance.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    account_id:
        The account to debit.
    amount:
        The positive amount to subtract.

    Returns
    -------
    int
        The new available balance.

    Raises
    ------
    UnknownAccountError
        When the account is unknown.

    Notes
    -----
    Only called for an approved money-out event, after the funds check.
    """
    account = _require_account(state, account_id)
    account.balance -= amount
    return account.balance


def reserve_hold(
    state: SessionState,
    event: Event,
    amount: int,
) -> int:
    """Reserve an amount for a HOLD and return the new available balance.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    event:
        The event that is being held.
    amount:
        The amount to reserve.

    Returns
    -------
    int
        The new available balance.

    Raises
    ------
    UnknownAccountError
        When the account is unknown.

    Notes
    -----
    A hold reserves the amount: the available balance drops immediately and
    stays dropped until an analyst decides.
    """
    account = _require_account(state, event.account_id)
    account.balance -= amount

    receiver_id: str | None = None
    if (
        event.type == EventType.TRANSFER
        and event.rail == Rail.INTERNAL
        and event.counterparty is not None
    ):
        receiver_id = event.counterparty.account_id

    state.holds[event.seq] = HoldRecord(
        seq=event.seq,
        account_id=account.account_id,
        amount=amount,
        verdict=None,
        open=True,
        created_ts=event.ts,
        hour=_dhaka_hour(event.ts),
        counterparty_account_id=receiver_id,
    )
    return account.balance


def release_hold(state: SessionState, hold_seq: int) -> int:
    """Release a reserved hold, returning the amount to the sender.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    hold_seq:
        The ``seq`` of the event that created the hold.

    Returns
    -------
    int
        The new available balance of the sender.

    Raises
    ------
    Nothing.

    Notes
    -----
    This is what a ``FRAUD`` verdict does. On an INTERNAL transfer nothing
    is credited to the receiver.
    """
    hold = state.holds.get(hold_seq)
    if hold is None or not hold.open:
        if hold is not None:
            account = state.account(hold.account_id)
            return account.balance if account is not None else 0
        return 0

    hold.open = False
    hold.verdict = Verdict.FRAUD
    return credit_account(state, hold.account_id, hold.amount)


def capture_hold(state: SessionState, hold_seq: int) -> int:
    """Capture a reserved hold, turning it into a final debit.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    hold_seq:
        The ``seq`` of the event that created the hold.

    Returns
    -------
    int
        The new available balance of the sender.

    Raises
    ------
    Nothing.

    Notes
    -----
    This is what a ``LEGIT`` verdict does. The amount stays spent. On an
    INTERNAL transfer the receiving account is credited immediately.
    """
    hold = state.holds.get(hold_seq)
    if hold is None:
        return 0
    account = state.account(hold.account_id)
    if not hold.open:
        return account.balance if account is not None else 0

    hold.open = False
    hold.verdict = Verdict.LEGIT
    if hold.counterparty_account_id is not None:
        credit_account(state, hold.counterparty_account_id, hold.amount)
    return account.balance if account is not None else 0


def freeze_account(state: SessionState, account_id: str) -> None:
    """Freeze an account for the rest of the night.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    account_id:
        The account to freeze.

    Returns
    -------
    None

    Raises
    ------
    UnknownAccountError
        When the account is unknown.

    Notes
    -----
    A freeze cannot be undone. Money coming in is not affected.
    """
    account = _require_account(state, account_id)
    account.frozen = True
    state.frozen_accounts.add(account_id)


def use_hold_capacity(state: SessionState, event: Event) -> int:
    """Consume one unit of this hour's analyst hold capacity.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    event:
        The held event.

    Returns
    -------
    int
        The capacity used in this hour after the call.

    Raises
    ------
    Nothing.

    Notes
    -----
    The hour is the Dhaka clock hour of the held event. Capacity never comes
    back during that hour.
    """
    hour = _dhaka_hour(event.ts)
    used = state.hold_capacity_used.get(hour, 0) + 1
    state.hold_capacity_used[hour] = used
    return used


def confirm_fraud_counterparty(state: SessionState, account_id: str) -> None:
    """Mark a payee account as a confirmed fraudster.

    Parameters
    ----------
    state:
        The live session state. May be mutated.
    account_id:
        The payee's account id.

    Returns
    -------
    None

    Raises
    ------
    Nothing.

    Notes
    -----
    Set by a ``FRAUD`` verdict on a transfer. From then on
    ``counterparty.confirmed_fraud`` is true for every transfer to that
    payee.
    """
    state.confirmed_fraud_counterparties.add(account_id)


__all__ = [
    "apply_verdict",
    "capture_hold",
    "confirm_fraud_counterparty",
    "credit_account",
    "debit_account",
    "decide",
    "freeze_account",
    "release_hold",
    "reserve_hold",
    "step_apply_and_store",
    "step_freeze",
    "step_frozen_account",
    "step_hold_capacity",
    "step_insufficient_funds",
    "step_money_in",
    "step_rule_engine",
    "use_hold_capacity",
]
