"""Shared pytest fixtures for Night Watch.

These fixtures are the common vocabulary of the test suite. They are
**read-only helpers**: they build the objects the official documents define,
so that a test can say what it is about instead of repeating the setup.

Owned by the team leader. A module may add its own fixtures in its own
directory; it must not change the ones here without approval.

The fixtures come straight from the official documents -- in particular from
``docs/specifications/Night_Watch_Night_0.json``, night P-03. That night is
a **practice** night, not the test set: it is used here as a fixture, never
as a set of hardcoded answers.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app.core.models import (
    AccountState,
    CompiledCondition,
    CompiledOutcome,
    CompiledRule,
    CompiledRuleset,
    Event,
    RawRuleset,
    SessionState,
)
from app.core.constants import Decision, EventType, Operator, ReasonCode

#: Where the official documents live.
SPEC_DIR = Path(__file__).resolve().parent.parent / "docs" / "specifications"


def condition(spec: dict[str, Any]) -> CompiledCondition:
    """Build a :class:`CompiledCondition` from Rule Language 1.1 notation.

    ``{"fact": f, "op": o, "value": v}`` is a leaf; ``{"all": [...]}``,
    ``{"any": [...]}`` and ``{"not": c}`` are groups, nested to any depth.
    """
    if "all" in spec:
        return CompiledCondition(kind="all", children=[condition(c) for c in spec["all"]])
    if "any" in spec:
        return CompiledCondition(kind="any", children=[condition(c) for c in spec["any"]])
    if "not" in spec:
        return CompiledCondition(kind="not", children=[condition(spec["not"])])
    return CompiledCondition(
        kind="leaf", fact=spec["fact"], op=spec["op"], value=spec.get("value")
    )


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def ts() -> datetime:
    """A representative timestamp in Bangladesh Standard Time."""
    return datetime.fromisoformat("2026-12-10T22:30:00+06:00")


# ---------------------------------------------------------------------------
# Session fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def session_config() -> dict[str, Any]:
    """The ``config`` block of Night 0's ``SESSION_START``.

    One account, ``A-113``, with an opening balance of 80000 Taka and a
    customer ``C-113``.
    """
    return {
        "night_start": "2026-12-10T22:30:00+06:00",
        "night_end": "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": 5,
        "gap_timeout_ms": 1500,
        "accounts": [
            {"account_id": "A-113", "customer_id": "C-113", "balance": 80000},
        ],
        "rules": {
            "version": "R-1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-ATO-02",
                    "priority": 10,
                    "enabled": True,
                    "text": (
                        "If the customer's SIM was swapped 60 minutes ago or less, "
                        "and it's a transfer to a payee they have never paid before, "
                        "and on top of both of those either the amount is 50000 Taka "
                        "or more or the account has already sent 1 or more outgoing "
                        "payments (transfers, MFS cash-outs, card payments or bill "
                        "payments) in the 10 minutes before this one, then decline it "
                        "as an account takeover, freeze the account, and don't check "
                        "any further rules."
                    ),
                },
            ],
        },
    }


@pytest.fixture
def customer_block() -> dict[str, Any]:
    """The customer block of Night 0."""
    return {
        "id": "C-113",
        "segment": "SALARIED",
        "age_band": "26-35",
        "avg_monthly_out": 30000,
        "home_geo": "Rajshahi",
        "account_age_days": 1460,
        "last_active_days": 1,
    }


@pytest.fixture
def session_state(session_config: dict[str, Any]) -> SessionState:
    """An empty session for ``S-014``, with the config but no history."""
    state = SessionState(session_id="S-014")
    state.config = session_config  # type: ignore[assignment]
    state.started = True
    for account in session_config["accounts"]:
        state.accounts[account["account_id"]] = AccountState(
            account_id=account["account_id"],
            customer_id=account["customer_id"],
            balance=account["balance"],
        )
    return state


# ---------------------------------------------------------------------------
# Event fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def session_start_event(session_config: dict[str, Any]) -> Event:
    """Night 0's ``SESSION_START`` event."""
    return Event(
        session_id="S-014",
        seq=1,
        type=EventType.SESSION_START,
        ts="2026-12-10T22:30:00+06:00",
        received_at="2026-12-10T22:30:00+06:00",
        config=session_config,
    )


@pytest.fixture
def transfer_event(customer_block: dict[str, Any]) -> Event:
    """Night 0's ``TRANSFER`` event: 15000 Taka to a never-paid payee."""
    return Event(
        session_id="S-014",
        seq=6,
        type=EventType.TRANSFER,
        ts="2026-12-10T23:20:00+06:00",
        received_at="2026-12-10T23:20:03+06:00",
        customer=customer_block,
        account_id="A-113",
        rail="NPSB",
        device_id="D-ff02",
        geo="Dhaka",
        amount=15000,
        counterparty={
            "account_id": "X-771",
            "bank": "Eastern Bank",
            "name": "Rakib Traders",
            "first_seen": None,
        },
        memo="invest bonus",
    )


