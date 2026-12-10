"""Built-in facts and historical features. **Owner: Member 3.**

Answers the question "what is true right now, given everything that has
happened tonight?" for the ruleset in force.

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

Key and value fields
--------------------
Aggregations name fields by their :class:`~app.core.models.HistoryEntry`
names (``account_id``, ``customer_id``, ``device_id``, ``card_id``,
``agent_id``, ``counterparty_account_id``, ...). On the current
:class:`~app.core.models.Event` the same name is read from its natural place,
e.g. ``customer_id`` is ``event.customer.id``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from functools import partial
from typing import Any

from pydantic import BaseModel

from app.core.constants import MONEY_OUT_EVENT_TYPES, EventType
from app.core.exceptions import UnsupportedFeatureError
from app.core.models import (
    Event,
    FactValue,
    FactsMap,
    HistoryEntry,
    SessionState,
)

#: Bangladesh Standard Time. Every clock-based fact is read on a Dhaka clock.
DHAKA = timezone(timedelta(hours=6))

#: "Outgoing payments": the four money-out kinds, always said together.
_OUT_TYPES: frozenset[EventType] = frozenset(MONEY_OUT_EVENT_TYPES)

#: A row of history seen through one accessor: field name -> value.
_Getter = Callable[[str], Any]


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
        The fact names to compute. Only these are computed. ``event.*``
        paths are computed too, because the evaluator needs them; removing
        them from the HTTP response is the caller's job.

    Returns
    -------
    FactsMap
        Fact name -> value. Every requested name is present in the result;
        a fact that has no value is present with the value ``None``. A name
        the keyword table does not define is present with ``None``
        (Rule Language 1.6 item 5).

    Raises
    ------
    Nothing. Missing values are data, not errors.

    Notes
    -----
    **Must not mutate** ``state``. Read-only.
    """
    facts: FactsMap = {}
    for name in sorted(required):
        if is_event_field(name):
            facts[name] = compute_event_field(event, name)
        elif is_builtin_fact(name):
            facts[name] = compute_builtin_fact(name, event, state)
        elif is_feature(name):
            facts[name] = compute_feature(name, event, state.history)
        else:
            facts[name] = None
    return facts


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
        ("Missing if there is none"), or when the current event has no
        value at the feature's key (Rule Language 1.6 item 3).

    Raises
    ------
    UnsupportedFeatureError
        When ``name`` is not a known feature keyword.

    Notes
    -----
    Pure. Does not mutate ``history``.
    """
    spec = _FEATURES.get(name)
    if spec is None:
        raise UnsupportedFeatureError(f"{name!r} is not a feature of the keyword table")

    rows = _select(
        history,
        event,
        spec.types,
        spec.key,
        spec.window,
        include_current=spec.include_current,
        where=spec.where,
    )
    if rows is None:
        return None

    if spec.kind == "count":
        return len(rows)
    if spec.kind == "sum":
        return sum(_amounts(rows))
    if spec.kind == "max":
        return max(_amounts(rows), default=None)
    if spec.kind == "distinct":
        assert spec.value_field is not None
        return _distinct(rows, spec.value_field)
    if spec.kind == "since":
        return _minutes_since_latest(rows, event)
    if spec.kind == "latest":
        assert spec.value_field is not None
        return _to_fact_value(rows[-1](spec.value_field)) if rows else None
    raise UnsupportedFeatureError(f"unknown feature kind {spec.kind!r} for {name!r}")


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
    if name not in _BUILTIN_FACTS:
        raise UnsupportedFeatureError(f"{name!r} is not a built-in fact of the keyword table")

    if name.startswith("counterparty."):
        return _counterparty_fact(name, event, state)

    if event.type not in _OUT_TYPES:
        return None

    if name == "account.balance":
        account = state.accounts.get(event.account_id) if event.account_id else None
        return account.balance if account is not None else None

    if name == "txn.hour":
        return _dhaka(event.ts).hour

    customer = event.customer
    if name == "txn.geo_is_home":
        if event.geo is None or customer is None or customer.home_geo is None:
            return None
        return event.geo == customer.home_geo

    # txn.amount_pct_of_monthly_avg
    if event.amount is None or customer is None or customer.avg_monthly_out is None:
        return None
    return event.amount * 100 // max(1, customer.avg_monthly_out)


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
        Enums are returned as their string value, dates and timestamps in
        their wire format (``YYYY-MM-DD``, ``YYYY-MM-DDTHH:MM:SS+06:00``).
        A field that is an object or an array is not a scalar fact and reads
        as ``None``.

    Raises
    ------
    UnsupportedFeatureError
        When ``path`` is not an event field path.

    Notes
    -----
    Pure. "A path that is absent in this event, or whose value is null, is
    missing. An empty string "" is present. Array elements cannot be
    addressed." (Rule Language 1.5). Fields that the request schema does not
    define are ignored (Problem Statement 7.2), so they read as missing.
    """
    if not is_event_field(path):
        raise UnsupportedFeatureError(f"{path!r} is not an event field path")

    node: Any = event
    for part in path.split(".")[1:]:
        if not isinstance(node, BaseModel) or part not in type(node).model_fields:
            return None
        node = getattr(node, part)
        if node is None:
            return None
    return _to_fact_value(node)


