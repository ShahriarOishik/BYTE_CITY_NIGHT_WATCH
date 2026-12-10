"""Banking mechanics: the decision pipeline, ledger, holds and freezes.
**Owner: Member 4.**

This module owns every mutation of banking state: balances, holds, freezes
and confirmed fraud counterparties.

This file is Phase 0's skeleton. The signatures and contracts are fixed; the
mechanics are Member 4's job. Every unimplemented entry point raises
``NotImplementedError``.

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

Money in, money out
-------------------
Only ``SALARY_CREDIT`` and ``REMITTANCE_IN`` bring money into an account.
Every other event type that carries an amount takes money out; those are the
money-out events. Money events are both kinds together.

The **available balance** is what is left after every approved debit, every
reserved hold and every credit so far.

* ``APPROVE`` on a money-out event debits the amount.
* ``HOLD`` **reserves** the amount, which lowers the available balance until
  an analyst decides.
* ``DECLINE`` changes nothing.
* Money coming in is always credited, even into a frozen account.
* An approved ``INTERNAL`` transfer credits the receiving ``A-`` account
  immediately. A held one credits it only if an analyst later says LEGIT.

The decision pipeline
---------------------
Every valid, new money event goes through these steps in this order. The
first step that produces a response ends the pipeline, except that steps 5-7
always follow step 4.

1. **Money coming in.** Credit the amount; answer ``APPROVE`` with
   ``["NONE"]``. No rules.
2. **Frozen account.** ``account_id`` is frozen: answer ``DECLINE`` with
   ``["ACCOUNT_FROZEN"]``.
3. **Funds.** The available balance is lower than the amount: answer
   ``DECLINE`` with ``["INSUFFICIENT_FUNDS"]``.
4. **Rule engine.** Evaluate the live ruleset.
5. **Hold capacity.** The decision is HOLD but this hour's capacity is used
   up: the decision becomes ``APPROVE`` and the reason codes become
   ``["HOLD_CAPACITY_EXCEEDED"]``. ``matched_rules`` does not change.
6. **Freeze.** The final decision is DECLINE and a matching DECLINE rule has
   ``freeze: true``: the account is frozen and the response carries
   ``[{"type": "FREEZE", "account_id": "<account_id>"}]``.
7. **Apply and store.** Apply the money effect, set ``balance_after`` and
   store the response under its ``seq``.

Responses from steps 2 and 3 have ``matched_rules: []`` and ``actions: []``
and are stored like any other response. Non-money events skip all of these
steps.

Hold capacity
-------------
The analysts take at most ``hold_capacity_per_hour`` holds in each hour, by
the Dhaka clock, in which the held events happened. Only **final** HOLDs use
capacity; a HOLD turned into an APPROVE at step 5 does not. Capacity never
comes back during that hour, not even when an analyst resolves a hold.

Analyst verdicts
----------------
An ``ANALYST_VERDICT`` names an earlier event by ``ref_seq``.

* If the stored decision for that event was ``HOLD`` and the hold is still
  open: ``FRAUD`` returns the reserved amount to the sender (released);
  ``LEGIT`` turns the reservation into a final debit (captured), and on an
  INTERNAL transfer credits the receiving account.
* In every other case the verdict has **no money effect**.
* A ``FRAUD`` verdict on a ``TRANSFER`` also tells the bank that its payee
  is a fraudster, whatever the decision on that transfer was. From then on
  ``counterparty.confirmed_fraud`` is true for every transfer to that payee.
  A repeated verdict changes nothing more.

Freeze
------
Every later money-out event from a frozen account is declined at step 2.
Money coming in is not affected. A freeze lasts for the rest of the night
and cannot be undone.
"""

from __future__ import annotations

from app.core.models import Event, HTTPResult, SessionState


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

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
        When the event's account is not in the session's accounts.

    Notes
    -----
    The gateway stores the returned response under its ``seq``.
    """
    raise NotImplementedError(
        "decide is not implemented yet (Member 4 / Phase 1). "
        "See docs/CONTRACTS.md#engine for the contract."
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
    raise NotImplementedError(
        "apply_verdict is not implemented yet (Member 4 / Phase 1). "
        "See docs/CONTRACTS.md#engine for the contract."
    )


# ---------------------------------------------------------------------------
# Pipeline steps (skeletons -- Member 4 owns the implementation)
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
    raise NotImplementedError(
        "step_money_in is not implemented yet (Member 4 / Phase 1)."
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
    Nothing.

    Notes
    -----
    The response has ``matched_rules: []`` and ``actions: []``.
    """
    raise NotImplementedError(
        "step_frozen_account is not implemented yet (Member 4 / Phase 1)."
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
    Nothing.

    Notes
    -----
    The available balance is what is left after every approved debit, every
    reserved hold and every credit so far.
    """
    raise NotImplementedError(
        "step_insufficient_funds is not implemented yet (Member 4 / Phase 1)."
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
    This calls the feature engine for the facts the enabled rules read, then
    the evaluator. The facts map must contain every fact read by an enabled
    rule, with ``None`` for a missing value, and must not echo ``event.*``
    fields.
    """
    raise NotImplementedError(
        "step_rule_engine is not implemented yet (Member 4 / Phase 1)."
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
    raise NotImplementedError(
        "step_hold_capacity is not implemented yet (Member 4 / Phase 1)."
    )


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
        The actions, with the ``FREEZE`` action appended when it applies.

    Raises
    ------
    Nothing.

    Notes
    -----
    The action is ``{"type": "FREEZE", "account_id": "<account_id>"}``. A
    freeze lasts for the rest of the night and cannot be undone.
    """
    raise NotImplementedError(
        "step_freeze is not implemented yet (Member 4 / Phase 1)."
    )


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
    Nothing.

    Notes
    -----
    ``APPROVE`` debits the amount, ``HOLD`` reserves it, ``DECLINE``
    changes nothing.
    """
    raise NotImplementedError(
        "step_apply_and_store is not implemented yet (Member 4 / Phase 1)."
    )


# ---------------------------------------------------------------------------
# Ledger, holds and freezes (skeletons -- Member 4 owns the implementation)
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
    raise NotImplementedError(
        "credit_account is not implemented yet (Member 4 / Phase 1)."
    )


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
    raise NotImplementedError(
        "debit_account is not implemented yet (Member 4 / Phase 1)."
    )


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
    raise NotImplementedError(
        "reserve_hold is not implemented yet (Member 4 / Phase 1)."
    )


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
    raise NotImplementedError(
        "release_hold is not implemented yet (Member 4 / Phase 1)."
    )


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
    raise NotImplementedError(
        "capture_hold is not implemented yet (Member 4 / Phase 1)."
    )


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
    A freeze cannot be undone. Money coming in is still affected.
    """
    raise NotImplementedError(
        "freeze_account is not implemented yet (Member 4 / Phase 1)."
    )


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
    raise NotImplementedError(
        "use_hold_capacity is not implemented yet (Member 4 / Phase 1)."
    )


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
    raise NotImplementedError(
        "confirm_fraud_counterparty is not implemented yet (Member 4 / Phase 1)."
    )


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