@pytest.fixture
def sim_swap_event(customer_block: dict[str, Any]) -> Event:
    """Night 0's ``SIM_SWAP`` event."""
    return Event(
        session_id="S-014",
        seq=4,
        type=EventType.SIM_SWAP,
        ts="2026-12-10T23:05:00+06:00",
        received_at="2026-12-10T23:05:04+06:00",
        customer=customer_block,
    )


@pytest.fixture
def login_event(customer_block: dict[str, Any]) -> Event:
    """Night 0's first ``LOGIN`` event: a failed login."""
    return Event(
        session_id="S-014",
        seq=2,
        type=EventType.LOGIN,
        ts="2026-12-10T22:40:00+06:00",
        received_at="2026-12-10T22:40:02+06:00",
        customer=customer_block,
        device_id="D-ff02",
        geo="Dhaka",
        success=False,
    )


# ---------------------------------------------------------------------------
# Ruleset fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def raw_ruleset_r2() -> RawRuleset:
    """Night 0's ``R-2`` ruleset, as it arrives on the wire.

    Two rules: ``R-ATO-02`` (priority 10, stops) and ``R-ATO-03``
    (priority 20, keeps checking).
    """
    return RawRuleset(
        version="R-2",
        default={"decision": "APPROVE", "reason": "NONE"},
        rules=[
            {
                "id": "R-ATO-02",
                "priority": 10,
                "enabled": True,
                "text": (
                    "Decline it as an account takeover and freeze the account when "
                    "three things come together: the customer's latest SIM swap was "
                    "60 minutes ago or less, it's a transfer to a payee this customer "
                    "has never paid before, and either the amount is at least 50000 "
                    "Taka or this account already made at least 1 outgoing payment (a "
                    "transfer, MFS cash-out, card payment or bill payment) in the 10 "
                    "minutes before this one. Once that matches, don't check any "
                    "further rules."
                ),
            },
            {
                "id": "R-ATO-03",
                "priority": 20,
                "enabled": True,
                "text": (
                    "If the customer has failed to log in 2 or more times in the 45 "
                    "minutes before this event, and their SIM was swapped 60 minutes "
                    "ago or less, hold it for the analysts as an account takeover, "
                    "and keep checking the rest."
                ),
            },
        ],
    )


@pytest.fixture
def compiled_ruleset_r2() -> CompiledRuleset:
    """The ``R-2`` ruleset already compiled, as Rule Language 1.7 shows it.

    This is the reference compilation from the official document, used to
    test the compiler and as a fixture for the engine.
    """
    return CompiledRuleset(
        version="R-2",
        default=CompiledOutcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
        rules=[
            CompiledRule(
                id="R-ATO-02",
                priority=10,
                enabled=True,
                when=condition({
                    "all": [
                        {
                            "fact": "f.mins_since_sim_swap",
                            "op": Operator.LTE,
                            "value": 60,
                        },
                        {
                            "fact": "counterparty.is_new",
                            "op": Operator.EQ,
                            "value": True,
                        },
                        {
                            "any": [
                                {
                                    "fact": "event.amount",
                                    "op": Operator.GTE,
                                    "value": 50000,
                                },
                                {
                                    "fact": "f.out_count_10m",
                                    "op": Operator.GTE,
                                    "value": 1,
                                },
                            ],
                        },
                    ],
                }),
                then=CompiledOutcome(
                    decision=Decision.DECLINE,
                    reason=ReasonCode.ACCOUNT_TAKEOVER,
                    freeze=True,
                ),
                stop=True,
                required_facts=frozenset(
                    {
                        "f.mins_since_sim_swap",
                        "counterparty.is_new",
                        "event.amount",
                        "f.out_count_10m",
                    }
                ),
            ),
            CompiledRule(
                id="R-ATO-03",
                priority=20,
                enabled=True,
                when=condition({
                    "all": [
                        {
                            "fact": "f.failed_logins_45m",
                            "op": Operator.GTE,
                            "value": 2,
                        },
                        {
                            "fact": "f.mins_since_sim_swap",
                            "op": Operator.LTE,
                            "value": 60,
                        },
                    ],
                }),
                then=CompiledOutcome(
                    decision=Decision.HOLD,
                    reason=ReasonCode.ACCOUNT_TAKEOVER,
                ),
                stop=False,
                required_facts=frozenset({"f.failed_logins_45m", "f.mins_since_sim_swap"}),
            ),
        ],
        required_facts=frozenset(
            {
                "f.mins_since_sim_swap",
                "counterparty.is_new",
                "event.amount",
                "f.out_count_10m",
                "f.failed_logins_45m",
            }
        ),
    )


# ---------------------------------------------------------------------------
# The practice night
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def night_0() -> dict[str, Any]:
    """The practice night P-03, as released by the organisers.

    Every delivery with its expected status and body. Useful as an
    integration fixture; **never** as a source of hardcoded answers.
    """
    path = SPEC_DIR / "Night_Watch_Night_0.json"
    if not path.exists():  # pragma: no cover - the file ships with the repo
        pytest.skip(f"{path} is not available")
    return json.loads(path.read_text())
