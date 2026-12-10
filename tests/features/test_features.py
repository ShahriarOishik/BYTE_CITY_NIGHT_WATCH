"""Tests for the features module (Member 3).

Every feature is computed from a hand-built history. The gateway owns the
real history, so these tests build ``HistoryEntry`` records themselves with
:func:`entry`, the way the gateway is expected to.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.constants import EventType
from app.core.exceptions import UnsupportedFeatureError
from app.core.models import AccountState, Event, HistoryEntry, SessionState
from app.features import features as fx
from app.features.features import (
    compute_builtin_fact,
    compute_event_field,
    compute_facts,
    compute_feature,
    count_distinct,
    count_events,
    is_builtin_fact,
    is_event_field,
    is_feature,
    latest_event_field,
    max_amount,
    minutes_since,
    sum_amounts,
)

T0 = datetime.fromisoformat("2026-12-10T23:00:00+06:00")

CUSTOMER = {
    "id": "C-1",
    "segment": "SALARIED",
    "age_band": "26-35",
    "account_age_days": 1460,
    "last_active_days": 1,
    "avg_monthly_out": 30000,
    "home_geo": "Rajshahi",
}
OTHER_CUSTOMER = {**CUSTOMER, "id": "C-2"}


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

def at(minutes: float) -> str:
    """A timestamp ``minutes`` after T0, in the wire format."""
    return (T0 + timedelta(minutes=minutes)).isoformat()


def make_event(seq: int, type_: EventType, minutes: float, **fields: Any) -> Event:
    """An event of night ``S-1`` at ``T0 + minutes``."""
    ts = at(minutes)
    fields.setdefault("customer", CUSTOMER)
    return Event(session_id="S-1", seq=seq, type=type_, ts=ts, received_at=ts, **fields)


def transfer(seq: int, minutes: float, **fields: Any) -> Event:
    defaults: dict[str, Any] = {
        "account_id": "A-1",
        "amount": 1000,
        "rail": "NPSB",
        "device_id": "D-1",
        "geo": "Dhaka",
        "counterparty": {
            "account_id": "X-1",
            "bank": "Eastern Bank",
            "name": "Payee",
            "first_seen": None,
        },
    }
    return make_event(seq, EventType.TRANSFER, minutes, **{**defaults, **fields})


def card(seq: int, minutes: float, **fields: Any) -> Event:
    defaults: dict[str, Any] = {
        "account_id": "A-1",
        "amount": 500,
        "card_id": "K-1",
        "entry_mode": "ONLINE",
        "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"},
    }
    return make_event(seq, EventType.CARD_TXN, minutes, **{**defaults, **fields})


def cashout(seq: int, minutes: float, **fields: Any) -> Event:
    defaults: dict[str, Any] = {
        "account_id": "A-1",
        "amount": 2000,
        "agent_id": "AG-1",
        "geo": "Dhaka",
    }
    return make_event(seq, EventType.MFS_CASHOUT, minutes, **{**defaults, **fields})


def login(seq: int, minutes: float, success: bool, **fields: Any) -> Event:
    defaults: dict[str, Any] = {"device_id": "D-1", "geo": "Dhaka", "success": success}
    return make_event(seq, EventType.LOGIN, minutes, **{**defaults, **fields})


def entry(event: Event, **overrides: Any) -> HistoryEntry:
    """The history record the gateway commits for ``event``."""
    cp = event.counterparty
    record: dict[str, Any] = {
        "seq": event.seq,
        "type": event.type,
        "ts": event.ts,
        "received_at": event.received_at,
        "account_id": event.account_id,
        "customer_id": event.customer.id if event.customer else None,
        "device_id": event.device_id,
        "card_id": event.card_id,
        "agent_id": event.agent_id,
        "geo": event.geo,
        "amount": event.amount,
        "memo": event.memo,
        "counterparty_account_id": cp.account_id if cp else None,
        "counterparty_first_seen": cp.first_seen if cp else None,
        "success": event.success,
        "new_device_id": event.new_device_id,
        "method": event.method,
        "beneficiary_account_id": event.beneficiary.account_id if event.beneficiary else None,
    }
    record.update(overrides)
    return HistoryEntry(**record)


def history_of(*events: Event) -> list[HistoryEntry]:
    return [entry(e) for e in events]


@pytest.fixture
def state() -> SessionState:
    s = SessionState(session_id="S-1", started=True)
    s.accounts["A-1"] = AccountState(account_id="A-1", customer_id="C-1", balance=50000)
    return s


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

TABLE_FEATURES = [
    "f.agents_90m", "f.bills_20m", "f.card_30m", "f.card_cnt_5m",
    "f.card_count_10m", "f.card_max_120m", "f.card_max_30m", "f.card_txn_15m",
    "f.cash_count_60m", "f.cash_max_45m", "f.cashouts_10m", "f.cp_senders_30m",
    "f.cust_amt_60m", "f.dev_big_60m", "f.dev_fail_30m", "f.dev_people_60m",
    "f.devices_60m", "f.failed_25m", "f.failed_logins_20m", "f.failed_logins_30m",
    "f.failed_logins_45m", "f.failed_logins_60m", "f.last_memo", "f.last_out_memo",
    "f.last_reset_method", "f.mins_since_device_change", "f.mins_since_fail",
    "f.mins_since_login", "f.mins_since_out", "f.mins_since_reset",
    "f.mins_since_sim_swap", "f.new_device", "f.out_cnt_60m", "f.out_count_10m",
    "f.out_count_15m", "f.out_count_20m", "f.out_count_25m", "f.out_count_30m",
    "f.out_new_sum_90m", "f.out_sum_30m_inc", "f.out_sum_15m", "f.out_sum_30m",
    "f.out_sum_60m", "f.out_sum_90m", "f.payers_60m", "f.senders_15m",
    "f.senders_to_cp_60m", "f.small_card_10m", "f.tr_max_60m",
]


def test_registry_holds_exactly_the_table_features() -> None:
    assert set(fx._FEATURES) == set(TABLE_FEATURES)
    assert all(is_feature(name) for name in TABLE_FEATURES)


@pytest.mark.parametrize(
    "name", ["f.out_count_45m", "f.failed_logins_10m", "f.out_sum_20m", "f.risk_score", "out_count_10m"]
)
def test_windows_and_names_the_table_lacks_are_not_features(name: str) -> None:
    assert not is_feature(name)


def test_builtin_registry() -> None:
    assert is_builtin_fact("account.balance")
    assert is_builtin_fact("counterparty.mins_since_beneficiary_add")
    assert not is_builtin_fact("txn.amount")
    assert not is_builtin_fact("f.out_count_10m")


def test_event_field_paths() -> None:
    assert is_event_field("event.amount")
    assert is_event_field("event.customer.segment")
    assert not is_event_field("event")
    assert not is_event_field("event.")
    assert not is_event_field("events.amount")
    assert not is_event_field("txn.hour")


def test_unknown_names_raise_in_the_single_fact_functions(state: SessionState) -> None:
    event = transfer(2, 0)
    with pytest.raises(UnsupportedFeatureError):
        compute_feature("f.risk_score", event, [])
    with pytest.raises(UnsupportedFeatureError):
        compute_builtin_fact("txn.amount", event, state)
    with pytest.raises(UnsupportedFeatureError):
        compute_event_field(event, "amount")


# ---------------------------------------------------------------------------
# Event fields
# ---------------------------------------------------------------------------

def test_event_fields_read_top_level_and_nested_values() -> None:
    event = transfer(2, 0, memo="rent")
    assert compute_event_field(event, "event.amount") == 1000
    assert compute_event_field(event, "event.customer.segment") == "SALARIED"
    assert compute_event_field(event, "event.counterparty.account_id") == "X-1"
    assert compute_event_field(event, "event.memo") == "rent"


def test_enum_fields_read_as_plain_strings() -> None:
    event = transfer(2, 0)
    assert compute_event_field(event, "event.type") == "TRANSFER"
    assert type(compute_event_field(event, "event.rail")) is str
    assert compute_event_field(event, "event.rail") == "NPSB"


def test_absent_and_null_fields_are_missing_but_empty_string_is_present() -> None:
    assert compute_event_field(transfer(2, 0), "event.memo") is None
    assert compute_event_field(transfer(2, 0, memo=None), "event.memo") is None
    assert compute_event_field(transfer(2, 0, memo=""), "event.memo") == ""
    assert compute_event_field(transfer(2, 0), "event.merchant.category") is None
    assert compute_event_field(transfer(2, 0), "event.counterparty.first_seen") is None


def test_dates_and_timestamps_read_in_wire_format() -> None:
    event = transfer(
        2, 0,
        counterparty={"account_id": "X-1", "bank": "B", "name": "N", "first_seen": "2026-11-01"},
    )
    assert compute_event_field(event, "event.counterparty.first_seen") == "2026-11-01"
    assert compute_event_field(event, "event.ts") == "2026-12-10T23:00:00+06:00"


def test_booleans_stay_booleans() -> None:
    assert compute_event_field(login(2, 0, success=False), "event.success") is False


def test_unlisted_and_object_paths_are_missing() -> None:
    event = transfer(2, 0, risk_score=99)
    assert compute_event_field(event, "event.risk_score") is None
    assert compute_event_field(event, "event.customer") is None
    assert compute_event_field(event, "event.amount.value") is None


# ---------------------------------------------------------------------------
# Built-in facts
# ---------------------------------------------------------------------------

def test_account_balance_is_the_pre_event_available_balance(state: SessionState) -> None:
    assert compute_builtin_fact("account.balance", transfer(2, 0), state) == 50000


@pytest.mark.parametrize(
    "event",
    [
        login(2, 0, success=True),
        make_event(2, EventType.SALARY_CREDIT, 0, account_id="A-1", amount=100, source="ACME"),
    ],
)
def test_money_out_built_ins_are_missing_on_other_events(state: SessionState, event: Event) -> None:
    for name in ("account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg"):
        assert compute_builtin_fact(name, event, state) is None


def test_txn_hour_reads_a_dhaka_clock(state: SessionState) -> None:
    assert compute_builtin_fact("txn.hour", transfer(2, 0), state) == 23
    utc = Event(
        session_id="S-1", seq=2, type=EventType.BILL_PAY,
        ts="2026-12-10T18:30:00+00:00", received_at="2026-12-10T18:30:00+00:00",
        customer=CUSTOMER, account_id="A-1", amount=100, biller_category="GAS",
    )
    assert compute_builtin_fact("txn.hour", utc, state) == 0


def test_geo_is_home(state: SessionState) -> None:
    assert compute_builtin_fact("txn.geo_is_home", transfer(2, 0, geo="Rajshahi"), state) is True
    assert compute_builtin_fact("txn.geo_is_home", transfer(2, 0, geo="rajshahi"), state) is False
    assert compute_builtin_fact("txn.geo_is_home", card(2, 0), state) is None


def test_amount_pct_of_monthly_avg_rounds_down_and_guards_zero(state: SessionState) -> None:
    assert compute_builtin_fact("txn.amount_pct_of_monthly_avg", transfer(2, 0, amount=10001), state) == 33
    zero = transfer(2, 0, amount=150, customer={**CUSTOMER, "avg_monthly_out": 0})
    assert compute_builtin_fact("txn.amount_pct_of_monthly_avg", zero, state) == 15000


def test_counterparty_is_new_and_first_seen_days(state: SessionState) -> None:
    new = transfer(2, 0)
    assert compute_builtin_fact("counterparty.is_new", new, state) is True
    assert compute_builtin_fact("counterparty.first_seen_days", new, state) is None

    known = transfer(
        2, 0,
        counterparty={"account_id": "X-1", "bank": "B", "name": "N", "first_seen": "2026-12-01"},
    )
    assert compute_builtin_fact("counterparty.is_new", known, state) is False
    assert compute_builtin_fact("counterparty.first_seen_days", known, state) == 9


def test_first_seen_days_counts_dhaka_calendar_days(state: SessionState) -> None:
    after_midnight = Event(
        session_id="S-1", seq=2, type=EventType.TRANSFER,
        ts="2026-12-10T18:30:00+00:00", received_at="2026-12-10T18:30:00+00:00",
        customer=CUSTOMER, account_id="A-1", amount=100, rail="NPSB",
        device_id="D-1", geo="Dhaka",
        counterparty={"account_id": "X-1", "bank": "B", "name": "N", "first_seen": "2026-12-10"},
    )
    assert compute_builtin_fact("counterparty.first_seen_days", after_midnight, state) == 1


def test_confirmed_fraud_reads_the_session(state: SessionState) -> None:
    event = transfer(2, 0)
    assert compute_builtin_fact("counterparty.confirmed_fraud", event, state) is False
    state.confirmed_fraud_counterparties.add("X-1")
    assert compute_builtin_fact("counterparty.confirmed_fraud", event, state) is True


def test_counterparty_facts_are_missing_on_non_transfers(state: SessionState) -> None:
    for name in sorted(n for n in fx._BUILTIN_FACTS if n.startswith("counterparty.")):
        assert compute_builtin_fact(name, card(2, 0), state) is None


def test_mins_since_beneficiary_add(state: SessionState) -> None:
    add = make_event(
        1, EventType.BENEFICIARY_ADD, 0,
        beneficiary={"account_id": "X-1", "bank": "B", "name": "N"},
    )
    other_payee = make_event(
        2, EventType.BENEFICIARY_ADD, 5,
        beneficiary={"account_id": "X-9", "bank": "B", "name": "N"},
    )
    state.history = history_of(add, other_payee)
    event = transfer(3, 12.99)
    assert compute_builtin_fact("counterparty.mins_since_beneficiary_add", event, state) == 12
    assert compute_builtin_fact(
        "counterparty.mins_since_beneficiary_add", transfer(3, 13, counterparty={
            "account_id": "X-2", "bank": "B", "name": "N", "first_seen": None,
        }), state,
    ) is None


def test_beneficiary_add_by_another_customer_does_not_count(state: SessionState) -> None:
    add = make_event(
        1, EventType.BENEFICIARY_ADD, 0, customer=OTHER_CUSTOMER,
        beneficiary={"account_id": "X-1", "bank": "B", "name": "N"},
    )
    state.history = history_of(add)
    assert compute_builtin_fact("counterparty.mins_since_beneficiary_add", transfer(2, 1), state) is None


# ---------------------------------------------------------------------------
# Windows, keys and the current event
# ---------------------------------------------------------------------------

def test_window_includes_both_ends() -> None:
    history = history_of(transfer(1, 0), transfer(2, 5))
    assert compute_feature("f.out_count_10m", transfer(3, 10), history) == 2
    assert compute_feature("f.out_count_10m", transfer(3, 10 + 1 / 60), history) == 1


def test_current_event_does_not_count_unless_the_table_says_so() -> None:
    history = history_of(transfer(1, 0, amount=300))
    current = transfer(2, 1, amount=700)
    assert compute_feature("f.out_sum_30m", current, history) == 300
    assert compute_feature("f.out_sum_30m_inc", current, history) == 1000


def test_current_event_counts_only_if_it_qualifies() -> None:
    history = history_of(cashout(1, 0, agent_id="AG-1"))
    assert compute_feature("f.agents_90m", cashout(2, 1, agent_id="AG-2"), history) == 2
    assert compute_feature("f.agents_90m", transfer(2, 1), history) == 1


def test_other_keys_do_not_count() -> None:
    history = history_of(transfer(1, 0, account_id="A-2", customer=OTHER_CUSTOMER))
    assert compute_feature("f.out_count_10m", transfer(2, 1), history) == 0


def test_feature_is_missing_when_the_current_event_has_no_key() -> None:
    history = history_of(card(1, 0))
    assert compute_feature("f.card_30m", transfer(2, 1), history) is None
    assert compute_feature("f.senders_15m", card(2, 1), history) is None


def test_history_at_or_after_the_current_seq_is_ignored() -> None:
    current = transfer(3, 5)
    history = history_of(transfer(1, 0), current, transfer(4, 6))
    assert compute_feature("f.out_count_10m", current, history) == 1


def test_events_before_a_rules_update_still_count() -> None:
    update = Event(
        session_id="S-1", seq=2, type=EventType.RULES_UPDATE, ts=at(1), received_at=at(1),
        rules={"version": "R-2", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
    )
    history = [entry(login(1, 0, success=False)), entry(update)]
    assert compute_feature("f.failed_logins_20m", transfer(3, 2), history) == 1


# ---------------------------------------------------------------------------
# Individual features
# ---------------------------------------------------------------------------

def test_failed_login_counts_only_failures_of_the_customer() -> None:
    history = history_of(
        login(1, 0, success=False),
        login(2, 1, success=True),
        login(3, 2, success=False, customer=OTHER_CUSTOMER),
        login(4, 3, success=False),
    )
    assert compute_feature("f.failed_logins_45m", transfer(5, 10), history) == 2
    assert compute_feature("f.failed_25m", transfer(5, 10), history) == 2
    assert compute_feature("f.failed_logins_20m", transfer(5, 22), history) == 1


def test_dev_fail_30m_is_keyed_on_device() -> None:
    history = history_of(
        login(1, 0, success=False, device_id="D-9", customer=OTHER_CUSTOMER),
        login(2, 1, success=False, device_id="D-1"),
    )
    assert compute_feature("f.dev_fail_30m", transfer(3, 2, device_id="D-9"), history) == 1


def test_dev_big_60m_counts_amounts_of_10000_or_more() -> None:
    history = history_of(transfer(1, 0, amount=9999), transfer(2, 1, amount=10000))
    assert compute_feature("f.dev_big_60m", transfer(3, 2), history) == 1


def test_small_card_10m_counts_amounts_of_100_or_less() -> None:
    history = history_of(card(1, 0, amount=100), card(2, 1, amount=101), card(3, 2, amount=5))
    assert compute_feature("f.small_card_10m", card(4, 3), history) == 2


def test_card_counts_and_max() -> None:
    history = history_of(card(1, 0, amount=50), card(2, 20, amount=900), card(3, 28, amount=10))
    current = card(4, 30, amount=1500)
    assert compute_feature("f.card_cnt_5m", current, history) == 1
    assert compute_feature("f.card_count_10m", current, history) == 2
    assert compute_feature("f.card_txn_15m", current, history) == 2
    assert compute_feature("f.card_30m", current, history) == 3
    assert compute_feature("f.card_max_30m", current, history) == 900
    assert compute_feature("f.card_max_120m", current, history) == 1500


def test_max_is_missing_when_nothing_counts() -> None:
    assert compute_feature("f.card_max_30m", card(1, 0), []) is None
    assert compute_feature("f.tr_max_60m", transfer(1, 0), []) is None
    assert compute_feature("f.cash_max_45m", cashout(1, 0), []) is None
    assert compute_feature("f.card_max_120m", card(1, 0, amount=40), []) == 40


def test_cashout_features() -> None:
    history = history_of(
        cashout(1, 0, amount=3000),
        cashout(2, 55, amount=1000),
        cashout(3, 56, account_id="A-2", customer=OTHER_CUSTOMER, amount=9000),
    )
    current = cashout(4, 60)
    assert compute_feature("f.cashouts_10m", current, history) == 1
    assert compute_feature("f.cash_count_60m", current, history) == 2
    assert compute_feature("f.cash_max_45m", current, history) == 1000


def test_cust_amt_60m_skips_logins_without_amount() -> None:
    history = history_of(login(1, 0, success=True), transfer(2, 1, amount=4000), card(3, 2, amount=999))
    assert compute_feature("f.cust_amt_60m", transfer(4, 3), history) == 4000


def test_out_new_sum_90m_sums_transfers_to_never_paid_payees() -> None:
    known = {"account_id": "X-2", "bank": "B", "name": "N", "first_seen": "2026-01-01"}
    history = history_of(
        transfer(1, 0, amount=1000),
        transfer(2, 1, amount=2000, counterparty=known),
        cashout(3, 2, amount=5000),
    )
    assert compute_feature("f.out_new_sum_90m", transfer(4, 3), history) == 1000


def test_out_counts_cover_all_four_outgoing_kinds() -> None:
    bill = make_event(4, EventType.BILL_PAY, 3, account_id="A-1", amount=10, biller_category="GAS")
    salary = make_event(5, EventType.SALARY_CREDIT, 4, account_id="A-1", amount=10, source="ACME")
    history = history_of(transfer(1, 0), card(2, 1), cashout(3, 2), bill, salary)
    current = transfer(6, 5)
    assert compute_feature("f.out_cnt_60m", current, history) == 4
    assert compute_feature("f.out_count_30m", current, history) == 4
    assert compute_feature("f.bills_20m", current, history) == 1
    assert compute_feature("f.mins_since_out", current, history) == 2


def test_distinct_senders_to_a_payee() -> None:
    history = history_of(
        transfer(1, 0, account_id="A-2", customer=OTHER_CUSTOMER),
        transfer(2, 1, account_id="A-2", customer=OTHER_CUSTOMER),
        transfer(3, 2, account_id="A-3", customer={**CUSTOMER, "id": "C-3"}),
    )
    current = transfer(4, 3)
    assert compute_feature("f.payers_60m", current, history) == 2
    assert compute_feature("f.senders_15m", current, history) == 3
    assert compute_feature("f.senders_to_cp_60m", current, history) == 3
    assert compute_feature("f.cp_senders_30m", current, history) == 3


def test_device_and_people_counts() -> None:
    history = history_of(
        login(1, 0, success=True, device_id="D-1"),
        login(2, 1, success=True, device_id="D-2"),
        login(3, 2, success=True, device_id="D-2"),
        login(4, 3, success=True, device_id="D-1", customer=OTHER_CUSTOMER),
    )
    current = transfer(5, 4, device_id="D-1")
    assert compute_feature("f.devices_60m", current, history) == 2
    assert compute_feature("f.dev_people_60m", current, history) == 2


def test_minutes_since_rounds_down_to_the_latest() -> None:
    swap1 = make_event(1, EventType.SIM_SWAP, 0)
    swap2 = make_event(2, EventType.SIM_SWAP, 10)
    history = history_of(swap1, swap2)
    assert compute_feature("f.mins_since_sim_swap", transfer(3, 25 + 59 / 60), history) == 15
    assert compute_feature("f.mins_since_sim_swap", transfer(3, 25, customer=OTHER_CUSTOMER), history) is None


def test_minutes_since_login_and_fail_filter_on_success() -> None:
    history = history_of(login(1, 0, success=False), login(2, 7, success=True))
    current = transfer(3, 10)
    assert compute_feature("f.mins_since_fail", current, history) == 10
    assert compute_feature("f.mins_since_login", current, history) == 3


def test_minutes_since_device_change_and_reset() -> None:
    change = make_event(1, EventType.DEVICE_CHANGE, 0, old_device_id="D-1", new_device_id="D-2")
    reset = make_event(2, EventType.PASSWORD_RESET, 4, device_id="D-2", method="CALL_CENTER")
    history = history_of(change, reset)
    current = transfer(3, 9)
    assert compute_feature("f.mins_since_device_change", current, history) == 9
    assert compute_feature("f.mins_since_reset", current, history) == 5


def test_last_memo_is_missing_when_the_latest_transfer_has_none() -> None:
    history = history_of(transfer(1, 0, memo="rent"), transfer(2, 1))
    assert compute_feature("f.last_memo", transfer(3, 2), history) is None


def test_last_memo_and_last_out_memo() -> None:
    history = history_of(transfer(1, 0, memo="rent"), cashout(2, 1, memo="cash nibo"))
    current = transfer(3, 2)
    assert compute_feature("f.last_memo", current, history) == "rent"
    assert compute_feature("f.last_out_memo", current, history) == "cash nibo"
    assert compute_feature("f.last_memo", transfer(1, 0), []) is None


def test_last_reset_method_and_new_device() -> None:
    reset = make_event(1, EventType.PASSWORD_RESET, 0, device_id="D-2", method="SMS_OTP")
    later_reset = make_event(2, EventType.PASSWORD_RESET, 1, device_id="D-2", method="CALL_CENTER")
    change = make_event(3, EventType.DEVICE_CHANGE, 2, old_device_id="D-1", new_device_id="D-2")
    history = history_of(reset, later_reset, change)
    current = transfer(4, 3)
    assert compute_feature("f.last_reset_method", current, history) == "CALL_CENTER"
    assert compute_feature("f.new_device", current, history) == "D-2"
    assert compute_feature("f.new_device", transfer(4, 3, customer=OTHER_CUSTOMER), history) is None


# ---------------------------------------------------------------------------
# Public aggregation helpers
# ---------------------------------------------------------------------------

def test_aggregation_helpers() -> None:
    history = history_of(
        cashout(1, 0, amount=100, agent_id="AG-1"),
        cashout(2, 1, amount=300, agent_id="AG-1"),
        cashout(3, 2, amount=200, agent_id="AG-2"),
    )
    current = cashout(4, 3, amount=50, agent_id="AG-3")
    types = frozenset({"MFS_CASHOUT"})
    assert count_events(history, current, types, "account_id", 10) == 3
    assert count_events(history, current, types, "account_id", 10, include_current=True) == 4
    assert sum_amounts(history, current, types, "account_id", 10) == 600
    assert max_amount(history, current, types, "account_id", 10) == 300
    assert count_distinct(history, current, types, "account_id", "agent_id", 10) == 2
    assert count_distinct(history, current, types, "account_id", "agent_id", 10, True) == 3
    assert minutes_since(history, current, types, "account_id") == 1
    assert latest_event_field(history, current, types, "account_id", "agent_id") == "AG-2"


def test_aggregation_helpers_with_nothing_matching() -> None:
    current = cashout(1, 0)
    types = frozenset({"MFS_CASHOUT"})
    assert count_events([], current, types, "account_id", 10) == 0
    assert sum_amounts([], current, types, "account_id", 10) == 0
    assert max_amount([], current, types, "account_id", 10) is None
    assert count_distinct([], current, types, "account_id", "agent_id", 10) == 0
    assert minutes_since([], current, types, "account_id") is None
    assert latest_event_field([], current, types, "account_id", "agent_id") is None


# ---------------------------------------------------------------------------
# compute_facts
# ---------------------------------------------------------------------------

def test_compute_facts_returns_every_requested_name(state: SessionState) -> None:
    required = frozenset(
        {"event.amount", "account.balance", "f.out_count_10m", "f.mins_since_sim_swap", "f.risk_score", "txn.risk"}
    )
    facts = compute_facts(transfer(2, 0), state, required)
    assert facts == {
        "account.balance": 50000,
        "event.amount": 1000,
        "f.mins_since_sim_swap": None,
        "f.out_count_10m": 0,
        "f.risk_score": None,
        "txn.risk": None,
    }


def test_compute_facts_does_not_mutate_state(state: SessionState) -> None:
    state.history = history_of(transfer(1, 0))
    before = state.model_dump()
    compute_facts(transfer(2, 1), state, frozenset(fx._FEATURES) | fx._BUILTIN_FACTS)
    assert state.model_dump() == before


def test_compute_facts_handles_every_keyword_on_every_event_type(state: SessionState) -> None:
    required = frozenset(fx._FEATURES) | fx._BUILTIN_FACTS
    events = [
        transfer(2, 0), card(2, 0), cashout(2, 0), login(2, 0, success=True),
        make_event(2, EventType.SIM_SWAP, 0),
        make_event(2, EventType.BILL_PAY, 0, account_id="A-1", amount=1, biller_category="GAS"),
    ]
    for event in events:
        facts = compute_facts(event, state, required)
        assert set(facts) == required


def test_night_0_facts_match_the_official_answer(night_0: dict[str, Any]) -> None:
    """Replay P-03 in seq order and compare seq 6's facts with the file."""
    deliveries = sorted(night_0["deliveries"], key=lambda d: d["event"]["seq"])
    s = SessionState(session_id="S-014", started=True)
    s.accounts["A-113"] = AccountState(account_id="A-113", customer_id="C-113", balance=80000)
    target = next(d for d in deliveries if d["event"]["type"] == "TRANSFER")
    s.history = [
        entry(Event(**d["event"]))
        for d in deliveries
        if d["event"]["seq"] < target["event"]["seq"]
    ]
    expected = target["body"]["facts"]
    facts = compute_facts(Event(**target["event"]), s, frozenset(expected))
    assert facts == expected
