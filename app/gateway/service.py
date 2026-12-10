"""Session lifecycle, sequencing and idempotency for validated events."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from copy import deepcopy
from dataclasses import dataclass, field

from app.core import contracts
from app.core.constants import MONEY_EVENT_TYPES, ErrorCode, EventType, Rail
from app.core.exceptions import (
    CompilationFailedError,
    InvalidFieldError,
    PayloadMismatchError,
    StaleSeqError,
    UnknownAccountError,
)
from app.core.models import (
    AccountState,
    CachedResponse,
    CompiledOutcome,
    CompiledRuleset,
    Event,
    HistoryEntry,
    HTTPResult,
    PendingEvent,
    SessionState,
)
from app.gateway.routes import error_response

# Leave time for serializing and sending the HTTP response.
PROCESSING_BUDGET = 7.8


@dataclass
class SessionRuntime:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    replies: dict[int, asyncio.Future[HTTPResult]] = field(default_factory=dict)
    admitted_at: dict[int, float] = field(default_factory=dict)
    worker: asyncio.Task[None] | None = None
    failure: BaseException | None = None


_SESSIONS: dict[str, SessionState] = {}
_RUNTIMES: dict[str, SessionRuntime] = {}


async def handle_event(event: Event) -> HTTPResult:
    """Submit a validated event and await its original or cached response.

    The gateway owns admission and history. Expected request errors return an
    HTTPResult. Unexpected dependency failures propagate to the caller.
    """
    loop = asyncio.get_running_loop()
    admitted_at = loop.time()
    state = get_state(event.session_id)
    if state is None:
        if event.type != EventType.SESSION_START:
            return HTTPResult.error(ErrorCode.UNKNOWN_SESSION)
        state = get_or_create_session(event.session_id)

    lock = session_lock(event.session_id)
    runtime = _RUNTIMES[event.session_id]
    async with lock:
        if runtime.failure is not None:
            raise RuntimeError("Session processing failed") from runtime.failure
        try:
            duplicate = check_duplicate(event, state)
            if duplicate is not None:
                return duplicate
            if event.seq in state.pending_events:
                reply = runtime.replies[event.seq]
            else:
                if not state.started and event.type != EventType.SESSION_START:
                    return HTTPResult.error(ErrorCode.UNKNOWN_SESSION)
                _validate_session_event(event, state)
                store_pending(event, state)
                reply = runtime.replies[event.seq] = loop.create_future()
                runtime.admitted_at[event.seq] = admitted_at
                runtime.changed.set()
                if runtime.worker is None:
                    runtime.worker = asyncio.create_task(_process_pending(state, runtime))
                    runtime.worker.add_done_callback(
                        lambda task: _finish_worker(task, runtime)
                    )
        except (PayloadMismatchError, StaleSeqError, UnknownAccountError, InvalidFieldError) as exc:
            return error_response(exc)

    # A disconnected delivery must not cancel the event or another delivery.
    return await asyncio.shield(reply)


def get_state(session_id: str) -> SessionState | None:
    """Return the live session, or None for an unknown id, without mutation."""
    return _SESSIONS.get(session_id)


def get_or_create_session(session_id: str) -> SessionState:
    """Return the session by id, creating empty gateway state if necessary."""
    state = get_state(session_id)
    if state is None:
        state = _SESSIONS[session_id] = SessionState(session_id=session_id)
    return state


async def start_session(event: Event, state: SessionState) -> HTTPResult:
    """Initialize opening accounts and rules for a validated start event.

    Return ACK or COMPILATION_FAILED. The supplied default is installed with
    zero rules if English compilation fails. The caller holds the session lock.
    """
    config = event.config
    assert config is not None and config.rules is not None
    raw = config.rules
    state.config = config
    state.accounts = {
        account.account_id: AccountState(
            account_id=account.account_id,
            customer_id=account.customer_id,
            balance=account.balance,
        )
        for account in config.accounts
    }
    state.ruleset = CompiledRuleset(
        version=raw.version,
        default=CompiledOutcome(decision=raw.default.decision, reason=raw.default.reason),
    )
    state.ruleset_version = raw.version
    state.started = True
    try:
        compiled = await asyncio.to_thread(contracts.compile_ruleset, raw)
    except CompilationFailedError as exc:
        return error_response(exc)
    state.ruleset = compiled
    state.ruleset_version = compiled.version
    return _ack()


def end_session(event: Event, state: SessionState) -> HTTPResult:
    """Mark the session ended for a SESSION_END and return ACK."""
    state.ended = True
    return _ack()


async def update_rules(event: Event, state: SessionState) -> HTTPResult:
    """Compile an update and install it atomically on success.

    Return ACK or COMPILATION_FAILED. Only success changes the live ruleset.
    The caller holds the session lock.
    """
    assert event.rules is not None
    try:
        compiled = await asyncio.to_thread(contracts.compile_ruleset, event.rules)
    except CompilationFailedError as exc:
        return error_response(exc)
    state.ruleset = compiled
    state.ruleset_version = compiled.version
    return _ack()


def payload_hash(event: Event) -> str:
    """Hash the validated payload without the delivery timestamp."""
    payload = json.dumps(
        event.model_dump(mode="json", exclude={"received_at"}),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def check_duplicate(event: Event, state: SessionState) -> HTTPResult | None:
    """Replay a cached response and verify pending payloads without mutation.

    Raise PayloadMismatchError for a conflicting payload, or StaleSeqError for
    an uncached delivery past its turn. A matching pending event returns None.
    """
    cached = state.cached_responses.get(event.seq)
    if cached is not None:
        if cached.payload_hash != payload_hash(event):
            raise PayloadMismatchError()
        return HTTPResult(
            status_code=cached.status_code,
            body=deepcopy(cached.body),
            is_error=cached.status_code >= 400,
        )
    pending = state.pending_events.get(event.seq)
    if pending is not None:
        if payload_hash(pending.event) != payload_hash(event):
            raise PayloadMismatchError()
    elif event.seq < state.expected_seq or state.ended:
        raise StaleSeqError()
    return None


def commit_to_history(event: Event, state: SessionState) -> None:
    """Append one processed event with its cached decision and history facts."""
    body = state.cached_responses[event.seq].body
    state.history.append(
        HistoryEntry(
            seq=event.seq,
            type=event.type,
            ts=event.ts,
            received_at=event.received_at,
            account_id=event.account_id,
            customer_id=event.customer.id if event.customer else None,
            device_id=event.device_id,
            card_id=event.card_id,
            agent_id=event.agent_id,
            geo=event.geo,
            amount=event.amount,
            memo=event.memo,
            method=event.method,
            new_device_id=event.new_device_id,
            beneficiary_account_id=event.beneficiary.account_id if event.beneficiary else None,
            counterparty_account_id=event.counterparty.account_id if event.counterparty else None,
            counterparty_first_seen=event.counterparty.first_seen if event.counterparty else None,
            success=event.success,
            decision=body.get("decision"),
            reason_codes=body.get("reason_codes", []),
        )
    )


def cache_response(event: Event, state: SessionState, result: HTTPResult) -> None:
    """Store a snapshot of the accepted event's response for exact replay."""
    state.cached_responses[event.seq] = CachedResponse(
        seq=event.seq,
        payload_hash=payload_hash(event),
        status_code=result.status_code,
        body=deepcopy(result.body),
    )


