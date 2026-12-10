"""Shared data models for Night Watch.

These models are the single source of truth for the shapes that cross module
boundaries. Every member of the team imports from here; nobody defines a
duplicate model inside their own module.

Ownership rules (see ``docs/TEAM_RULES.md``):

* ``app/core/models.py`` is owned by the **team leader**. Only the team leader
  may change it, and every change needs approval from the whole team.
* Modules may *consume* these models freely but must never redefine them.

Field names and types are deliberately identical to the official
specifications so that a value can be traced from the HTTP request, through the
modules, to the HTTP response without renaming.

Missing-value semantics
-----------------------
The official specifications distinguish three kinds of "no value", and this
module keeps them apart:

``None``
    The value is genuinely absent or null (e.g. ``counterparty.first_seen`` is
    null, or ``event.memo`` was not supplied).
``MISSING``
    The fact could not be computed at all (e.g. there is no earlier SIM swap,
    so ``f.mins_since_sim_swap`` has no value). See Rule Language 1.5/1.6:
    "Missing if there is none."
``SENTINEL_UNSET``
    Used only where a model needs a field that is genuinely not set yet, such
    as a hold record whose analyst verdict has not arrived.

A rule leaf comparing a missing fact with any operator other than
``is_missing`` is *false* (Rule Language 1.4); it never raises.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import (
    Decision,
    ErrorCode,
    EventType,
    Operator,
    Rail,
    ReasonCode,
    Verdict,
)

# ---------------------------------------------------------------------------
# Shared aliases
# ---------------------------------------------------------------------------

#: A fact value. Facts are JSON scalars: string, integer, float, boolean or
#: null. A missing fact is represented by ``None`` in the facts map, which the
#: response serialises as JSON ``null``.
FactValue = str | int | float | bool | None

#: A value that may legally be absent (``None``) from a fact or a field.
OptionalFact = FactValue

#: A JSON object of fact name -> value, as returned in the HTTP response.
FactsMap = dict[str, FactValue]


# ---------------------------------------------------------------------------
# Envelope blocks  (Problem Statement 7)
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """The customer block. A customer's profile never changes within a night,
    even though it is repeated on every event (Problem Statement 7.5)."""

    model_config = ConfigDict(extra="allow")

    id: str
    segment: str | None = None
    age_band: str | None = None
    account_age_days: int | None = None
    last_active_days: int | None = None
    avg_monthly_out: int | None = None
    home_geo: str | None = None


class Counterparty(BaseModel):
    """The payee of a transfer (Problem Statement 7.6)."""

    model_config = ConfigDict(extra="allow")

    account_id: str
    bank: str | None = None
    name: str | None = None
    #: The date (``YYYY-MM-DD``) this customer first paid this payee, or null
    #: if never. The key itself is required; only the value may be null.
    first_seen: date | None = None


class Beneficiary(BaseModel):
    """The payee saved as a beneficiary (Problem Statement 7.6)."""

    model_config = ConfigDict(extra="allow")

    account_id: str
    bank: str | None = None
    name: str | None = None


class Merchant(BaseModel):
    """The merchant of a card payment (Problem Statement 7.6)."""

    model_config = ConfigDict(extra="allow")

    id: str | None = None
    category: str | None = None
    country: str | None = None


class AccountConfig(BaseModel):
    """One account of the night, as declared in ``config.accounts``.

    Each ``A-`` account starts the night with ``balance``.
    """

    model_config = ConfigDict(extra="allow")

    account_id: str
    customer_id: str
    balance: int


# ---------------------------------------------------------------------------
# Events  (Problem Statement 7)
# ---------------------------------------------------------------------------

class Event(BaseModel):
    """One incoming event.

    The envelope is present on every event; the remaining fields depend on the
    event type. Fields the event does not carry are ``None`` (missing), which
    is what the rule language calls a missing fact.

    ``model_config = ConfigDict(extra="allow")`` because Problem Statement 7.2
    says: "Fields that are not listed in this document may appear on any event.
    Ignore them."
    """

    model_config = ConfigDict(extra="allow")

    # -- envelope -----------------------------------------------------------
    session_id: str
    seq: int
    type: EventType
    #: When the event happened. Strictly increasing with ``seq``.
    ts: datetime
    #: When the server received it. Never earlier than ``ts``; may be delayed.
    received_at: datetime

    # -- customer -----------------------------------------------------------
    customer: Customer | None = None

    # -- money fields -------------------------------------------------------
    account_id: str | None = None
    amount: int | None = None
    rail: Rail | None = None
    memo: str | None = None
    source: str | None = None
    source_country: str | None = None

    # -- context fields -----------------------------------------------------
    device_id: str | None = None
    geo: str | None = None
    agent_id: str | None = None
    card_id: str | None = None
    entry_mode: str | None = None
    biller_category: str | None = None
    old_device_id: str | None = None
    new_device_id: str | None = None
    method: str | None = None
    success: bool | None = None

    # -- nested blocks ------------------------------------------------------
    counterparty: Counterparty | None = None
    merchant: Merchant | None = None
    beneficiary: Beneficiary | None = None

    # -- analyst verdict ----------------------------------------------------
    ref_seq: int | None = None
    verdict: Verdict | None = None

    # -- session start / rules update ---------------------------------------
    config: SessionConfig | None = None
    rules: RawRuleset | None = None


# ---------------------------------------------------------------------------
# Rulesets  (Rule Language 1.1, 1.2)
# ---------------------------------------------------------------------------

class RawRule(BaseModel):
    """A rule exactly as it arrives on the wire.

    Only ``version``, ``default`` and each rule's ``id``, ``priority`` and
    ``enabled`` are JSON; the condition, outcome and stop flag arrive as one
    piece of natural English inside ``text``.
    """

    model_config = ConfigDict(extra="allow")

    id: str
    priority: int
    enabled: bool
    text: str


class RawDefault(BaseModel):
    """The ruleset's default outcome, used when no rule matches."""

    model_config = ConfigDict(extra="allow")

    decision: Decision
    reason: ReasonCode


