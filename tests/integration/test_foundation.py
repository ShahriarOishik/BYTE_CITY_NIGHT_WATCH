"""Foundation tests for the shared contract.

Owned by the team leader. These tests protect the things all four modules
depend on: the constants, the models, the exceptions and the health
endpoint. If one of these fails, every module is affected.

They are deliberately cheap: no network, no clock, no sleep.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.constants import (
    ERROR_STATUS_CODES,
    MONEY_EVENT_TYPES,
    MONEY_IN_EVENT_TYPES,
    MONEY_OUT_EVENT_TYPES,
    ErrorCode,
    EventType,
    Operator,
    ReasonCode,
    Decision,
)
from app.core.exceptions import (
    CompilationFailedError,
    MalformedJsonError,
    NightWatchError,
    StaleSeqError,
    UnknownSessionError,
)
from app.core.models import (
    CompiledCondition,
    CompiledOutcome,
    CompiledRule,
    CompiledRuleset,
    Event,
    HTTPResult,
    SessionState,
)
from app.main import app

client = TestClient(app)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

def test_every_event_type_is_covered() -> None:
    """All fifteen official event types exist."""
    assert len(list(EventType)) == 15
    assert EventType.SESSION_START == "SESSION_START"
    assert EventType.ANALYST_VERDICT == "ANALYST_VERDICT"


def test_money_event_types_partition_correctly() -> None:
    """Money-in and money-out are disjoint and together make the money set."""
    assert MONEY_OUT_EVENT_TYPES & MONEY_IN_EVENT_TYPES == frozenset()
    assert MONEY_OUT_EVENT_TYPES | MONEY_IN_EVENT_TYPES == MONEY_EVENT_TYPES
    assert MONEY_OUT_EVENT_TYPES == {
        EventType.TRANSFER,
        EventType.MFS_CASHOUT,
        EventType.CARD_TXN,
        EventType.BILL_PAY,
    }
    assert MONEY_IN_EVENT_TYPES == {
        EventType.SALARY_CREDIT,
        EventType.REMITTANCE_IN,
    }


def test_reason_codes_split_into_fraud_and_system() -> None:
    """The fraud families and the system codes never overlap."""
    fraud = {
        ReasonCode.ACCOUNT_TAKEOVER,
        ReasonCode.MULE_ACTIVITY,
        ReasonCode.SOCIAL_ENGINEERING_SCAM,
        ReasonCode.CARD_TESTING,
        ReasonCode.DORMANT_REACTIVATION,
    }
    system = {
        ReasonCode.ACCOUNT_FROZEN,
        ReasonCode.INSUFFICIENT_FUNDS,
        ReasonCode.HOLD_CAPACITY_EXCEEDED,
    }
    assert fraud & system == frozenset()
    assert ReasonCode.NONE not in fraud
    assert ReasonCode.NONE not in system


def test_every_operator_is_defined() -> None:
    """All ten operators of Rule Language 1.4 exist."""
    assert {op.value for op in Operator} == {
        "eq", "neq", "gt", "gte", "lt", "lte",
        "in", "not_in", "contains_any", "is_missing",
    }


def test_error_status_codes_are_the_official_ones() -> None:
    """Each error code maps to its official HTTP status."""
    assert ERROR_STATUS_CODES[ErrorCode.MALFORMED_JSON] == 400
    assert ERROR_STATUS_CODES[ErrorCode.MISSING_FIELD] == 400
    assert ERROR_STATUS_CODES[ErrorCode.INVALID_FIELD] == 400
    assert ERROR_STATUS_CODES[ErrorCode.UNKNOWN_TYPE] == 400
    assert ERROR_STATUS_CODES[ErrorCode.UNKNOWN_SESSION] == 400
    assert ERROR_STATUS_CODES[ErrorCode.UNKNOWN_ACCOUNT] == 400
    assert ERROR_STATUS_CODES[ErrorCode.PAYLOAD_MISMATCH] == 409
    assert ERROR_STATUS_CODES[ErrorCode.STALE_SEQ] == 409
    assert ERROR_STATUS_CODES[ErrorCode.COMPILATION_FAILED] == 422


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

def test_event_ignores_unknown_fields() -> None:
    """Problem Statement 7.2: unlisted fields may appear and must be ignored."""
    event = Event(
        session_id="S-014",
        seq=1,
        type=EventType.LOGIN,
        ts="2026-12-10T22:30:00+06:00",
        received_at="2026-12-10T22:30:00+06:00",
        something_the_desk_invented=42,
    )
    assert event.session_id == "S-014"
    assert event.seq == 1


def test_event_fields_absent_are_none() -> None:
    """A field the event does not carry is missing, not an error."""
    event = Event(
        session_id="S-014",
        seq=2,
        type=EventType.LOGIN,
        ts="2026-12-10T22:30:00+06:00",
        received_at="2026-12-10T22:30:00+06:00",
    )
    assert event.amount is None
    assert event.customer is None
    assert event.counterparty is None


def test_session_state_starts_empty() -> None:
    """A fresh session has the whole state the specifications require."""
    state = SessionState(session_id="S-014")
    assert state.expected_seq == 1
    assert state.last_seq == 0
    assert state.accounts == {}
    assert state.holds == {}
    assert state.frozen_accounts == set()
    assert state.hold_capacity_used == {}
    assert state.confirmed_fraud_counterparties == set()
    assert state.pending_events == {}
    assert state.cached_responses == {}
    assert state.history == []
    assert state.ruleset is None
    assert state.started is False
    assert state.ended is False


def test_compiled_condition_has_the_four_shapes() -> None:
    """A condition is a leaf, an all, an any or a not."""
    leaf = CompiledCondition(
        kind="leaf", fact="event.amount", op=Operator.GTE, value=50000
    )
    assert leaf.is_leaf
    group = CompiledCondition(kind="all", children=[leaf])
    assert not group.is_leaf
    assert group.children == [leaf]


def test_enabled_rules_are_in_evaluation_order() -> None:
    """Lower priority first; ties broken by id ascending; disabled skipped."""
    ruleset = CompiledRuleset(
        version="R-1",
        default=CompiledOutcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
        rules=[
            CompiledRule(
                id="R-B",
                priority=20,
                enabled=True,
                when=CompiledCondition(kind="leaf", fact="event.amount", op=Operator.EQ, value=1),
                then=CompiledOutcome(decision=Decision.HOLD),
                stop=False,
            ),
            CompiledRule(
                id="R-A",
                priority=20,
                enabled=True,
                when=CompiledCondition(kind="leaf", fact="event.amount", op=Operator.EQ, value=1),
                then=CompiledOutcome(decision=Decision.HOLD),
                stop=False,
            ),
            CompiledRule(
                id="R-C",
                priority=5,
                enabled=False,
                when=CompiledCondition(kind="leaf", fact="event.amount", op=Operator.EQ, value=1),
                then=CompiledOutcome(decision=Decision.DECLINE),
                stop=True,
            ),
        ],
    )
    assert [r.id for r in ruleset.enabled_rules()] == ["R-A", "R-B"]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

def test_exceptions_carry_their_error_code() -> None:
    """The gateway can serialise an exception without a second mapping."""
    assert MalformedJsonError().error_code == ErrorCode.MALFORMED_JSON
    assert UnknownSessionError().error_code == ErrorCode.UNKNOWN_SESSION
    assert StaleSeqError().error_code == ErrorCode.STALE_SEQ
    assert CompilationFailedError().error_code == ErrorCode.COMPILATION_FAILED


def test_http_result_builds_the_official_error_body() -> None:
    """An error result is ``{"error": "<CODE>"}`` with the official status."""
    result = HTTPResult.error(ErrorCode.COMPILATION_FAILED)
    assert result.status_code == 422
    assert result.body == {"error": "COMPILATION_FAILED"}
    assert result.is_error is True

    ok = HTTPResult.ok({"decision": "ACK"})
    assert ok.status_code == 200
    assert ok.is_error is False


def test_every_nightwatch_error_is_a_nightwatch_error() -> None:
    """The hierarchy is intact."""
    assert issubclass(MalformedJsonError, NightWatchError)
    assert issubclass(CompilationFailedError, NightWatchError)


# ---------------------------------------------------------------------------
# The health endpoint
# ---------------------------------------------------------------------------

def test_health_returns_ok() -> None:
    """GET /health answers 200 with exactly ``{"status": "ok"}``."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_decide_never_leaks_a_server_error() -> None:
    """No grader-producible condition may answer with a 500."""
    for payload in (
        b"{not json",
        b"[]",
        b"null",
    ):
        response = client.post("/decide", content=payload)
        assert response.status_code < 500, response.status_code
        assert "error" in response.json()


def test_decide_rejects_a_non_object_body() -> None:
    """A body that is not a JSON object is malformed JSON."""
    response = client.post("/decide", json=["a", "list"])
    assert response.status_code == 400
    assert response.json() == {"error": "MALFORMED_JSON"}


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

def test_compiled_ruleset_fixture_builds(compiled_ruleset_r2: CompiledRuleset) -> None:
    """The reference compilation of R-2 (Rule Language 1.7) is a valid model."""
    first, second = compiled_ruleset_r2.enabled_rules()
    assert (first.id, second.id) == ("R-ATO-02", "R-ATO-03")
    assert first.when.kind == "all"
    assert [c.kind for c in first.when.children] == ["leaf", "leaf", "any"]
    assert first.when.children[2].children[0].fact == "event.amount"
    assert first.required_facts == {
        "f.mins_since_sim_swap",
        "counterparty.is_new",
        "event.amount",
        "f.out_count_10m",
    }
    assert second.required_facts == {"f.failed_logins_45m", "f.mins_since_sim_swap"}
    assert compiled_ruleset_r2.required_facts == first.required_facts | second.required_facts
