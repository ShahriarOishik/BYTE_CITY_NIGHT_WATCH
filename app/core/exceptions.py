"""Exception hierarchy for Night Watch.

Every module raises these, never raw ``ValueError``/``KeyError``. The gateway
is the only module that turns them into HTTP responses: it maps each exception
onto the official error code and status (Problem Statement 8.4).

The mapping is fixed:

===============================  ======  ==========================
Exception                        Status  Error code
===============================  ======  ==========================
``MalformedJsonError``           400     MALFORMED_JSON
``MissingFieldError``            400     MISSING_FIELD
``InvalidFieldError``            400     INVALID_FIELD
``UnknownEventTypeError``        400     UNKNOWN_TYPE
``UnknownSessionError``          400     UNKNOWN_SESSION
``UnknownAccountError``          400     UNKNOWN_ACCOUNT
``PayloadMismatchError``         409     PAYLOAD_MISMATCH
``StaleSeqError``                409     STALE_SEQ
``CompilationFailedError``       422     COMPILATION_FAILED
===============================  ======  ==========================
"""

from __future__ import annotations

from app.core.constants import ErrorCode
from app.core.models import Event


class NightWatchError(Exception):
    """Base class for every error the service raises deliberately.

    Carries the official error code so the gateway can serialise it without
    a second mapping table.
    """

    #: The official error code this exception maps onto.
    error_code: ErrorCode = ErrorCode.INVALID_FIELD

    def __init__(self, message: str = "", **context: object) -> None:
        super().__init__(message)
        self.message = message
        #: Extra context for debugging. Never returned to the grader.
        self.context: dict[str, object] = context

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message or self.__class__.__name__


# ---------------------------------------------------------------------------
# 400 -- the event itself is not acceptable
# ---------------------------------------------------------------------------

class MalformedJsonError(NightWatchError):
    """The body is not valid JSON, or not a JSON object."""

    error_code = ErrorCode.MALFORMED_JSON


class MissingFieldError(NightWatchError):
    """A required field is absent, or present with the value null."""

    error_code = ErrorCode.MISSING_FIELD


class InvalidFieldError(NightWatchError):
    """A field has the wrong type or an impossible value.

    Examples: a non-integer or non-positive ``amount``, an unknown ``rail``,
    a malformed timestamp.
    """

    error_code = ErrorCode.INVALID_FIELD


class UnknownEventTypeError(NightWatchError):
    """``type`` is not one of the official event types."""

    error_code = ErrorCode.UNKNOWN_TYPE

    def __init__(self, message: str = "", event_type: str = "") -> None:
        super().__init__(message, event_type=event_type)
        self.event_type = event_type


class UnknownSessionError(NightWatchError):
    """The ``session_id`` has had no ``SESSION_START`` yet."""

    error_code = ErrorCode.UNKNOWN_SESSION

    def __init__(self, message: str = "", session_id: str = "") -> None:
        super().__init__(message, session_id=session_id)
        self.session_id = session_id


class UnknownAccountError(NightWatchError):
    """An ``account_id`` referenced by the event is not in ``config.accounts``.

    This covers the money event's own ``account_id`` and, for an INTERNAL
    transfer, the ``counterparty.account_id``.
    """

    error_code = ErrorCode.UNKNOWN_ACCOUNT

    def __init__(self, message: str = "", account_id: str = "") -> None:
        super().__init__(message, account_id=account_id)
        self.account_id = account_id


# ---------------------------------------------------------------------------
# 409 -- the event conflicts with what the session already knows
# ---------------------------------------------------------------------------

class PayloadMismatchError(NightWatchError):
    """A ``seq`` already arrived with a different payload."""

    error_code = ErrorCode.PAYLOAD_MISMATCH


class StaleSeqError(NightWatchError):
    """An event arrives after the night has already moved past its ``seq``."""

    error_code = ErrorCode.STALE_SEQ


# ---------------------------------------------------------------------------
# 422 -- the ruleset could not be compiled
# ---------------------------------------------------------------------------

class CompilationFailedError(NightWatchError):
    """The English of a valid ``SESSION_START`` or ``RULES_UPDATE`` could not
    be turned into rules (Rule Language 1.8).

    The event still takes its ``seq`` turn, and a duplicate of it gets the
    same 422. The night continues: a failed ``SESSION_START`` leaves the
    night with its config and accounts but no rules, and a failed
    ``RULES_UPDATE`` leaves the previous ruleset in force.
    """

    error_code = ErrorCode.COMPILATION_FAILED

    def __init__(
        self,
        message: str = "",
        *,
        rule_id: str | None = None,
        details: list[str] | None = None,
    ) -> None:
        super().__init__(message, rule_id=rule_id)
        self.rule_id = rule_id
        #: Human-readable descriptions of what could not be compiled.
        self.details: list[str] = details or []


# ---------------------------------------------------------------------------
# Internal errors -- these are bugs, not grader-visible conditions
# ---------------------------------------------------------------------------

class ContractViolationError(NightWatchError):
    """A module broke the shared contract.

    This is never returned to the grader as a specific error code; it means an
    implementation is wrong and must be fixed. Raising it is the documented
    way to report a contract problem instead of silently working around it.
    """

    error_code = ErrorCode.INVALID_FIELD


class UnsupportedFeatureError(ContractViolationError):
    """A rule mentions something the keyword table does not define.

    Per Rule Language 1.6 item 5, a rule that mentions an undefined thing
    reads a *missing* fact; the compiler must not invent the behaviour. This
    exception exists so that the compiler can report the problem while
    compiling the rule against a missing fact.
    """


__all__ = [
    "CompilationFailedError",
    "ContractViolationError",
    "InvalidFieldError",
    "MalformedJsonError",
    "MissingFieldError",
    "NightWatchError",
    "PayloadMismatchError",
    "StaleSeqError",
    "UnknownAccountError",
    "UnknownEventTypeError",
    "UnknownSessionError",
    "UnsupportedFeatureError",
]