class RawRuleset(BaseModel):
    """A ruleset exactly as it arrives on the wire."""

    model_config = ConfigDict(extra="allow")

    version: str
    default: RawDefault
    rules: list[RawRule] = Field(default_factory=list)


class CompiledCondition(BaseModel):
    """One node of a compiled condition tree.

    A node is one of four shapes (Rule Language 1.3):

    * leaf -- ``kind == LEAF``: ``fact``/``op``/``value`` are set.
    * ``kind == ALL`` -- every child must be true; an empty ``all`` is true.
    * ``kind == ANY`` -- at least one child must be true; an empty ``any`` is false.
    * ``kind == NOT`` -- the single child must be false.

    ``fact`` is always one of the three kinds of keyword: an event field
    (``event.*``), a built-in fact (``account.balance``, ``txn.*``,
    ``counterparty.*``) or a feature (``f.*``).
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["leaf", "all", "any", "not"]
    fact: str | None = None
    op: Operator | None = None
    value: Any = None
    children: list["CompiledCondition"] = Field(default_factory=list)

    @property
    def is_leaf(self) -> bool:
        """True when this node compares a fact to a value."""
        return self.kind == "leaf"


class CompiledOutcome(BaseModel):
    """What a rule does when it matches (Rule Language 1.2).

    ``decision`` is APPROVE, HOLD or DECLINE. ``reason`` is a fraud family or
    ``NONE``. ``freeze`` is only meaningful on a DECLINE rule and is false when
    the text does not say "freeze the account".
    """

    model_config = ConfigDict(extra="forbid")

    decision: Decision
    reason: ReasonCode = ReasonCode.NONE
    freeze: bool = False


class CompiledRule(BaseModel):
    """A rule with its English ``text`` turned into an exact rule.

    ``stop`` is always present: true means "don't check any further rules",
    false means "keep checking the rest".
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    priority: int
    enabled: bool
    when: CompiledCondition
    then: CompiledOutcome
    stop: bool

    #: Every fact name this rule reads. Computed by the compiler so that the
    #: feature engine knows which features to compute for this ruleset.
    required_facts: frozenset[str] = Field(default_factory=frozenset)

    #: The original English text, kept for the explanation and for debugging.
    text: str = ""


class CompiledRuleset(BaseModel):
    """A ruleset that has been compiled and is in force.

    ``version`` identifies the ruleset for logging only. ``default`` is used
    when no rule matches.
    """

    model_config = ConfigDict(extra="forbid")

    version: str
    default: CompiledOutcome
    rules: list[CompiledRule] = Field(default_factory=list)

    #: Every fact name read by any *enabled* rule. This is the exact set of
    #: facts that must appear in the HTTP ``facts`` response.
    required_facts: frozenset[str] = Field(default_factory=frozenset)

    def enabled_rules(self) -> list[CompiledRule]:
        """Enabled rules in evaluation order.

        Lower ``priority`` is evaluated first; ties are broken by ``id`` in
        ascending code-point order (Rule Language 1.2).
        """
        return sorted(
            (r for r in self.rules if r.enabled),
            key=lambda r: (r.priority, r.id),
        )


# ---------------------------------------------------------------------------
# Session  (Problem Statement 7.7)
# ---------------------------------------------------------------------------

class SessionConfig(BaseModel):
    """The configuration carried by ``SESSION_START``."""

    model_config = ConfigDict(extra="allow")

    night_start: datetime
    night_end: datetime
    hold_capacity_per_hour: int = 5
    gap_timeout_ms: int = 1500
    accounts: list[AccountConfig] = Field(default_factory=list)
    rules: RawRuleset | None = None