# ---------------------------------------------------------------------------
# Aggregations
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
        The count, 0 if none. Also 0 when the current event has no value at
        ``key_field``; :func:`compute_feature` reports that case as missing.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    rows = _select(history, event, event_types, key_field, window_minutes, include_current)
    return len(rows) if rows else 0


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
    rows = _select(history, event, event_types, key_field, window_minutes, include_current)
    return sum(_amounts(rows)) if rows else 0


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
    rows = _select(history, event, event_types, key_field, window_minutes, include_current)
    return max(_amounts(rows), default=None) if rows else None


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
    equal to a value of another type. An event with no value at
    ``value_field`` contributes nothing.
    """
    rows = _select(history, event, event_types, key_field, window_minutes, include_current)
    return _distinct(rows, value_field) if rows else 0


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
    rows = _select(history, event, event_types, key_field, None)
    return _minutes_since_latest(rows, event) if rows else None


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
    rows = _select(history, event, event_types, key_field, None)
    return _to_fact_value(rows[-1](value_field)) if rows else None


# ---------------------------------------------------------------------------
# Registry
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
        Whether the name is a known feature. Windows the table does not
        list (``f.out_count_45m``) are not features.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    return name in _FEATURES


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
    return name in _BUILTIN_FACTS


def is_event_field(name: str) -> bool:
    """True when ``name`` is an event field path (``event.*``).

    Parameters
    ----------
    name:
        The candidate path.

    Returns
    -------
    bool
        Whether the path addresses an event field: ``event.`` followed by
        one or more non-empty segments. Whether the event actually carries
        that field is decided by :func:`compute_event_field`.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    parts = name.split(".")
    return len(parts) >= 2 and parts[0] == "event" and all(parts[1:])


# ---------------------------------------------------------------------------
# The keyword table (Rule Language 2)
# ---------------------------------------------------------------------------

_BUILTIN_FACTS: frozenset[str] = frozenset(
    {
        "account.balance",
        "txn.hour",
        "txn.geo_is_home",
        "txn.amount_pct_of_monthly_avg",
        "counterparty.is_new",
        "counterparty.first_seen_days",
        "counterparty.confirmed_fraud",
        "counterparty.mins_since_beneficiary_add",
    }
)


@dataclass(frozen=True)
class _Feature:
    """One row of the feature table.

    ``kind`` is the aggregation: ``count``, ``sum``, ``max``, ``distinct``,
    ``since`` (whole minutes since the latest) or ``latest`` (a field of the
    latest). ``window`` is ``None`` for features that look at the whole
    night so far.
    """

    kind: str
    types: frozenset[EventType]
    key: str
    window: int | None = None
    include_current: bool = False
    value_field: str | None = None
    where: Callable[[_Getter], bool] | None = None


def _failed(get: _Getter) -> bool:
    return get("success") is False


def _succeeded(get: _Getter) -> bool:
    return get("success") is True


def _amount_at_least_10000(get: _Getter) -> bool:
    amount = get("amount")
    return _is_int(amount) and amount >= 10000


def _amount_at_most_100(get: _Getter) -> bool:
    amount = get("amount")
    return _is_int(amount) and amount <= 100


def _payee_never_paid(get: _Getter) -> bool:
    return get("counterparty_first_seen") is None


_LOGIN = frozenset({EventType.LOGIN})
_TRANSFER = frozenset({EventType.TRANSFER})
_CARD = frozenset({EventType.CARD_TXN})
_CASHOUT = frozenset({EventType.MFS_CASHOUT})

