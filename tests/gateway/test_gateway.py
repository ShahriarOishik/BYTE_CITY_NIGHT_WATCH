"""Exercise the HTTP gateway using the shared compiler and banking interfaces."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Event as ThreadEvent
from typing import Any
from unittest.mock import Mock

import pytest
from httpx import ASGITransport, AsyncClient, Response

from app.core import contracts
from app.core.exceptions import CompilationFailedError, MissingFieldError
from app.core.models import CompiledOutcome, CompiledRuleset, Event, HTTPResult, RawRuleset, SessionState
from app.gateway import service
from app.gateway.routes import parse_event, validate_event
from app.main import app

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
CUSTOMER = {
    "id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10,
    "last_active_days": 0, "avg_monthly_out": 0, "home_geo": "Dhaka",
}
NIGHT_START = datetime(2026, 12, 10, 22, tzinfo=timezone(timedelta(hours=6)))
REDELIVERY_TIME = (NIGHT_START + timedelta(minutes=10)).isoformat()


def rules(version: str = "R-1", **default: str) -> dict[str, Any]:
    return {"version": version, "default": default or {"decision": "APPROVE", "reason": "NONE"},
            "rules": []}


def event(seq: int, kind: str, session: str = "S-1", **fields: Any) -> dict[str, Any]:
    ts = (NIGHT_START + timedelta(seconds=seq)).isoformat()
    return {"session_id": session, "seq": seq, "type": kind, "ts": ts, "received_at": ts, **fields}


def start(session: str = "S-1", raw: dict | None = None, gap: int = 1500) -> dict[str, Any]:
    return event(1, "SESSION_START", session, config={
        "night_start": NIGHT_START.isoformat(),
        "night_end": (NIGHT_START + timedelta(hours=6)).isoformat(),
        "hold_capacity_per_hour": 0, "gap_timeout_ms": gap,
        "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 100}],
        "rules": raw or rules(),
    })


def transfer(seq: int, session: str = "S-1", **fields: Any) -> dict[str, Any]:
    return event(seq, "TRANSFER", session, **({
        "customer": CUSTOMER.copy(), "account_id": "A-1", "amount": 5, "rail": "NPSB",
        "device_id": "D-1", "geo": "Dhaka",
        "counterparty": {"account_id": "X-1", "bank": "Bank", "name": "Payee", "first_seen": None},
    } | fields))


def assert_error(response: Response, code: str, status: int = 400) -> None:
    assert (response.status_code, response.json()) == (status, {"error": code})


@pytest.fixture(autouse=True)
def dependencies(monkeypatch: pytest.MonkeyPatch) -> dict[str, Mock]:
    monkeypatch.setattr(service, "_SESSIONS", {})
    monkeypatch.setattr(service, "_RUNTIMES", {})

    def compile_ruleset(raw: RawRuleset) -> CompiledRuleset:
        if raw.version == "fails":
            raise CompilationFailedError()
        return CompiledRuleset(version=raw.version, default=CompiledOutcome(**raw.default.model_dump()))

    def decide(request: Event, state: SessionState) -> HTTPResult:
        assert state.history[-1].seq < request.seq
        assert state.ruleset is not None
        account = state.accounts[request.account_id]
        outcome = state.ruleset.default
        if account.balance < request.amount:
            decision, reason = "DECLINE", "INSUFFICIENT_FUNDS"
        else:
            decision, reason = outcome.decision, outcome.reason
            if decision == "APPROVE":
                account.balance -= request.amount
        return HTTPResult.ok({
            "decision": decision, "reason_codes": [reason], "matched_rules": [], "actions": [],
            "balance_after": account.balance, "facts": {"event.amount": request.amount},
            "explanation": "Stub decision",
        })

    mocks = {
        "compile_ruleset": Mock(side_effect=compile_ruleset),
        "decide": Mock(side_effect=decide),
        "apply_verdict": Mock(return_value=HTTPResult.ok(ACK)),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(contracts, name, mock)
    return mocks


@pytest.fixture
async def client() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as session:
        yield session


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


@pytest.mark.parametrize("payload", [b"{", b"[]", b"null", b'{"extra":NaN}', b'"\xff"'])
async def test_malformed_json(client: AsyncClient, payload: bytes) -> None:
    assert_error(await client.post("/decide", content=payload), "MALFORMED_JSON")
    assert not service._SESSIONS


@pytest.mark.parametrize(("patch", "code"), [
    ({"type": None}, "MISSING_FIELD"),
    ({"type": 3}, "INVALID_FIELD"),
    ({"type": "LOGINN"}, "UNKNOWN_TYPE"),
    ({"seq": True}, "INVALID_FIELD"),
    ({"seq": 0}, "INVALID_FIELD"),
    ({"seq": "2"}, "INVALID_FIELD"),
    ({"seq": 1}, "INVALID_FIELD"),
    ({"ts": "2026-12-10T22:00:00Z"}, "INVALID_FIELD"),
    ({"ts": "2026-12-10T22:00:00.0+06:00"}, "INVALID_FIELD"),
    ({"ts": "2026-02-30T22:00:00+06:00"}, "INVALID_FIELD"),
    ({"received_at": NIGHT_START.isoformat()}, "INVALID_FIELD"),
    ({"amount": 5.0}, "INVALID_FIELD"),
    ({"amount": 0}, "INVALID_FIELD"),
    ({"amount": "5"}, "INVALID_FIELD"),
    ({"amount": False}, "INVALID_FIELD"),
    ({"rail": "WIRE"}, "INVALID_FIELD"),
    ({"memo": 17}, "INVALID_FIELD"),
    ({"counterparty": {"account_id": "X-1", "bank": "Bank", "name": "Payee"}}, "MISSING_FIELD"),
    ({"counterparty": {"account_id": "X-1", "bank": "Bank", "name": "Payee", "first_seen": 0}},
     "INVALID_FIELD"),
    ({"customer": CUSTOMER | {"segment": "UNKNOWN"}}, "INVALID_FIELD"),
    ({"customer": CUSTOMER | {"avg_monthly_out": None}}, "MISSING_FIELD"),
    ({"customer": CUSTOMER | {"age_band": 35}}, "INVALID_FIELD"),
])
async def test_field_errors(client: AsyncClient, patch: dict, code: str) -> None:
    assert_error(await client.post("/decide", json=transfer(2) | patch), code)
    assert service.get_state("S-1") is None


def test_constructed_event_must_retain_required_nullable_key() -> None:
    request = transfer(2)
    request["counterparty"].pop("first_seen")
    parsed_by_model = Event.model_validate(request)
    with pytest.raises(MissingFieldError):
        validate_event(parsed_by_model)


@pytest.mark.parametrize(("kind", "fields"), [
    ("LOGIN", {"device_id": "D-1", "geo": "Dhaka"}),
    ("DEVICE_CHANGE", {"old_device_id": "D-1"}),
    ("PASSWORD_RESET", {"device_id": "D-1"}),
    ("BENEFICIARY_ADD", {}),
    ("MFS_CASHOUT", {"account_id": "A-1", "amount": 1, "geo": "Dhaka"}),
    ("CARD_TXN", {"account_id": "A-1", "amount": 1, "card_id": "CD", "entry_mode": "POS"}),
    ("BILL_PAY", {"account_id": "A-1", "amount": 1}),
    ("SALARY_CREDIT", {"account_id": "A-1", "amount": 1}),
    ("REMITTANCE_IN", {"account_id": "A-1", "amount": 1}),
    ("ANALYST_VERDICT", {"ref_seq": 1}),
    ("RULES_UPDATE", {}),
])
async def test_required_type_specific_fields(client: AsyncClient, kind: str, fields: dict) -> None:
    assert_error(await client.post("/decide", json=event(2, kind, customer=CUSTOMER, **fields)),
                 "MISSING_FIELD")


@pytest.mark.parametrize("field", ["accounts", "gap_timeout_ms", "rules", "hold_capacity_per_hour"])
async def test_bad_start_leaves_no_session(client: AsyncClient, field: str) -> None:
    request = start()
    del request["config"][field]
    assert_error(await client.post("/decide", json=request), "MISSING_FIELD")
    assert service.get_state("S-1") is None


async def test_unknown_session(client: AsyncClient) -> None:
    assert_error(await client.post("/decide", json=transfer(2)), "UNKNOWN_SESSION")
    assert service.get_state("S-1") is None


async def test_initialization_and_sequential_money(client: AsyncClient) -> None:
    assert (await client.post("/decide", json=start())).json() == ACK
    state = service.get_state("S-1")
    assert state.started and state.accounts["A-1"].balance == 100
    assert state.ruleset_version == "R-1"
    assert [item.seq for item in state.history] == [1]
    for seq, balance in [(2, 95), (3, 90)]:
        response = await client.post("/decide", json=transfer(seq))
        assert response.status_code == 200
        assert response.json()["balance_after"] == balance
        assert response.json()["facts"] == {}
    assert [item.seq for item in state.history] == [1, 2, 3]


async def test_invalid_or_unknown_account_does_not_consume_sequence(client: AsyncClient) -> None:
    await client.post("/decide", json=start())
    valid = transfer(2)
    state = service.get_state("S-1")
    for bad, code in [
        (valid | {"account_id": "A-2"}, "UNKNOWN_ACCOUNT"),
        (valid | {"rail": "INTERNAL"}, "UNKNOWN_ACCOUNT"),
        (valid | {"customer": CUSTOMER | {"id": "C-2"}}, "INVALID_FIELD"),
        (valid | {"amount": 0}, "INVALID_FIELD"),
        (valid | {"ts": start()["ts"]}, "INVALID_FIELD"),
    ]:
        assert_error(await client.post("/decide", json=bad), code)
        assert state.expected_seq == 2 and not state.pending_events
        assert list(state.cached_responses) == [1] and len(state.history) == 1
        assert state.accounts["A-1"].balance == 100
    assert (await client.post("/decide", json=valid)).json()["balance_after"] == 95


async def test_completed_replay_canonicalizes_ignored_fields(client: AsyncClient, dependencies: dict) -> None:
    await client.post("/decide", json=start())
    request = transfer(2)
    first = await client.post("/decide", json=request)
    repeat = dict(reversed(list(deepcopy(request).items())))
    repeat["received_at"] = REDELIVERY_TIME
    repeat["extra"] = {"anything": True}
    repeat["method"] = {"ignored": True}
    repeat["counterparty"]["ignored"] = 1
    duplicate = await client.post("/decide", json=repeat)
    assert (duplicate.status_code, duplicate.content) == (first.status_code, first.content)
    assert dependencies["decide"].call_count == 1
    assert parse_event(repeat).method is None
    assert_error(await client.post("/decide", json=request | {"amount": 6}), "PAYLOAD_MISMATCH", 409)
    changed_ts = request | {"ts": event(4, "TRANSFER")["ts"], "received_at": REDELIVERY_TIME}
    assert_error(await client.post("/decide", json=changed_ts), "PAYLOAD_MISMATCH", 409)
    assert len(service.get_state("S-1").history) == 2
    assert service.get_state("S-1").history[-1].received_at == parse_event(request).received_at


async def test_out_of_order_and_pending_duplicates(client: AsyncClient, dependencies: dict) -> None:
    await client.post("/decide", json=start())
    request = transfer(3)
    future = asyncio.create_task(client.post("/decide", json=request))
    duplicate = asyncio.create_task(
        client.post("/decide", json=request | {"received_at": REDELIVERY_TIME})
    )
    await asyncio.sleep(0)
    assert 3 in service.get_state("S-1").pending_events
    assert not future.done() and not duplicate.done()
    assert_error(await client.post("/decide", json=request | {"amount": 6}), "PAYLOAD_MISMATCH", 409)
    assert (await client.post("/decide", json=transfer(2))).json()["balance_after"] == 95
    original, replay = await asyncio.wait_for(asyncio.gather(future, duplicate), 2)
    assert (replay.status_code, replay.content) == (original.status_code, original.content)
    assert original.json()["balance_after"] == 90
    assert dependencies["decide"].call_count == 2
    assert [item.seq for item in service.get_state("S-1").history] == [1, 2, 3]


async def test_missing_sequence_and_late_delivery(client: AsyncClient) -> None:
    await client.post("/decide", json=start())
    started = asyncio.get_running_loop().time()
    response = await asyncio.wait_for(client.post("/decide", json=transfer(4)), 4)
    assert asyncio.get_running_loop().time() - started >= 1.5
    assert response.status_code == 200
    assert_error(await client.post("/decide", json=transfer(2)), "STALE_SEQ", 409)
    assert_error(await client.post("/decide", json=transfer(3)), "STALE_SEQ", 409)
    assert [item.seq for item in service.get_state("S-1").history] == [1, 4]


async def test_cancelling_a_delivery_keeps_its_pending_event(
    client: AsyncClient, dependencies: dict,
) -> None:
    await client.post("/decide", json=start())
    request = transfer(3)
    caller = asyncio.create_task(client.post("/decide", json=request))
    await asyncio.sleep(0)
    assert 3 in service.get_state("S-1").pending_events
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    await client.post("/decide", json=transfer(2))
    assert (await client.post("/decide", json=request)).json()["balance_after"] == 90
    assert dependencies["decide"].call_count == 2


async def test_gaps_in_one_burst_share_elapsed_wait(client: AsyncClient) -> None:
    await client.post("/decide", json=start())
    responses = await asyncio.wait_for(asyncio.gather(*(
        client.post("/decide", json=transfer(seq)) for seq in [18, 12, 6, 4, 2]
    )), 4)
    assert [response.json()["balance_after"] for response in responses] == [75, 80, 85, 90, 95]


async def test_invalid_buffered_event_frees_its_turn(client: AsyncClient) -> None:
    await client.post("/decide", json=start())
    invalid = transfer(3) | {"ts": transfer(2)["ts"]}
    queued = asyncio.create_task(client.post("/decide", json=invalid))
    await asyncio.sleep(0)
    assert (await client.post("/decide", json=transfer(2))).status_code == 200
    assert_error(await queued, "INVALID_FIELD")
    assert (await client.post("/decide", json=transfer(3))).json()["balance_after"] == 90


async def test_isolated_sessions_during_blocked_compilation(client: AsyncClient, dependencies: dict) -> None:
    loop = asyncio.get_running_loop()
    compiling = asyncio.Event()
    release = ThreadEvent()
    original_compile = dependencies["compile_ruleset"].side_effect

    def slow_compile(raw: RawRuleset) -> CompiledRuleset:
        if raw.version == "slow":
            loop.call_soon_threadsafe(compiling.set)
            assert release.wait(timeout=4)
        return original_compile(raw)

    dependencies["compile_ruleset"].side_effect = slow_compile
    slow = asyncio.create_task(client.post("/decide", json=start(raw=rules("slow"))))
    try:
        await asyncio.wait_for(compiling.wait(), 2)
        assert (await client.post("/decide", json=start("S-2"))).status_code == 200
        assert (await client.post("/decide", json=transfer(2, "S-2"))).json()["balance_after"] == 95
        assert (await client.get("/health")).status_code == 200
        assert not slow.done()
    finally:
        release.set()
    assert (await slow).status_code == 200
    assert service.get_state("S-1").accounts["A-1"].balance == 100


async def test_concurrent_burst_serializes_ledger_calls(client: AsyncClient) -> None:
    await client.post("/decide", json=start())
    responses = await asyncio.wait_for(asyncio.gather(*(
        client.post("/decide", json=transfer(seq)) for seq in reversed(range(2, 32))
    )), 4)
    results = [response.json() for response in reversed(responses)]
    assert [result["balance_after"] for result in results] == [max(0, 100 - 5*i) for i in range(1, 31)]
    assert [result["decision"] for result in results] == ["APPROVE"] * 20 + ["DECLINE"] * 10
    assert [item.seq for item in service.get_state("S-1").history] == list(range(1, 32))


async def test_rule_update_waits_for_turn_and_affects_pending_event(client: AsyncClient) -> None:
    await client.post("/decide", json=start())
    queued = asyncio.create_task(client.post("/decide", json=transfer(3)))
    await asyncio.sleep(0)
    raw = rules("R-2", decision="DECLINE", reason="MULE_ACTIVITY")
    assert (await client.post("/decide", json=event(2, "RULES_UPDATE", rules=raw))).json() == ACK
    assert (await queued).json()["decision"] == "DECLINE"
    assert service.get_state("S-1").ruleset_version == "R-2"


async def test_failed_update_is_atomic_and_replays_pending_422(client: AsyncClient, dependencies: dict) -> None:
    await client.post("/decide", json=start())
    state = service.get_state("S-1")
    previous = state.ruleset
    request = event(3, "RULES_UPDATE", rules=rules("fails"))
    retry = request | {"received_at": REDELIVERY_TIME}
    deliveries = [
        asyncio.create_task(client.post("/decide", json=payload))
        for payload in (request, retry)
    ]
    await asyncio.sleep(0)
    await client.post("/decide", json=transfer(2))
    for response in await asyncio.gather(*deliveries):
        assert_error(response, "COMPILATION_FAILED", 422)
    assert_error(await client.post("/decide", json=retry), "COMPILATION_FAILED", 422)
    assert_error(
        await client.post("/decide", json=retry | {"rules": rules("different")}),
        "PAYLOAD_MISMATCH", 409,
    )
    assert state.ruleset is previous and state.ruleset_version == "R-1"
    assert state.expected_seq == 4 and [item.seq for item in state.history] == [1, 2, 3]
    assert (await client.post("/decide", json=transfer(4))).json()["decision"] == "APPROVE"
    assert dependencies["compile_ruleset"].call_count == 2


async def test_failed_start_retains_opening_balance_and_supplied_default(client: AsyncClient) -> None:
    request = start(raw=rules("fails", decision="DECLINE", reason="CARD_TESTING"))
    assert_error(await client.post("/decide", json=request), "COMPILATION_FAILED", 422)
    assert_error(await client.post("/decide", json=request), "COMPILATION_FAILED", 422)
    state = service.get_state("S-1")
    assert state.started and state.ruleset.rules == [] and state.expected_seq == 2
    response = await client.post("/decide", json=transfer(2))
    assert response.json()["decision"] == "DECLINE"
    assert response.json()["reason_codes"] == ["CARD_TESTING"]
    assert response.json()["balance_after"] == 100


async def test_compiler_timeout_keeps_default_and_caches_422(
    client: AsyncClient, dependencies: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = ThreadEvent()
    original_compile = dependencies["compile_ruleset"].side_effect

    def slow_compile(raw: RawRuleset) -> CompiledRuleset:
        release.wait(timeout=2)
        return original_compile(raw)

    dependencies["compile_ruleset"].side_effect = slow_compile
    monkeypatch.setattr(service, "PROCESSING_BUDGET", 0.03)
    request = start()
    try:
        assert_error(await asyncio.wait_for(client.post("/decide", json=request), 1),
                     "COMPILATION_FAILED", 422)
        assert_error(await client.post("/decide", json=request), "COMPILATION_FAILED", 422)
    finally:
        release.set()
    assert dependencies["compile_ruleset"].call_count == 1
    assert service.get_state("S-1").ruleset.default.decision == "APPROVE"


async def test_history_retains_fields_and_verdict_reaches_engine(client: AsyncClient, dependencies: dict) -> None:
    await client.post("/decide", json=start())
    requests = [
        event(2, "PASSWORD_RESET", customer=CUSTOMER, device_id="D-1", method="SMS_OTP"),
        event(3, "DEVICE_CHANGE", customer=CUSTOMER, old_device_id="D-1", new_device_id="D-2"),
        event(4, "BENEFICIARY_ADD", customer=CUSTOMER,
              beneficiary={"account_id": "X-1", "bank": "Bank", "name": "Payee"}),
        event(5, "ANALYST_VERDICT", ref_seq=99, verdict="FRAUD"),
    ]
    for request in requests:
        assert (await client.post("/decide", json=request)).json() == ACK
    reset, device, beneficiary, verdict = service.get_state("S-1").history[1:]
    assert (reset.method, device.new_device_id, beneficiary.beneficiary_account_id) == (
        "SMS_OTP", "D-2", "X-1",
    )
    assert verdict.type == "ANALYST_VERDICT"
    dependencies["apply_verdict"].assert_called_once()


async def test_session_end_preserves_original_replies(client: AsyncClient) -> None:
    await client.post("/decide", json=start())
    money = await client.post("/decide", json=transfer(2))
    request = event(3, "SESSION_END")
    assert (await client.post("/decide", json=request)).json() == ACK
    end_replay = await client.post("/decide", json=request | {"received_at": REDELIVERY_TIME})
    assert end_replay.status_code == 200 and end_replay.json() == ACK
    replay = await client.post("/decide", json=transfer(2, received_at=REDELIVERY_TIME))
    assert (replay.status_code, replay.content) == (money.status_code, money.content)
    assert_error(await client.post("/decide", json=transfer(4)), "STALE_SEQ", 409)
    state = service.get_state("S-1")
    assert state.ended and [item.seq for item in state.history] == [1, 2, 3]
