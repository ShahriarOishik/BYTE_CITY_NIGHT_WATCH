"""HTTP routes and request validation. **Owner: Member 1.**

The thin layer between the wire and :mod:`app.gateway.service`. It parses the
body, validates it against the official request schema, and hands a clean
:class:`~app.core.models.Event` to the gateway.

This file is Phase 0's skeleton. The signatures and contracts are fixed; the
validation is Member 1's job. Every unimplemented entry point raises
``NotImplementedError``.

Contract
--------
* Translates a bad request into the official error body
  ``{"error": "<CODE>"}`` with the status from Problem Statement 8.4.
* Never raises an exception out of a route: every expected condition becomes
  an error response.
* Each invalid test event has **exactly one** problem, so the validation
  checks the fields in a fixed order and stops at the first failure.

Error codes and their statuses
------------------------------
=========================================  ======
Code                                      Status
=========================================  ======
``MALFORMED_JSON``                        400
``MISSING_FIELD``                         400
``INVALID_FIELD``                         400
``UNKNOWN_TYPE``                          400
``UNKNOWN_SESSION``                       400
``UNKNOWN_ACCOUNT``                       400
``PAYLOAD_MISMATCH``                      409
``STALE_SEQ``                             409
``COMPILATION_FAILED``                    422
=========================================  ======
"""

from __future__ import annotations

from typing import Any

from app.core.exceptions import NightWatchError
from app.core.models import Event, HTTPResult


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_event(payload: Any) -> Event:
    """Parse and validate a request body into an :class:`Event`.

    Parameters
    ----------
    payload:
        The decoded JSON body. The caller has already checked that the body
        is valid JSON and is an object.

    Returns
    -------
    Event
        The validated event.

    Raises
    ------
    MalformedJsonError
        When the body is not a JSON object.
    MissingFieldError
        When a required field is absent or null.
    InvalidFieldError
        When a field has the wrong type or an impossible value.
    UnknownEventTypeError
        When ``type`` is not one of the official event types.

    Notes
    -----
    Pure. Does not touch session state.
    """
    raise NotImplementedError(
        "parse_event is not implemented yet (Member 1 / Phase 1). "
        "See docs/CONTRACTS.md#gateway for the contract."
    )


def validate_event(event: Event) -> None:
    """Validate an event against the official request schema.

    Parameters
    ----------
    event:
        The parsed event.

    Returns
    -------
    None

    Raises
    ------
    MissingFieldError
        When a required field is absent or null.
    InvalidFieldError
        When a field has the wrong type or an impossible value.
    UnknownAccountError
        When the event references an account that is not in the session's
        accounts.

    Notes
    -----
    Pure with respect to session state; the account check needs the session
    and is therefore done by the gateway, not here.
    """
    raise NotImplementedError(
        "validate_event is not implemented yet (Member 1 / Phase 1)."
    )


def error_response(exc: NightWatchError) -> HTTPResult:
    """Turn an exception into the official error response.

    Parameters
    ----------
    exc:
        The exception raised while handling the request.

    Returns
    -------
    HTTPResult
        The error response, with the status and body from Problem
        Statement 8.4.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "error_response is not implemented yet (Member 1 / Phase 1)."
    )


__all__ = ["error_response", "parse_event", "validate_event"]