def store_pending(event: Event, state: SessionState) -> None:
    """Register an admitted event until its result can be completed."""
    state.pending_events[event.seq] = PendingEvent(event=event, received_at=event.received_at)


def drain_pending(state: SessionState) -> list[Event]:
    """Return the contiguous pending events from expected_seq, in order.

    The caller removes each event after processing so a validation error in
    the batch does not take its sequence turn.
    """
    ready = []
    seq = state.expected_seq
    while seq in state.pending_events:
        ready.append(state.pending_events[seq].event)
        seq += 1
    return ready


def session_lock(session_id: str) -> asyncio.Lock:
    """Return the lock for a session id, creating its runtime if needed."""
    runtime = _RUNTIMES.get(session_id)
    if runtime is None:
        runtime = _RUNTIMES[session_id] = SessionRuntime()
    return runtime.lock


async def wait_for_gap(state: SessionState, timeout_ms: int) -> bool:
    """Wait for the expected event without holding the session lock.

    Return whether it arrived before the monotonic timeout. Mutates only the
    gateway notification flag.
    """
    changed = _RUNTIMES[state.session_id].changed
    try:
        async with asyncio.timeout(timeout_ms / 1000):
            while state.expected_seq not in state.pending_events:
                changed.clear()
                await changed.wait()
    except TimeoutError:
        return False
    return True