# ---------------------------------------------------------------------------
# Banking state
# ---------------------------------------------------------------------------

class AccountState(BaseModel):
    """The live banking state of one account during one night.

    ``balance`` is the *available balance*: what is left after every approved
    debit, every reserved hold and every credit so far (Problem Statement
    10.1).
    """

    model_config = ConfigDict(extra="forbid")

    account_id: str
    customer_id: str
    balance: int
    #: True once the account is frozen. A freeze lasts for the rest of the
    #: night and cannot be undone (Problem Statement 10.5).
    frozen: bool = False

    @property
    def available_balance(self) -> int:
        """Alias of ``balance``; the available balance is what is left."""
        return self.balance


class HoldRecord(BaseModel):
    """One reserved hold, created by a HOLD decision.

    A hold reserves the amount: the available balance drops immediately and
    stays dropped until an analyst verdict resolves it (Problem Statement
    10.1, 10.3).
    """

    model_config = ConfigDict(extra="forbid")

    #: The ``seq`` of the event that created this hold.
    seq: int
    account_id: str
    amount: int
    #: The analyst's verdict on this hold, if one has arrived.
    verdict: Verdict | None = None
    #: True while the hold is still reserved and undecided.
    open: bool = True
    #: The ``ts`` of the event that created the hold.
    created_ts: datetime | None = None
    #: The hour (Dhaka clock, 0-23) the hold happened in; used for capacity.
    hour: int | None = None
    #: For an INTERNAL transfer, the account that receives the money if the
    #: hold is resolved as LEGIT.
    counterparty_account_id: str | None = None


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

class HistoryEntry(BaseModel):
    """One processed event in the night's history.

    The feature engine reads history through this record (Rule Language 1.6):
    "History is every valid, non-duplicated event already processed in this
    night, in seq order, whatever decision it got."
    """

    model_config = ConfigDict(extra="forbid")

    seq: int
    type: EventType
    ts: datetime
    received_at: datetime
    account_id: str | None = None
    customer_id: str | None = None
    device_id: str | None = None
    card_id: str | None = None
    agent_id: str | None = None
    geo: str | None = None
    amount: int | None = None
    memo: str | None = None
    counterparty_account_id: str | None = None
    counterparty_first_seen: date | None = None
    success: bool | None = None
    #: ``DEVICE_CHANGE``: the device after the change (``f.new_device``).
    new_device_id: str | None = None
    #: ``PASSWORD_RESET``: how the password was reset (``f.last_reset_method``).
    method: str | None = None
    #: ``BENEFICIARY_ADD``: the account saved as a payee
    #: (``counterparty.mins_since_beneficiary_add``).
    beneficiary_account_id: str | None = None
    decision: Decision | None = None
    #: The reason codes of the decision that was stored for this event.
    reason_codes: list[ReasonCode] = Field(default_factory=list)


class CachedResponse(BaseModel):
    """A response stored under its ``seq`` for idempotency.

    A duplicate delivery (same ``seq``, same payload) must get exactly the
    response the first time gave, even if the rules have changed since
    (Problem Statement 6).
    """

    model_config = ConfigDict(extra="forbid")

    seq: int
    #: A hash of the event payload, used to detect ``PAYLOAD_MISMATCH``.
    payload_hash: str
    status_code: int
    body: dict[str, Any]


class PendingEvent(BaseModel):
    """An event that arrived before its turn and is waiting for a gap.

    A pending event never blocks the arrival of the missing sequence numbers:
    the gateway keeps accepting events for the session while a gap is open.
    """

    model_config = ConfigDict(extra="forbid")

    event: Event
    received_at: datetime


