"""Unit tests for app.engine.banking."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.constants import (
    ConditionKind,
    Decision,
    EventType,
    Operator,
    Rail,
    ReasonCode,
    Verdict,
)
from app.core.exceptions import UnknownAccountError
from app.core.models import (
    AccountConfig,
    AccountState,
    CompiledCondition,
    CompiledOutcome,
    CompiledRule,
    CompiledRuleset,
    Counterparty,
    Event,
    FactsMap,
    HistoryEntry,
    SessionConfig,
    SessionState,
)
import app.engine.banking as banking
from app.engine.banking import (
    apply_verdict,
    decide,
    freeze_account,
    step_hold_capacity,
)

DHAKA_TZ = timezone(timedelta(hours=6))


def _ts(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, 0, tzinfo=DHAKA_TZ)


def _make_state(
    balances: dict[str, int] | None = None,
    hold_capacity: int = 2,
    ruleset: CompiledRuleset | None = None,
) -> SessionState:
    balances = balances or {"A-100": 80000, "A-200": 10000}
    accounts = {
        acc_id: AccountState(
            account_id=acc_id,
            customer_id=f"C-{acc_id}",
            balance=bal,
        )
        for acc_id, bal in balances.items()
    }
    config = SessionConfig(
        night_start=_ts(22, 0),
        night_end=datetime(2026, 12, 11, 4, 0, 0, tzinfo=DHAKA_TZ),
        hold_capacity_per_hour=hold_capacity,
        accounts=[
            AccountConfig(account_id=acc_id, customer_id=f"C-{acc_id}", balance=bal)
            for acc_id, bal in balances.items()
        ],
    )
    return SessionState(
        session_id="S-1",
        config=config,
        ruleset=ruleset,
        accounts=accounts,
        started=True,
    )


def _make_transfer(
    seq: int = 2,
    account_id: str = "A-100",
    amount: int = 15000,
    rail: Rail = Rail.NPSB,
    counterparty_id: str = "X-771",
    hour: int = 23,
) -> Event:
    return Event(
        session_id="S-1",
        seq=seq,
        type=EventType.TRANSFER,
        ts=_ts(hour, 20),
        received_at=_ts(hour, 20),
        account_id=account_id,
        amount=amount,
        rail=rail,
        counterparty=Counterparty(account_id=counterparty_id),
    )


def _hold_ruleset() -> CompiledRuleset:
    return CompiledRuleset(
        version="R-1",
        default=CompiledOutcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
        rules=[
            CompiledRule(
                id="R-HOLD",
                priority=10,
                enabled=True,
                when=CompiledCondition(
                    kind=ConditionKind.LEAF,
                    fact="f.risk",
                    op=Operator.EQ,
                    value=True,
                ),
                then=CompiledOutcome(
                    decision=Decision.HOLD,
                    reason=ReasonCode.ACCOUNT_TAKEOVER,
                ),
                stop=False,
                required_facts=frozenset({"f.risk"}),
            )
        ],
        required_facts=frozenset({"f.risk"}),
    )


def _decline_freeze_ruleset(freeze: bool = True) -> CompiledRuleset:
    return CompiledRuleset(
        version="R-1",
        default=CompiledOutcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
        rules=[
            CompiledRule(
                id="R-DEC",
                priority=10,
                enabled=True,
                when=CompiledCondition(
                    kind=ConditionKind.LEAF,
                    fact="f.risk",
                    op=Operator.EQ,
                    value=True,
                ),
                then=CompiledOutcome(
                    decision=Decision.DECLINE,
                    reason=ReasonCode.ACCOUNT_TAKEOVER,
                    freeze=freeze,
                ),
                stop=True,
                required_facts=frozenset({"f.risk"}),
            )
        ],
        required_facts=frozenset({"f.risk"}),
    )


def test_money_in_credits_even_frozen_account() -> None:
    state = _make_state({"A-100": 5000})
    freeze_account(state, "A-100")

    salary = Event(
        session_id="S-1",
        seq=2,
        type=EventType.SALARY_CREDIT,
        ts=_ts(22, 30),
        received_at=_ts(22, 30),
        account_id="A-100",
        amount=25000,
    )
    res = decide(salary, state)
    assert res.status_code == 200
    assert res.body["decision"] == "APPROVE"
    assert res.body["reason_codes"] == ["NONE"]
    assert res.body["balance_after"] == 30000
    assert state.accounts["A-100"].balance == 30000


def test_frozen_account_and_insufficient_funds() -> None:
    state = _make_state({"A-100": 5000})
    ev_too_much = _make_transfer(seq=2, amount=6000)
    res_funds = decide(ev_too_much, state)
    assert res_funds.body["decision"] == "DECLINE"
    assert res_funds.body["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert res_funds.body["balance_after"] == 5000

    freeze_account(state, "A-100")
    ev_frozen = _make_transfer(seq=3, amount=1000)
    res_frozen = decide(ev_frozen, state)
    assert res_frozen.body["decision"] == "DECLINE"
    assert res_frozen.body["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert res_frozen.body["balance_after"] == 5000


def test_unknown_account_raises() -> None:
    state = _make_state({"A-100": 50000})
    with pytest.raises(UnknownAccountError):
        decide(_make_transfer(account_id="A-999"), state)

    with pytest.raises(UnknownAccountError):
        decide(
            _make_transfer(rail=Rail.INTERNAL, counterparty_id="A-999"),
            state,
        )


def test_hold_capacity_and_verdicts(monkeypatch: pytest.MonkeyPatch) -> None:
    ruleset = _hold_ruleset()
    ruleset.rules.append(
        ruleset.rules[0].model_copy(
            update={
                "id": "R-APPROVE",
                "priority": 1,
                "then": CompiledOutcome(decision=Decision.APPROVE),
            }
        )
    )
    state = _make_state({"A-100": 80000, "A-200": 10000}, hold_capacity=1, ruleset=ruleset)

    def fake_compute_facts(event: Event, s: SessionState, req: frozenset[str]) -> FactsMap:
        return {"f.risk": True, "event.amount": event.amount}

    monkeypatch.setattr(banking, "compute_facts", fake_compute_facts)

    # First HOLD in hour 23 succeeds and reserves balance
    ev1 = _make_transfer(seq=2, amount=15000, rail=Rail.INTERNAL, counterparty_id="A-200", hour=23)
    res1 = decide(ev1, state)
    assert res1.body["decision"] == "HOLD"
    assert res1.body["reason_codes"] == ["NONE", "ACCOUNT_TAKEOVER"]
    assert res1.body["matched_rules"] == ["R-APPROVE", "R-HOLD"]
    assert res1.body["balance_after"] == 65000
    assert res1.body["facts"] == {"f.risk": True}
    # Receiver not credited yet while held
    assert state.accounts["A-200"].balance == 10000
    assert state.hold_capacity_used[23] == 1

    # Second HOLD in hour 23 exceeds capacity -> APPROVE with HOLD_CAPACITY_EXCEEDED
    ev2 = _make_transfer(seq=3, amount=5000, rail=Rail.INTERNAL, counterparty_id="A-200", hour=23)
    res2 = decide(ev2, state)
    assert res2.body["decision"] == "APPROVE"
    assert res2.body["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert res2.body["matched_rules"] == ["R-APPROVE", "R-HOLD"]
    assert res2.body["actions"] == []
    assert res2.body["balance_after"] == 60000
    assert state.accounts["A-200"].balance == 15000

    # LEGIT verdict on ev1 captures hold and credits A-200
    verdict_legit = Event(
        session_id="S-1",
        seq=4,
        type=EventType.ANALYST_VERDICT,
        ts=_ts(23, 30),
        received_at=_ts(23, 30),
        ref_seq=2,
        verdict=Verdict.LEGIT,
    )
    ack = apply_verdict(verdict_legit, state)
    assert ack.body == {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }
    assert state.accounts["A-200"].balance == 30000
    assert state.accounts["A-100"].balance == 60000
    # Capacity never comes back in hour 23
    assert state.hold_capacity_used[23] == 1


def test_fraud_verdict_releases_hold_and_marks_counterparty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _make_state({"A-100": 80000, "A-200": 10000}, hold_capacity=2, ruleset=_hold_ruleset())
    monkeypatch.setattr(
        banking,
        "compute_facts",
        lambda e, s, r: {"f.risk": True},
    )

    ev = _make_transfer(seq=2, amount=20000, counterparty_id="X-999")
    decide(ev, state)
    assert state.accounts["A-100"].balance == 60000

    state.history.append(
        HistoryEntry(
            seq=2,
            type=EventType.TRANSFER,
            ts=ev.ts,
            received_at=ev.received_at,
            account_id="A-100",
            amount=20000,
            counterparty_account_id="X-999",
            decision=Decision.HOLD,
            reason_codes=[ReasonCode.ACCOUNT_TAKEOVER],
        )
    )

    verdict_fraud = Event(
        session_id="S-1",
        seq=3,
        type=EventType.ANALYST_VERDICT,
        ts=_ts(23, 40),
        received_at=_ts(23, 40),
        ref_seq=2,
        verdict=Verdict.FRAUD,
    )
    apply_verdict(verdict_fraud, state)
    assert state.accounts["A-100"].balance == 80000
    assert "X-999" in state.confirmed_fraud_counterparties


def test_later_matched_decline_can_freeze_account(monkeypatch: pytest.MonkeyPatch) -> None:
    ruleset = _decline_freeze_ruleset()
    ruleset.rules.append(
        ruleset.rules[0].model_copy(
            update={
                "id": "R-EARLY",
                "priority": 1,
                "stop": False,
                "then": CompiledOutcome(decision=Decision.DECLINE, reason=ReasonCode.MULE_ACTIVITY),
            }
        )
    )
    state = _make_state({"A-100": 80000}, ruleset=ruleset)
    monkeypatch.setattr(banking, "compute_facts", lambda e, s, r: {"f.risk": True})

    res = decide(_make_transfer(seq=2, amount=10000), state)
    assert res.body["decision"] == "DECLINE"
    assert res.body["matched_rules"] == ["R-EARLY", "R-DEC"]
    assert res.body["actions"] == [{"type": "FREEZE", "account_id": "A-100"}]
    assert res.body["balance_after"] == 80000
    assert state.is_frozen("A-100") is True

    # Next money-out event is declined at Step 2 without calling rules
    res2 = decide(_make_transfer(seq=3, amount=100), state)
    assert res2.body["decision"] == "DECLINE"
    assert res2.body["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert res2.body["matched_rules"] == []


def test_step_hold_capacity_non_hold_unchanged() -> None:
    state = _make_state(hold_capacity=0)
    ev = _make_transfer(seq=2)
    assert step_hold_capacity(ev, state, "APPROVE", ["NONE"]) == ("APPROVE", ["NONE"])
    assert step_hold_capacity(ev, state, "HOLD", ["ACCOUNT_TAKEOVER"]) == (
        "APPROVE",
        ["HOLD_CAPACITY_EXCEEDED"],
    )
