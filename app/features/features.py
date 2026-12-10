"""Built-in facts and historical features. **Owner: Member 3.**

Answers the question "what is true right now, given everything that has
happened tonight?" for the ruleset in force.

This module is Phase 0's skeleton. The signatures and contracts are fixed;
the computation is Member 3's job. Every unimplemented entry point raises
``NotImplementedError``.

Responsibilities
----------------
* Event history access.
* Built-in facts (``account.balance``, ``txn.*``, ``counterparty.*``).
* The historical feature registry (``f.*``).
* Time-window calculations.
* Count, sum, maximum and distinct aggregations.
* Missing fact semantics.

Contract
--------
* **Read-only.** Must not mutate ``state`` or ``history``. The engine owns
  every banking state mutation.
* Facts are computed against **pre-event state** and the history of the
  events already processed. The current event is included only where the
  specification requires it, and each feature's definition says which.
* A fact that cannot be computed is **present with the value ``None``**,
  never absent. A rule leaf reading it with any operator other than
  ``is_missing`` is then false (Rule Language 1.4).
* Must not import ``app.gateway`` or ``app.engine``.

How a feature is computed (Rule Language 1.6)
--------------------------------------------
1. History is every valid, non-duplicated event already processed in this
   night, in seq order, whatever decision it got.
2. A feature sees **everything that already happened tonight**, including
   events from before the ``RULES_UPDATE`` whose ruleset was live when they
   arrived. Decisions already given never change.
3. A past event counts only if it has the same value as the current event at
   the feature's key (the same account, customer, device or payee account).
   If the current event has no value there, the feature is missing.
4. "In the W minutes before this event (both ends of the window included)"
   means the event's ``ts`` lies in ``[t - W, t]`` where ``t`` is this
   event's ``ts``. Minutes are whole minutes, rounded down.
5. A rule that mentions something the table does not define reads a
   **missing** fact. Never compute it yourself.
6. Features are only computed for events that reach the rule engine
   (Problem Statement 10.2, step 4).
"""

from __future__ import annotations