class SessionState(BaseModel):
    """Everything the service knows about one simulated night.

    One instance per ``session_id``. Nights are fully isolated: nothing carries
    over from one night to another (Problem Statement 6).

    The gateway is the only owner of ``history``, ``pending_events`` and
    ``cached_responses``. The banking engine owns ``accounts``, ``holds``,
    ``frozen_accounts`` and ``confirmed_fraud_counterparties``.
    """

    model_config = ConfigDict(extra="forbid")

    session_id: str
    config: SessionConfig | None = None

    # -- rules --------------------------------------------------------------
    #: The ruleset currently in force. ``None`` until ``SESSION_START`` has
    #: been accepted.
    ruleset: CompiledRuleset | None = None
    #: The version of the ruleset currently in force.
    ruleset_version: str | None = None

    # -- sequencing ---------------------------------------------------------
    #: The next ``seq`` the gateway expects to process.
    expected_seq: int = 1
    #: The highest ``seq`` accepted so far.
    last_seq: int = 0
    #: Events that arrived early and are waiting for their turn.
    pending_events: dict[int, PendingEvent] = Field(default_factory=dict)
    #: Responses already given, keyed by ``seq``.
    cached_responses: dict[int, CachedResponse] = Field(default_factory=dict)

    # -- banking state ------------------------------------------------------
    accounts: dict[str, AccountState] = Field(default_factory=dict)
    #: Holds keyed by the ``seq`` of the event that created them.
    holds: dict[int, HoldRecord] = Field(default_factory=dict)
    #: Account ids that are frozen. Mirrors ``AccountState.frozen``.
    frozen_accounts: set[str] = Field(default_factory=set)

    # -- analyst capacity ---------------------------------------------------
    #: ``hold_capacity_per_hour`` already used, keyed by the hour (0-23) in
    #: which the held events happened (Dhaka clock). Capacity never comes back
    #: during that hour, not even when an analyst resolves a hold
    #: (Problem Statement 10.3).
    hold_capacity_used: dict[int, int] = Field(default_factory=dict)

    # -- counterparty knowledge --------------------------------------------
    #: Payee account ids the analysts have confirmed as fraudsters
    #: (Problem Statement 10.4). A FRAUD verdict on a transfer to that payee
    #: sets this, and it stays set for the rest of the night.
    confirmed_fraud_counterparties: set[str] = Field(default_factory=set)

    # -- history ------------------------------------------------------------
    #: Every valid, non-duplicated event already processed, in seq order.
    history: list[HistoryEntry] = Field(default_factory=list)

    # -- lifecycle ----------------------------------------------------------
    started: bool = False
    ended: bool = False

    def account(self, account_id: str) -> AccountState | None:
        """The live state of ``account_id``, or ``None`` if unknown."""
        return self.accounts.get(account_id)

    def is_frozen(self, account_id: str) -> bool:
        """True when the account is frozen."""
        return account_id in self.frozen_accounts


# ---------------------------------------------------------------------------
# Evaluation results
# ---------------------------------------------------------------------------

class RuleResult(BaseModel):
    """The outcome of evaluating one rule against one event.

    ``matched`` is True when the rule's condition evaluated to true.
    ``facts`` holds every fact the rule read, including the ones whose value
    was missing.
    """

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    matched: bool
    outcome: CompiledOutcome | None = None
    facts: FactsMap = Field(default_factory=dict)


class RuleEvaluationResult(BaseModel):
    """The result of evaluating the whole ruleset against one event.

    ``matched_rules`` is in evaluation order. ``decision`` is the outcome of
    the first matching rule, or the ruleset default when nothing matched.
    """

    model_config = ConfigDict(extra="forbid")

    matched_rules: list[str] = Field(default_factory=list)
    decision: Decision = Decision.APPROVE
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    #: Every fact read by an enabled rule of the live ruleset, with its value.
    facts: FactsMap = Field(default_factory=dict)
    #: A human-readable explanation of why this decision was made.
    explanation: str = ""
    #: Per-rule detail, kept for debugging and for the explanation.
    rule_results: list[RuleResult] = Field(default_factory=list)


class HTTPResult(BaseModel):
    """The outcome of handling one request at the gateway boundary.

    ``status_code`` is 200 for a valid event, 4xx for an error and 422 for a
    failed compilation (Problem Statement 5.1 and 8.4).
    """

    model_config = ConfigDict(extra="forbid")

    status_code: int
    body: dict[str, Any]
    #: True when the body is an error body (``{"error": "<CODE>"}``).
    is_error: bool = False

    @classmethod
    def error(cls, code: ErrorCode) -> "HTTPResult":
        """Build the error result for an error code, with its HTTP status."""
        from app.core.constants import ERROR_STATUS_CODES

        return cls(
            status_code=ERROR_STATUS_CODES[code],
            body={"error": code.value},
            is_error=True,
        )

    @classmethod
    def ok(cls, body: dict[str, Any]) -> "HTTPResult":
        """Build a successful result."""
        return cls(status_code=200, body=body, is_error=False)


# Resolve the forward reference in CompiledCondition.
CompiledCondition.model_rebuild()


__all__ = [
    "AccountConfig",
    "AccountState",
    "Beneficiary",
    "CachedResponse",
    "CompiledCondition",
    "CompiledOutcome",
    "CompiledRule",
    "CompiledRuleset",
    "Counterparty",
    "Customer",
    "Event",
    "FactValue",
    "FactsMap",
    "HistoryEntry",
    "HoldRecord",
    "HTTPResult",
    "Merchant",
    "PendingEvent",
    "RawDefault",
    "RawRule",
    "RawRuleset",
    "RuleEvaluationResult",
    "RuleResult",
    "SessionConfig",
    "SessionState",
]
