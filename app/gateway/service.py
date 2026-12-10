"""Gateway and session management. **Owner: Member 1.**

The only module that talks to HTTP. It owns the session lifecycle, the event
sequencing, the response cache and the commit of events to history.

This file is Phase 0's skeleton. The signatures and contracts are fixed; the
implementation is Member 1's job. Every unimplemented entry point raises
``NotImplementedError``.

Responsibilities
----------------
* HTTP endpoints.
* Request validation.
* Session management.
* Concurrency.
* Event sequencing.
* Gap timeout.
* Idempotency.
* Response caching.
* Integration and deployment.

Contract
--------
* **The gateway is the sole owner of event sequencing, response caching and
  committing events to history.** No other module may append to
  ``SessionState.history`` or write to ``SessionState.cached_responses``.
* The gateway is the only module that may create or remove a session.
* The banking engine owns the balance, hold, freeze and verdict mutations;
  the gateway never mutates them directly.
* Must not import ``app.compiler``, ``app.features`` or ``app.engine`` at
  module level in a way that creates a cycle. The intended direction is
  gateway -> compiler, gateway -> features, gateway -> engine, engine ->
  features.

Sequencing
----------
Within a night, events are numbered ``seq = 1..N``. ``seq = 1`` is always
``SESSION_START`` and ``seq = N`` is always ``SESSION_END``. The events of a
night may not reach the service in order.

* The gateway processes an event when its ``seq`` is the next expected one.
* An event that arrives early is **pending**: it waits for its turn without
  blocking the arrival of the events it is waiting for. A pending request
  must never block the arrival of a missing sequence number.
* When a gap has been open for longer than ``gap_timeout_ms``, the gap is
  given up on and the night moves past it, so that a lost event does not
  freeze the night.
* A duplicate delivery (same ``seq``, same payload) gets exactly the
  response the first time gave, even if the rules have changed since.
* A ``seq`` that already arrived with a *different* payload is a
  ``PAYLOAD_MISMATCH`` (409).

Concurrency
-----------
Several nights run at the same time. Only one event may mutate a session at
a time, while different sessions proceed concurrently. The lock is **per
session**, never global.

The request budget is 8 seconds per ``/decide`` call, and the whole request
-- including compiling the ruleset -- has to fit inside it.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from app.core.exceptions import (
    PayloadMismatchError,
    StaleSeqError,
    UnknownAccountError,
    UnknownSessionError,
)
from app.core.models import Event, HTTPResult, SessionState


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def handle_event(event: Event) -> HTTPResult:
    """Handle one incoming event.

    Parameters
    ----------
    event:
        The validated event.

    Returns
    -------
    HTTPResult
        The response to send. Every expected condition is expressed here
        with an error code, so the route handler never translates exceptions.

    Raises
    ------
    Nothing.

    Notes
    -----
    The gateway owns the sequencing: it decides whether the event is
    processed now, is a duplicate, is a mismatch, is stale, or waits as a
    pending event for its turn.
    """
    raise NotImplementedError(
        "handle_event is not implemented yet (Member 1 / Phase 1). "
        "See docs/CONTRACTS.md#gateway for the contract."
    )


def get_state(session_id: str) -> SessionState | None:
    """The live state of a session.

    Parameters
    ----------
    session_id:
        The session to look up.

    Returns
    -------
    SessionState | None
        The state, or ``None`` when the session is unknown.

    Raises
    ------
    Nothing.

    Notes
    -----
    Read-only. The gateway owns the session table.
    """
    raise NotImplementedError(
        "get_state is not implemented yet (Member 1 / Phase 1)."
    )


# ---------------------------------------------------------------------------
# Session lifecycle (skeletons -- Member 1 owns the implementation)
# ---------------------------------------------------------------------------

def get_or_create_session(session_id: str) -> SessionState:
    """Return the session's state, creating it if it does not exist yet.

    Parameters
    ----------
    session_id:
        The session to look up or create.

    Returns
    -------
    SessionState
        The session's state.

    Raises
    ------
    Nothing.

    Notes
    -----
    A session exists before its ``SESSION_START`` arrives; it simply has no
    config and no accounts yet. An event for a session that never had a
    ``SESSION_START`` is an ``UNKNOWN_SESSION`` (400).
    """
    raise NotImplementedError(
        "get_or_create_session is not implemented yet (Member 1 / Phase 1)."
    )


def start_session(event: Event, state: SessionState) -> HTTPResult:
    """Handle a ``SESSION_START`` event.

    Parameters
    ----------
    event:
        The ``SESSION_START`` event, carrying ``config``.
    state:
        The session's state. May be mutated.

    Returns
    -------
    HTTPResult
        The plain ``ACK`` response, or the 422
        ``COMPILATION_FAILED`` response.

    Raises
    ------
    Nothing.

    Notes
    -----
    The accounts and their opening balances come from ``config.accounts``.
    The ruleset is compiled; if it fails to compile, the answer is 422, the
    night keeps its config and accounts but has no rules, and every later
    event that reaches the rule engine gets that same ruleset with no rules.
    """
    raise NotImplementedError(
        "start_session is not implemented yet (Member 1 / Phase 1)."
    )


def end_session(event: Event, state: SessionState) -> HTTPResult:
    """Handle a ``SESSION_END`` event.

    Parameters
    ----------
    event:
        The ``SESSION_END`` event.
    state:
        The session's state. May be mutated.

    Returns
    -------
    HTTPResult
        The plain ``ACK`` response.

    Raises
    ------
    Nothing.

    Notes
    -----
    The session's state may be kept for the rest of the evaluation window;
    nothing carries over to another night.
    """
    raise NotImplementedError(
        "end_session is not implemented yet (Member 1 / Phase 1)."
    )


def update_rules(event: Event, state: SessionState) -> HTTPResult:
    """Handle a ``RULES_UPDATE`` event.

    Parameters
    ----------
    event:
        The ``RULES_UPDATE`` event, carrying ``rules``.
    state:
        The session's state. May be mutated.

    Returns
    -------
    HTTPResult
        The plain ``ACK`` response, or the 422
        ``COMPILATION_FAILED`` response.

    Raises
    ------
    Nothing.

    Notes
    -----
    **The installation is atomic.** The new ruleset is compiled first; only
    when it compiles successfully is it swapped in. A failed update leaves
    the previous ruleset in force. The event still takes its ``seq`` turn,
    and a duplicate of it gets the same 422.
    """
    raise NotImplementedError(
        "update_rules is not implemented yet (Member 1 / Phase 1)."
    )


# ---------------------------------------------------------------------------
# Sequencing and idempotency (skeletons -- Member 1 owns the implementation)
# ---------------------------------------------------------------------------

def payload_hash(event: Event) -> str:
    """A stable hash of an event's payload.

    Parameters
    ----------
    event:
        The event to hash.

    Returns
    -------
    str
        The hash, used to tell a duplicate delivery apart from a payload
        mismatch.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. Two deliveries of the same event must hash the same, and two
    different events with the same ``seq`` must not.
    """
    raise NotImplementedError(
        "payload_hash is not implemented yet (Member 1 / Phase 1)."
    )


def check_duplicate(event: Event, state: SessionState) -> HTTPResult | None:
    """Return the cached response when this event is a duplicate delivery.

    Parameters
    ----------
    event:
        The incoming event.
    state:
        The session's state.

    Returns
    -------
    HTTPResult | None
        The cached response when the event's ``seq`` was already answered
        with the same payload, or ``None`` when it is not a duplicate.

    Raises
    ------
    PayloadMismatchError
        When the ``seq`` was already answered with a *different* payload.
    StaleSeqError
        When the ``seq`` is behind the session's current position and is not
        in the cache.

    Notes
    -----
    A duplicate gets exactly the response the first time gave, even if the
    rules have changed since.
    """
    raise NotImplementedError(
        "check_duplicate is not implemented yet (Member 1 / Phase 1)."
    )


def commit_to_history(event: Event, state: SessionState) -> None:
    """Append the event to the session's history.

    Parameters
    ----------
    event:
        The event that was just processed.
    state:
        The session's state. May be mutated.

    Returns
    -------
    None

    Raises
    ------
    Nothing.

    Notes
    -----
    **The gateway is the only module that may do this.** The feature engine
    reads the history; it never writes it. History holds every valid,
    non-duplicated event already processed, in seq order, whatever decision
    it got.
    """
    raise NotImplementedError(
        "commit_to_history is not implemented yet (Member 1 / Phase 1)."
    )


def cache_response(
    event: Event,
    state: SessionState,
    result: HTTPResult,
) -> None:
    """Store a response under its ``seq``.

    Parameters
    ----------
    event:
        The event that was answered.
    state:
        The session's state. May be mutated.
    result:
        The response to store.

    Returns
    -------
    None

    Raises
    ------
    Nothing.

    Notes
    -----
    The gateway is the only module that may write to the cache.
    """
    raise NotImplementedError(
        "cache_response is not implemented yet (Member 1 / Phase 1)."
    )


def store_pending(event: Event, state: SessionState) -> None:
    """Park an event that arrived before its turn.

    Parameters
    ----------
    event:
        The early event.
    state:
        The session's state. May be mutated.

    Returns
    -------
    None

    Raises
    ------
    Nothing.

    Notes
    -----
    A pending event never blocks the arrival of the missing sequence
    numbers: the gateway keeps accepting events for the session while a gap
    is open.
    """
    raise NotImplementedError(
        "store_pending is not implemented yet (Member 1 / Phase 1)."
    )


def drain_pending(state: SessionState) -> list[Event]:
    """Take the pending events whose turn has come.

    Parameters
    ----------
    state:
        The session's state. May be mutated.

    Returns
    -------
    list[Event]
        The events to process now, in seq order.

    Raises
    ------
    Nothing.

    Notes
    -----
    Called after every accepted event, because that event may have filled
    the gap.
    """
    raise NotImplementedError(
        "drain_pending is not implemented yet (Member 1 / Phase 1)."
    )


# ---------------------------------------------------------------------------
# Concurrency (skeletons -- Member 1 owns the implementation)
# ---------------------------------------------------------------------------

def session_lock(session_id: str) -> asyncio.Lock:
    """The lock that serialises the mutations of one session.

    Parameters
    ----------
    session_id:
        The session to lock.

    Returns
    -------
    asyncio.Lock
        The lock for that session. Locks are **per session**, so different
        sessions proceed concurrently.

    Raises
    ------
    Nothing.

    Notes
    -----
    Only one event may mutate a session at a time.
    """
    raise NotImplementedError(
        "session_lock is not implemented yet (Member 1 / Phase 1)."
    )


async def wait_for_gap(state: SessionState, timeout_ms: int) -> bool:
    """Wait for a missing sequence number to arrive.

    Parameters
    ----------
    state:
        The session's state.
    timeout_ms:
        How long to wait, in milliseconds. Normally the session's
        ``gap_timeout_ms``.

    Returns
    -------
    bool
        True when the gap was filled, False when the wait timed out.

    Raises
    ------
    Nothing.

    Notes
    -----
    The wait must not hold the session lock, otherwise a pending event
    would block the arrival of the event it is waiting for. When the wait
    times out, the night moves past the gap so that a lost event does not
    freeze the night.
    """
    raise NotImplementedError(
        "wait_for_gap is not implemented yet (Member 1 / Phase 1)."
    )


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