_FEATURES: dict[str, _Feature] = {
    "f.agents_90m": _Feature(
        "distinct", _CASHOUT, "account_id", 90, include_current=True, value_field="agent_id"
    ),
    "f.bills_20m": _Feature("count", frozenset({EventType.BILL_PAY}), "account_id", 20),
    "f.card_30m": _Feature("count", _CARD, "card_id", 30),
    "f.card_cnt_5m": _Feature("count", _CARD, "card_id", 5),
    "f.card_count_10m": _Feature("count", _CARD, "card_id", 10),
    "f.card_max_120m": _Feature("max", _CARD, "card_id", 120, include_current=True),
    "f.card_max_30m": _Feature("max", _CARD, "card_id", 30),
    "f.card_txn_15m": _Feature("count", _CARD, "card_id", 15),
    "f.cash_count_60m": _Feature("count", _CASHOUT, "customer_id", 60),
    "f.cash_max_45m": _Feature("max", _CASHOUT, "account_id", 45),
    "f.cashouts_10m": _Feature("count", _CASHOUT, "account_id", 10),
    "f.cp_senders_30m": _Feature(
        "distinct",
        _TRANSFER,
        "counterparty_account_id",
        30,
        include_current=True,
        value_field="account_id",
    ),
    "f.cust_amt_60m": _Feature(
        "sum", frozenset({EventType.TRANSFER, EventType.LOGIN}), "customer_id", 60
    ),
    "f.dev_big_60m": _Feature(
        "count",
        frozenset({EventType.TRANSFER, EventType.MFS_CASHOUT}),
        "device_id",
        60,
        where=_amount_at_least_10000,
    ),
    "f.dev_fail_30m": _Feature("count", _LOGIN, "device_id", 30, where=_failed),
    "f.dev_people_60m": _Feature(
        "distinct",
        frozenset({EventType.LOGIN, EventType.TRANSFER}),
        "device_id",
        60,
        value_field="customer_id",
    ),
    "f.devices_60m": _Feature(
        "distinct", _LOGIN, "customer_id", 60, value_field="device_id"
    ),
    "f.failed_25m": _Feature("count", _LOGIN, "customer_id", 25, where=_failed),
    **{
        f"f.failed_logins_{n}m": _Feature("count", _LOGIN, "customer_id", n, where=_failed)
        for n in (20, 30, 45, 60)
    },
    "f.last_memo": _Feature("latest", _TRANSFER, "account_id", value_field="memo"),
    "f.last_out_memo": _Feature(
        "latest",
        frozenset({EventType.TRANSFER, EventType.MFS_CASHOUT}),
        "account_id",
        value_field="memo",
    ),
    "f.last_reset_method": _Feature(
        "latest",
        frozenset({EventType.PASSWORD_RESET}),
        "customer_id",
        value_field="method",
    ),
    "f.mins_since_device_change": _Feature(
        "since", frozenset({EventType.DEVICE_CHANGE}), "customer_id"
    ),
    "f.mins_since_fail": _Feature("since", _LOGIN, "customer_id", where=_failed),
    "f.mins_since_login": _Feature("since", _LOGIN, "customer_id", where=_succeeded),
    "f.mins_since_out": _Feature("since", _OUT_TYPES, "account_id"),
    "f.mins_since_reset": _Feature(
        "since", frozenset({EventType.PASSWORD_RESET}), "customer_id"
    ),
    "f.mins_since_sim_swap": _Feature(
        "since", frozenset({EventType.SIM_SWAP}), "customer_id"
    ),
    "f.new_device": _Feature(
        "latest",
        frozenset({EventType.DEVICE_CHANGE}),
        "customer_id",
        value_field="new_device_id",
    ),
    "f.out_cnt_60m": _Feature("count", _OUT_TYPES, "account_id", 60),
    **{
        f"f.out_count_{n}m": _Feature("count", _OUT_TYPES, "account_id", n)
        for n in (10, 15, 20, 25, 30)
    },
    "f.out_new_sum_90m": _Feature(
        "sum", _TRANSFER, "account_id", 90, where=_payee_never_paid
    ),
    "f.out_sum_30m_inc": _Feature(
        "sum", _OUT_TYPES, "account_id", 30, include_current=True
    ),
    **{
        f"f.out_sum_{n}m": _Feature("sum", _OUT_TYPES, "account_id", n)
        for n in (15, 30, 60, 90)
    },
    "f.payers_60m": _Feature(
        "distinct", _TRANSFER, "counterparty_account_id", 60, value_field="account_id"
    ),
    "f.senders_15m": _Feature(
        "distinct",
        _TRANSFER,
        "counterparty_account_id",
        15,
        include_current=True,
        value_field="account_id",
    ),
    "f.senders_to_cp_60m": _Feature(
        "distinct",
        _TRANSFER,
        "counterparty_account_id",
        60,
        include_current=True,
        value_field="account_id",
    ),
    "f.small_card_10m": _Feature(
        "count", _CARD, "card_id", 10, where=_amount_at_most_100
    ),
    "f.tr_max_60m": _Feature("max", _TRANSFER, "account_id", 60),
}


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _counterparty_fact(name: str, event: Event, state: SessionState) -> FactValue:
    """The ``counterparty.*`` built-ins. Transfers only; missing elsewhere."""
    counterparty = event.counterparty
    if event.type != EventType.TRANSFER or counterparty is None:
        return None

    if name == "counterparty.is_new":
        return counterparty.first_seen is None

    if name == "counterparty.first_seen_days":
        if counterparty.first_seen is None:
            return None
        return (_dhaka(event.ts).date() - counterparty.first_seen).days

    if name == "counterparty.confirmed_fraud":
        return counterparty.account_id in state.confirmed_fraud_counterparties

    # counterparty.mins_since_beneficiary_add
    payee = counterparty.account_id
    rows = _select(
        state.history,
        event,
        frozenset({EventType.BENEFICIARY_ADD}),
        "customer_id",
        None,
        where=lambda get: _same(get("beneficiary_account_id"), payee),
    )
    return _minutes_since_latest(rows, event) if rows else None