from app.core.exceptions import UnsupportedFeatureError
from app.core.models import (
    Event,
    FactValue,
    FactsMap,
    HistoryEntry,
    SessionState,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_facts(
    event: Event,
    state: SessionState,
    required: frozenset[str],
) -> FactsMap:
    """Compute the facts that ``required`` names, for ``event``.

    Parameters
    ----------
    event:
        The event being processed. This is the *current* event; facts that
        read it (event fields, ``txn.hour``, ``counterparty.is_new``) see
        this event.
    state:
        The session state **before** this event is committed to history.
        Its ``history`` holds every valid, non-duplicated event already
        processed, in seq order.
    required:
        The fact names to compute. Only these are computed.

    Returns
    -------
    FactsMap
        Fact name -> value. Every requested name is present in the result;
        a fact that has no value is present with the value ``None``.

    Raises
    ------
    Nothing. Missing values are data, not errors.

    Notes
    -----
    **Must not mutate** ``state``. Read-only.
    """
    raise NotImplementedError(
        "compute_facts is not implemented yet (Member 3 / Phase 1). "
        "See docs/CONTRACTS.md#features for the contract."
    )


def compute_feature(
    name: str,
    event: Event,
    history: list[HistoryEntry],
) -> FactValue:
    """Compute one named feature.

    Parameters
    ----------
    name:
        A feature keyword from the table, e.g. ``f.out_count_10m``.
    event:
        The current event.
    history:
        Every valid, non-duplicated event already processed, in seq order.

    Returns
    -------
    FactValue
        The feature value, or ``None`` when the feature has no value
        ("Missing if there is none").

    Raises
    ------
    UnsupportedFeatureError
        When ``name`` is not a known feature keyword.

    Notes
    -----
    Pure. Does not mutate ``history``.
    """
    raise NotImplementedError(
        "compute_feature is not implemented yet (Member 3 / Phase 1). "
        "See docs/CONTRACTS.md#features for the contract."
    )


def compute_builtin_fact(
    name: str,
    event: Event,
    state: SessionState,
) -> FactValue:
    """Compute one named built-in fact.

    Parameters
    ----------
    name:
        A built-in keyword from the table: ``account.balance``,
        ``txn.hour``, ``txn.geo_is_home``, ``txn.amount_pct_of_monthly_avg``,
        ``counterparty.is_new``, ``counterparty.first_seen_days``,
        ``counterparty.confirmed_fraud`` or
        ``counterparty.mins_since_beneficiary_add``.
    event:
        The current event.
    state:
        The session state before this event is committed to history.

    Returns
    -------
    FactValue
        The fact value, or ``None`` when it does not apply to this event
        (e.g. ``counterparty.is_new`` on a non-transfer is missing).

    Raises
    ------
    UnsupportedFeatureError
        When ``name`` is not a known built-in keyword.

    Notes
    -----
    Pure. ``account.balance`` is the available balance *just before* this
    event; money-out events only.
    """
    raise NotImplementedError(
        "compute_builtin_fact is not implemented yet (Member 3 / Phase 1). "
        "See docs/CONTRACTS.md#features for the contract."
    )


def compute_event_field(event: Event, path: str) -> FactValue:
    """Read one event field by its dotted path.

    Parameters
    ----------
    event:
        The current event.
    path:
        A dotted path such as ``event.amount`` or
        ``event.customer.segment``.

    Returns
    -------
    FactValue
        The field's value, or ``None`` when the event does not carry it.

    Raises
    ------
    UnsupportedFeatureError
        When ``path`` is not an event field path.

    Notes
    -----
    Pure. A field whose value is null is **present** (Rule Language 1.5:
    "An empty string '' is present. An array cannot be addressed."), and
    "A path that is absent in this event, or whose value is null, is
    missing."
    """
    raise NotImplementedError(
        "compute_event_field is not implemented yet (Member 3 / Phase 1)."
    )


# ---------------------------------------------------------------------------
# Aggregations (skeletons -- Member 3 owns the implementation)
# ---------------------------------------------------------------------------

def count_events(
    history: list[HistoryEntry],
    event: Event,
    event_types: frozenset[str],
    key_field: str,
    window_minutes: int,
    include_current: bool = False,
) -> int:
    """Count the earlier events that share the current event's key.

    Parameters
    ----------
    history:
        The already-processed events, in seq order.
    event:
        The current event; its value at ``key_field`` is the key.
    event_types:
        The event types that count, e.g. ``{"LOGIN"}``.
    key_field:
        The field that must match, e.g. ``customer_id`` or ``device_id``.
    window_minutes:
        The window width in minutes, inclusive at both ends.
    include_current:
        Whether the current event counts too. Most features say "The current
        event does not count"; a few say "The current event also counts if
        it qualifies."

    Returns
    -------
    int
        The count, 0 if none.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "count_events is not implemented yet (Member 3 / Phase 1)."
    )


def sum_amounts(
    history: list[HistoryEntry],
    event: Event,
    event_types: frozenset[str],
    key_field: str,
    window_minutes: int,
    include_current: bool = False,
) -> int:
    """Sum the ``amount`` of the earlier events that share the key.

    Parameters
    ----------
    history:
        The already-processed events, in seq order.
    event:
        The current event.
    event_types:
        The event types that count.
    key_field:
        The field that must match.
    window_minutes:
        The window width in minutes, inclusive at both ends.
    include_current:
        Whether the current event counts too.

    Returns
    -------
    int
        The sum, 0 if none.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. Events without an ``amount`` are skipped.
    """
    raise NotImplementedError(
        "sum_amounts is not implemented yet (Member 3 / Phase 1)."
    )


def max_amount(
    history: list[HistoryEntry],
    event: Event,
    event_types: frozenset[str],
    key_field: str,
    window_minutes: int,
    include_current: bool = False,
) -> FactValue:
    """The largest ``amount`` among the earlier events that share the key.

    Parameters
    ----------
    history:
        The already-processed events, in seq order.
    event:
        The current event.
    event_types:
        The event types that count.
    key_field:
        The field that must match.
    window_minutes:
        The window width in minutes, inclusive at both ends.
    include_current:
        Whether the current event counts too.

    Returns
    -------
    FactValue
        The largest amount, or ``None`` when there is none ("Missing if
        none").

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "max_amount is not implemented yet (Member 3 / Phase 1)."
    )


def count_distinct(
    history: list[HistoryEntry],
    event: Event,
    event_types: frozenset[str],
    key_field: str,
    value_field: str,
    window_minutes: int,
    include_current: bool = False,
) -> int:
    """Count the distinct values of one field among the matching events.

    Parameters
    ----------
    history:
        The already-processed events, in seq order.
    event:
        The current event.
    event_types:
        The event types that count.
    key_field:
        The field that must match.
    value_field:
        The field whose distinct values are counted, e.g. ``agent_id``.
    window_minutes:
        The window width in minutes, inclusive at both ends.
    include_current:
        Whether the current event counts too.

    Returns
    -------
    int
        The number of distinct values, 0 if none.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. "Values of different types differ": a value of one type is never
    equal to a value of another type.
    """
    raise NotImplementedError(
        "count_distinct is not implemented yet (Member 3 / Phase 1)."
    )


def minutes_since(
    history: list[HistoryEntry],
    event: Event,
    event_types: frozenset[str],
    key_field: str,
) -> FactValue:
    """Whole minutes since the latest earlier matching event.

    Parameters
    ----------
    history:
        The already-processed events, in seq order.
    event:
        The current event.
    event_types:
        The event types that count, e.g. ``{"SIM_SWAP"}``.
    key_field:
        The field that must match, e.g. ``customer_id``.

    Returns
    -------
    FactValue
        The number of whole minutes, rounded down, or ``None`` when there is
        no such earlier event ("Missing if there is none").

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. This is the shape of every ``f.mins_since_*`` feature.
    """
    raise NotImplementedError(
        "minutes_since is not implemented yet (Member 3 / Phase 1)."
    )


def latest_event_field(
    history: list[HistoryEntry],
    event: Event,
    event_types: frozenset[str],
    key_field: str,
    value_field: str,
) -> FactValue:
    """A field of the latest earlier matching event.

    Parameters
    ----------
    history:
        The already-processed events, in seq order.
    event:
        The current event.
    event_types:
        The event types that count.
    key_field:
        The field that must match.
    value_field:
        The field to read off the latest matching event.

    Returns
    -------
    FactValue
        The value, or ``None`` when there is no such event or when that
        event's field is absent ("Missing if there is none, or if that event
        has no event.<value>").

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. This is the shape of ``f.last_memo``, ``f.last_out_memo``,
    ``f.last_reset_method`` and ``f.new_device``.
    """
    raise NotImplementedError(
        "latest_event_field is not implemented yet (Member 3 / Phase 1)."
    )


# ---------------------------------------------------------------------------
# Registry (skeletons -- Member 3 owns the implementation)
# ---------------------------------------------------------------------------

def is_feature(name: str) -> bool:
    """True when ``name`` is a feature keyword of the table (``f.*``).

    Parameters
    ----------
    name:
        The candidate keyword.

    Returns
    -------
    bool
        Whether the name is a known feature.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "is_feature is not implemented yet (Member 3 / Phase 1)."
    )


def is_builtin_fact(name: str) -> bool:
    """True when ``name`` is a built-in keyword of the table.

    Parameters
    ----------
    name:
        The candidate keyword, e.g. ``txn.hour`` or
        ``counterparty.is_new``.

    Returns
    -------
    bool
        Whether the name is a known built-in fact.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "is_builtin_fact is not implemented yet (Member 3 / Phase 1)."
    )


def is_event_field(name: str) -> bool:
    """True when ``name`` is an event field path (``event.*``).

    Parameters
    ----------
    name:
        The candidate path.

    Returns
    -------
    bool
        Whether the path addresses an event field.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "is_event_field is not implemented yet (Member 3 / Phase 1)."
    )


__all__ = [
    "compute_builtin_fact",
    "compute_event_field",
    "compute_facts",
    "compute_feature",
    "count_distinct",
    "count_events",
    "is_builtin_fact",
    "is_event_field",
    "is_feature",
    "latest_event_field",
    "max_amount",
    "minutes_since",
    "sum_amounts",
]
