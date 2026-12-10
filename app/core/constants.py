"""Official vocabularies for Night Watch.

Every symbol in this module is transcribed from the official specifications and
is therefore a frozen part of the public contract:

* ``docs/specifications/Night_Watch_Problem_Statement.pdf``  (the Problem Statement)
* ``docs/specifications/Night_Watch_Rule_Language.pdf``      (the Rule Language)

Nothing here may be renamed, re-ordered or extended without team leader
approval. See ``docs/TEAM_RULES.md`` and ``docs/CONTRACTS.md``.

This module holds *data only* (enums, frozensets, literal maps). It must never
import from any other ``app`` module, so that it can be depended upon from
everywhere without creating an import cycle.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

# ---------------------------------------------------------------------------
# Timezone
# ---------------------------------------------------------------------------

#: All timestamps are Bangladesh Standard Time (UTC+06:00) with whole seconds.
TIMEZONE_OFFSET: Final[str] = "+06:00"

#: The "Dhaka clock" used by ``txn.hour`` and by analyst hold capacity.
#: 00:00-23:59 local time; the hour the event happened in.
HOUR_MIN: Final[int] = 0
HOUR_MAX: Final[int] = 23


# ---------------------------------------------------------------------------
# Event types  (Problem Statement 7.3)
# ---------------------------------------------------------------------------

class EventType(StrEnum):
    """Every event type the grader may send.

    Money events are the ones that carry an ``amount`` and move money out of
    the customer's account: :attr:`MONEY_OUT_EVENT_TYPES`. Money-in events are
    :attr:`SALARY_CREDIT` and :attr:`REMITTANCE_IN` (Problem Statement 10.1).
    """

    ANALYST_VERDICT = "ANALYST_VERDICT"
    BENEFICIARY_ADD = "BENEFICIARY_ADD"
    BILL_PAY = "BILL_PAY"
    CARD_TXN = "CARD_TXN"
    DEVICE_CHANGE = "DEVICE_CHANGE"
    LOGIN = "LOGIN"
    MFS_CASHOUT = "MFS_CASHOUT"
    PASSWORD_RESET = "PASSWORD_RESET"
    REMITTANCE_IN = "REMITTANCE_IN"
    RULES_UPDATE = "RULES_UPDATE"
    SALARY_CREDIT = "SALARY_CREDIT"
    SESSION_END = "SESSION_END"
    SESSION_START = "SESSION_START"
    SIM_SWAP = "SIM_SWAP"
    TRANSFER = "TRANSFER"


#: Money-out event types (Problem Statement 10.1). Every other event type that
#: carries an amount takes money out of the customer's account.
MONEY_OUT_EVENT_TYPES: Final[frozenset[EventType]] = frozenset(
    {
        EventType.TRANSFER,
        EventType.MFS_CASHOUT,
        EventType.CARD_TXN,
        EventType.BILL_PAY,
    }
)

#: Money-in event types (Problem Statement 10.1). Money always comes in, even
#: into a frozen account.
MONEY_IN_EVENT_TYPES: Final[frozenset[EventType]] = frozenset(
    {
        EventType.SALARY_CREDIT,
        EventType.REMITTANCE_IN,
    }
)

#: Event types that reach the rule engine and therefore carry a ``facts`` map
#: and an ``explanation`` (Problem Statement 8.2).
MONEY_EVENT_TYPES: Final[frozenset[EventType]] = (
    MONEY_OUT_EVENT_TYPES | MONEY_IN_EVENT_TYPES
)


# ---------------------------------------------------------------------------
# Decisions  (Problem Statement 8.2, Rule Language 1.2)
# ---------------------------------------------------------------------------

class Decision(StrEnum):
    """The decision carried by a rule outcome and by the decision pipeline."""

    APPROVE = "APPROVE"
    HOLD = "HOLD"
    DECLINE = "DECLINE"
    ACK = "ACK"


#: Decisions a *rule* may produce. ``ACK`` is never a rule outcome; it is the
#: response for every event that does not reach the rule engine.
RULE_DECISIONS: Final[frozenset[Decision]] = frozenset(
    {Decision.APPROVE, Decision.HOLD, Decision.DECLINE}
)


# ---------------------------------------------------------------------------
# Reason codes  (Problem Statement 8.3)
# ---------------------------------------------------------------------------

class ReasonCode(StrEnum):
    """Reason codes are either *fraud families* (used by rules) or *system
    codes* (set by the decision pipeline, never by rules)."""

    # Fraud families -- used by rules.
    ACCOUNT_TAKEOVER = "ACCOUNT_TAKEOVER"
    MULE_ACTIVITY = "MULE_ACTIVITY"
    SOCIAL_ENGINEERING_SCAM = "SOCIAL_ENGINEERING_SCAM"
    CARD_TESTING = "CARD_TESTING"
    DORMANT_REACTIVATION = "DORMANT_REACTIVATION"

    #: Nothing to report.
    NONE = "NONE"

    # System codes -- set by the pipeline, never by rules.
    ACCOUNT_FROZEN = "ACCOUNT_FROZEN"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    HOLD_CAPACITY_EXCEEDED = "HOLD_CAPACITY_EXCEEDED"


#: Fraud families a rule may use as its reason (Problem Statement 8.3).
FRAUD_REASON_CODES: Final[frozenset[ReasonCode]] = frozenset(
    {
        ReasonCode.ACCOUNT_TAKEOVER,
        ReasonCode.MULE_ACTIVITY,
        ReasonCode.SOCIAL_ENGINEERING_SCAM,
        ReasonCode.CARD_TESTING,
        ReasonCode.DORMANT_REACTIVATION,
    }
)

#: System codes only the decision pipeline may produce (Problem Statement 8.3).
SYSTEM_REASON_CODES: Final[frozenset[ReasonCode]] = frozenset(
    {
        ReasonCode.ACCOUNT_FROZEN,
        ReasonCode.INSUFFICIENT_FUNDS,
        ReasonCode.HOLD_CAPACITY_EXCEEDED,
    }
)


# ---------------------------------------------------------------------------
# Error codes  (Problem Statement 8.4)
# ---------------------------------------------------------------------------

class ErrorCode(StrEnum):
    """Error codes returned in the body ``{"error": "<CODE>"}``."""

    MALFORMED_JSON = "MALFORMED_JSON"
    MISSING_FIELD = "MISSING_FIELD"
    INVALID_FIELD = "INVALID_FIELD"
    UNKNOWN_TYPE = "UNKNOWN_TYPE"
    UNKNOWN_SESSION = "UNKNOWN_SESSION"
    UNKNOWN_ACCOUNT = "UNKNOWN_ACCOUNT"
    PAYLOAD_MISMATCH = "PAYLOAD_MISMATCH"
    STALE_SEQ = "STALE_SEQ"
    COMPILATION_FAILED = "COMPILATION_FAILED"


#: HTTP status for each error code (Problem Statement 8.4).
ERROR_STATUS_CODES: Final[dict[ErrorCode, int]] = {
    ErrorCode.MALFORMED_JSON: 400,
    ErrorCode.MISSING_FIELD: 400,
    ErrorCode.INVALID_FIELD: 400,
    ErrorCode.UNKNOWN_TYPE: 400,
    ErrorCode.UNKNOWN_SESSION: 400,
    ErrorCode.UNKNOWN_ACCOUNT: 400,
    ErrorCode.PAYLOAD_MISMATCH: 409,
    ErrorCode.STALE_SEQ: 409,
    ErrorCode.COMPILATION_FAILED: 422,
}


# ---------------------------------------------------------------------------
# Rails, entry modes, verdicts, segments  (Problem Statement 7.4, 7.5)
# ---------------------------------------------------------------------------

class Rail(StrEnum):
    """Transfer rails. On ``INTERNAL``, ``counterparty.account_id`` is another
    ``A-`` account of the same night."""

    NPSB = "NPSB"
    BEFTN = "BEFTN"
    RTGS = "RTGS"
    INTERNAL = "INTERNAL"


class EntryMode(StrEnum):
    """How a card was used."""

    ONLINE = "ONLINE"
    POS = "POS"


class Verdict(StrEnum):
    """The analyst's verdict on an earlier event."""

    FRAUD = "FRAUD"
    LEGIT = "LEGIT"