def _select(
    history: list[HistoryEntry],
    event: Event,
    event_types: frozenset[str],
    key_field: str,
    window_minutes: int | None,
    include_current: bool = False,
    where: Callable[[_Getter], bool] | None = None,
) -> list[_Getter] | None:
    """The events that count for a feature, in seq order.

    Returns ``None`` when the current event has no value at ``key_field``:
    the feature is then missing (Rule Language 1.6 item 3). A window of
    ``None`` means the whole night so far.
    """
    key = _event_value(event, key_field)
    if key is None:
        return None

    start = event.ts - timedelta(minutes=window_minutes) if window_minutes is not None else None
    selected: list[_Getter] = []
    for get in _rows(history, event, include_current):
        if get("type") not in event_types:
            continue
        if not _same(get(key_field), key):
            continue
        if start is not None and not start <= get("ts") <= event.ts:
            continue
        if where is not None and not where(get):
            continue
        selected.append(get)
    return selected


def _rows(
    history: list[HistoryEntry], event: Event, include_current: bool
) -> Iterator[_Getter]:
    """History as accessors, then the current event if it may count.

    Only entries with a lower ``seq`` than the current event are history:
    the facts are computed against pre-event state, and a copy of the
    current event must never count twice.
    """
    for entry in history:
        if entry.seq < event.seq:
            yield partial(_entry_value, entry)
    if include_current:
        yield partial(_event_value, event)


def _entry_value(entry: HistoryEntry, field: str) -> Any:
    """A field of a history entry, ``None`` when the entry does not record it."""
    return getattr(entry, field, None)


def _event_value(event: Event, field: str) -> Any:
    """The current event's value under a ``HistoryEntry`` field name."""
    if field == "customer_id":
        return event.customer.id if event.customer is not None else None
    if field == "counterparty_account_id":
        return event.counterparty.account_id if event.counterparty is not None else None
    if field == "counterparty_first_seen":
        return event.counterparty.first_seen if event.counterparty is not None else None
    if field == "beneficiary_account_id":
        return event.beneficiary.account_id if event.beneficiary is not None else None
    return getattr(event, field, None)


def _same(value: Any, key: Any) -> bool:
    """Equal and of the same type: values of different types differ."""
    return value is not None and type(value) is type(key) and value == key


def _is_int(value: Any) -> bool:
    """A whole number; booleans are not numbers (Rule Language 1.4)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _amounts(rows: list[_Getter]) -> list[int]:
    """The amounts of the rows; events without an amount are skipped."""
    return [amount for get in rows if _is_int(amount := get("amount"))]


def _distinct(rows: list[_Getter], value_field: str) -> int:
    """Distinct non-null values; values of different types differ."""
    return len(
        {(type(value), value) for get in rows if (value := get(value_field)) is not None}
    )


def _minutes_since_latest(rows: list[_Getter], event: Event) -> FactValue:
    """Whole minutes, rounded down, from the latest row to the current event."""
    if not rows:
        return None
    elapsed = event.ts - rows[-1]("ts")
    return int(elapsed.total_seconds()) // 60


def _dhaka(ts: datetime) -> datetime:
    """``ts`` on a Dhaka clock. A naive timestamp is taken as Dhaka time."""
    return ts if ts.tzinfo is None else ts.astimezone(DHAKA)


def _to_fact_value(value: Any) -> FactValue:
    """A field value as the JSON scalar a rule compares against."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (str, int, float)):
        return value
    return None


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