def _ack() -> HTTPResult:
    return HTTPResult.ok(
        {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
    )


def _validate_session_event(event: Event, state: SessionState) -> None:
    if state.history and event.ts <= state.history[-1].ts:
        raise InvalidFieldError("ts must increase with seq")
    if event.type in MONEY_EVENT_TYPES:
        source = state.accounts.get(event.account_id)
        if source is None:
            raise UnknownAccountError()
        if event.rail == Rail.INTERNAL:
            assert event.counterparty is not None
            if event.counterparty.account_id not in state.accounts:
                raise UnknownAccountError()
        assert event.customer is not None
        if source.customer_id != event.customer.id:
            raise InvalidFieldError("account_id does not belong to customer.id")


async def _process_pending(state: SessionState, runtime: SessionRuntime) -> None:
    loop = asyncio.get_running_loop()
    while True:
        async with runtime.lock:
            if not state.pending_events:
                runtime.worker = None
                return
            ready = drain_pending(state)
            if not ready:
                assert state.config is not None
                now = loop.time()
                gap_ms = min(state.config.gap_timeout_ms, PROCESSING_BUDGET * 1000)
                wait_seconds = gap_ms / 1000
                deadline = min(runtime.admitted_at.values()) + wait_seconds
                if now >= deadline:
                    ready = [state.pending_events[min(state.pending_events)].event]
                else:
                    wait_ms = math.ceil((deadline - now) * 1000)
            if ready:
                for event in ready:
                    await _process_one(event, state, runtime)
                    if state.ended:
                        for seq in tuple(state.pending_events):
                            _resolve(seq, state, runtime, HTTPResult.error(ErrorCode.STALE_SEQ))
                        break
                    if state.last_seq != event.seq:
                        break
                continue
        await wait_for_gap(state, wait_ms)


async def _process_one(event: Event, state: SessionState, runtime: SessionRuntime) -> None:
    try:
        _validate_session_event(event, state)
        if event.type in {EventType.SESSION_START, EventType.RULES_UPDATE}:
            deadline = min(runtime.admitted_at.values()) + PROCESSING_BUDGET
            try:
                async with asyncio.timeout_at(deadline):
                    if event.type == EventType.SESSION_START:
                        result = await start_session(event, state)
                    else:
                        result = await update_rules(event, state)
            except TimeoutError:
                result = HTTPResult.error(ErrorCode.COMPILATION_FAILED)
        elif event.type in MONEY_EVENT_TYPES:
            result = await asyncio.to_thread(contracts.decide, event, state)
            if "facts" in result.body:
                result.body["facts"] = {
                    name: value for name, value in result.body["facts"].items()
                    if not name.startswith("event.")
                }
        elif event.type == EventType.ANALYST_VERDICT:
            result = await asyncio.to_thread(contracts.apply_verdict, event, state)
        elif event.type == EventType.SESSION_END:
            result = end_session(event, state)
        else:
            result = _ack()
    except (UnknownAccountError, InvalidFieldError) as exc:
        result = error_response(exc)

    if result.status_code in {200, 422}:
        cache_response(event, state, result)
        commit_to_history(event, state)
        state.last_seq = event.seq
        state.expected_seq = event.seq + 1
    _resolve(event.seq, state, runtime, result)


def _resolve(
    seq: int, state: SessionState, runtime: SessionRuntime, result: HTTPResult
) -> None:
    del state.pending_events[seq]
    del runtime.admitted_at[seq]
    runtime.replies.pop(seq).set_result(result)


def _finish_worker(task: asyncio.Task[None], runtime: SessionRuntime) -> None:
    if task.cancelled():
        for reply in runtime.replies.values():
            reply.cancel()
        return
    failure = task.exception()
    if failure is not None:
        # A dependency may have mutated the ledger before failing.
        runtime.failure = failure
        for reply in runtime.replies.values():
            reply.set_exception(failure)


__all__ = [
    "cache_response",
    "check_duplicate",
    "commit_to_history",
    "drain_pending",
    "end_session",
    "get_or_create_session",
    "get_state",
    "handle_event",
    "payload_hash",
    "session_lock",
    "start_session",
    "store_pending",
    "update_rules",
    "wait_for_gap",
]