class Segment(StrEnum):
    """Customer segment."""

    STUDENT = "STUDENT"
    SALARIED = "SALARIED"
    BUSINESS = "BUSINESS"
    ELDERLY = "ELDERLY"
    EXPAT_FAMILY = "EXPAT_FAMILY"
    GENERAL = "GENERAL"


class AgeBand(StrEnum):
    """Customer age band."""

    BAND_18_25 = "18-25"
    BAND_26_35 = "26-35"
    BAND_36_45 = "36-45"
    BAND_46_59 = "46-59"
    BAND_60_PLUS = "60+"


# ---------------------------------------------------------------------------
# Rule language: operators  (Rule Language 1.4)
# ---------------------------------------------------------------------------

class Operator(StrEnum):
    """Every operator a condition leaf may use."""

    EQ = "eq"
    NEQ = "neq"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    NOT_IN = "not_in"
    CONTAINS_ANY = "contains_any"
    IS_MISSING = "is_missing"


#: Operators that take an array value.
ARRAY_OPERATORS: Final[frozenset[Operator]] = frozenset(
    {Operator.IN, Operator.NOT_IN, Operator.CONTAINS_ANY}
)

#: Operators that take an integer value.
NUMERIC_OPERATORS: Final[frozenset[Operator]] = frozenset(
    {Operator.GT, Operator.GTE, Operator.LT, Operator.LTE}
)

#: ``is_missing`` ignores its value entirely (Rule Language 1.4).
IGNORED_VALUE_OPERATORS: Final[frozenset[Operator]] = frozenset({Operator.IS_MISSING})

#: Every operator except ``is_missing`` is *false* when the fact is missing,
#: null, or of an unexpected type (Rule Language 1.4).
STRICT_OPERATORS: Final[frozenset[Operator]] = frozenset(Operator) - IGNORED_VALUE_OPERATORS


# ---------------------------------------------------------------------------
# Rule language: condition shape  (Rule Language 1.3)
# ---------------------------------------------------------------------------

class ConditionKind(StrEnum):
    """The three condition forms.

    A leaf is ``{"fact": ..., "op": ..., "value": ...}``. Groups are
    ``{"all": [...]}``, ``{"any": [...]}`` and ``{"not": {...}}``.
    """

    LEAF = "leaf"
    ALL = "all"
    ANY = "any"
    NOT = "not"


#: Maximum nesting depth of a condition, per Rule Language 1.1.
MAX_CONDITION_DEPTH: Final[int] = 5


# ---------------------------------------------------------------------------
# Outcome words  (Rule Language, "Outcome words")
# ---------------------------------------------------------------------------

#: How each outcome keyword is spoken by the risk desk.
OUTCOME_WORDS: Final[dict[str, str]] = {
    Decision.APPROVE: "approve",
    Decision.HOLD: "hold",
    Decision.DECLINE: "decline",
    ReasonCode.ACCOUNT_TAKEOVER: "account takeover",
    ReasonCode.MULE_ACTIVITY: "mule activity",
    ReasonCode.SOCIAL_ENGINEERING_SCAM: "social engineering scam",
    ReasonCode.CARD_TESTING: "card testing",
    ReasonCode.DORMANT_REACTIVATION: "dormant reactivation",
    ReasonCode.NONE: "no fraud reason",
    "freeze": "freeze the account",
    "stop": "don't check any further rules",
    "continue": "keep checking the rest",
}


# ---------------------------------------------------------------------------
# Timing and limits  (Problem Statement 6.2, 12)
# ---------------------------------------------------------------------------

#: Grader's per-``/decide`` timeout, in seconds (Problem Statement 6.2).
REQUEST_TIMEOUT_SECONDS: Final[int] = 8

#: How long the gateway waits for a missing sequence number, in milliseconds.
#: Default value; the session config may override it per night.
DEFAULT_GAP_TIMEOUT_MS: Final[int] = 1500

#: Default analyst hold capacity per hour; the session config may override it.
DEFAULT_HOLD_CAPACITY_PER_HOUR: Final[int] = 5

#: Health must answer within this many seconds of the grader's first call.
HEALTH_READINESS_SECONDS: Final[int] = 90


# ---------------------------------------------------------------------------
# Gateway / session behaviour
# ---------------------------------------------------------------------------

#: Actions the response may carry. Only ``FREEZE`` is defined
#: (Problem Statement 8.2, 10.2 step 6).
ACTION_FREEZE: Final[str] = "FREEZE"

#: The action type string used inside a response action.
ACTION_TYPE_FREEZE: Final[str] = "FREEZE"


# ---------------------------------------------------------------------------
# Keyword table: fact and feature namespaces
# ---------------------------------------------------------------------------

#: Prefix of an event field fact, e.g. ``event.amount``
EVENT_FACT_PREFIX: Final[str] = "event"

#: Prefix of a feature fact, e.g. ``f.out_count_10m``
FEATURE_FACT_PREFIX: Final[str] = "f"

#: Prefix of a built-in fact, e.g. ``txn.hour``
BUILTIN_FACT_PREFIX: Final[str] = "txn"


# ---------------------------------------------------------------------------
# Scoring (Problem Statement 11) -- documentation only
# ---------------------------------------------------------------------------

SCORING_DIMENSIONS: Final[dict[str, int]] = {
    "facts_and_features": 18,
    "rule_engine": 14,
    "concurrency": 12,
    "out_of_order_handling": 12,
    "consequences_taka": 12,
    "ledger": 10,
    "idempotency": 9,
    "validation": 7,
    "isolation": 6,
}
