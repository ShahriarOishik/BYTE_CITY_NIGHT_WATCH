"""Cross-module interface contracts for Night Watch.

This module declares the *typed function signatures* every module must expose
for the others to call. It contains signatures and documentation only: the
bodies live in the owning modules.

Why a central file?
-------------------
Four developers work on four branches at the same time. The merge conflicts
that actually hurt are not in business logic -- they are in *accidentally
different signatures*. Declaring the signatures here, once, in a file nobody
owns privately, means an import error surfaces at once instead of at 2 a.m.
before the submission.

Rules
-----
* Every function below is **sync** unless the signature says ``async``.
* Every function is **pure with respect to other modules' state**: a module
  may only mutate the state it owns.
* A signature here is binding. Changing one needs team leader approval
  (see ``docs/TEAM_RULES.md``).
* Implementations live in the owning module, not here. Import this module for
  the *types*, not for the implementations.

Ownership map
-------------
``app/core/contracts.py``
    Declares the interfaces. Owns nothing at runtime.

Gateway (Member 1) -- ``app/gateway/``
    Owns event sequencing, response caching, committing events to history,
    session lifecycle, HTTP concerns.

Compiler (Member 2) -- ``app/compiler/``
    Owns English -> AST compilation. Pure: reads a ruleset, returns a
    compiled ruleset. Never touches banking state.

Features (Member 3) -- ``app/features/``
    Owns built-in facts and historical features. Reads a session snapshot,
    returns a facts map. Never mutates banking state.

Engine (Member 4) -- ``app/engine/``
    Owns condition evaluation, rule priorities, the banking decision
    pipeline, ledger, holds, freezes and verdicts. Owns every mutation of
    balances, holds, freezes and confirmed fraud counterparties.

Dependency direction
--------------------
::

    gateway ──> compiler
          ├──> features
          └──> engine ──> features
                        └──> core

``features`` never imports ``engine`` or ``gateway``. ``compiler`` never
imports ``features``, ``engine`` or ``gateway``. ``core`` imports nothing
from the team modules. This is what keeps the import graph acyclic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

from app.core.constants import Decision, ReasonCode
from app.core.models import (
    CompiledCondition,
    CompiledRule,
    CompiledRuleset,
    Event,
    FactValue,
    FactsMap,
    HistoryEntry,
    HTTPResult,
    RawRuleset,
    RuleEvaluationResult,
    SessionState,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    pass


# ===========================================================================
# Member 2 -- Compiler (app/compiler/)
# ===========================================================================

@runtime_checkable
class CompilerProtocol(Protocol):
    """The compiler's public surface, as called by the gateway."""

    def compile_ruleset(self, raw: RawRuleset) -> CompiledRuleset:
        """Compile a whole ruleset.

        Parameters
        ----------
        raw:
            The ruleset exactly as it arrived on the wire.

        Returns
        -------
        CompiledRuleset
            The rules in evaluation order, each with its compiled condition,
            outcome and stop flag, plus the union of the facts the enabled
            rules read.

        Raises
        ------
        CompilationFailedError
            When a rule's English cannot be turned into an exact rule. The
            caller must answer ``422 {"error": "COMPILATION_FAILED"}`` and
            keep the previous ruleset in force on update. On initial failure,
            the gateway installs an empty ruleset with the supplied default.

        Notes
        -----
        Pure. Never mutates ``raw`` and never touches session state.
        The async gateway calls this synchronous compiler in a worker thread.
        Compiling counts towards the 8-second request budget (Rule Language
        1.8), so this must be fast.
        """
        ...


def compile_ruleset(raw: RawRuleset) -> CompiledRuleset:
    """Compile a ruleset. Module-level convenience wrapper.

    Delegates to :func:`app.compiler.compiler.compile_ruleset`.
    """
    from app.compiler.compiler import compile_ruleset as _impl

    return _impl(raw)


def compile_rule_text(rule_id: str, text: str) -> CompiledRule:
    """Compile one rule's English text into an exact rule.

    Parameters
    ----------
    rule_id:
        The rule's id, used in error messages and in the returned rule.
    text:
        The whole rule in one piece of natural English: its condition, its
        outcome and its stop flag.

    Returns
    -------
    CompiledRule
        The compiled rule, with ``required_facts`` filled in.

    Raises
    ------
    CompilationFailedError
        When the text cannot be compiled.

    Notes
    -----
    Pure. The compiler's ``id``/``priority``/``enabled`` fields are not part
    of the text; the caller fills them in.
    """
    from app.compiler.compiler import compile_rule_text as _impl

    return _impl(rule_id, text)


def required_facts(ruleset: CompiledRuleset) -> frozenset[str]:
    """Every fact name read by the enabled rules of ``ruleset``.

    The evaluator reads this set. The HTTP response carries every feature
    and built-in fact in it, with ``null`` for a missing value (PS 8.2).

    Notes
    -----
    Pure. Event fields (``event.*``) are included for evaluation and omitted
    from the HTTP facts map.
    """
    from app.compiler.compiler import required_facts as _impl

    return _impl(ruleset)


# ===========================================================================
# Member 3 -- Features (app/features/)
# ===========================================================================

@runtime_checkable
class FeatureEngineProtocol(Protocol):
    """The feature engine's public surface, as called by the engine."""

    def compute_facts(
        self,
        event: Event,
        state: SessionState,
        required: frozenset[str],
    ) -> FactsMap:
        """Compute the facts that ``required`` names, for ``event``.

        Parameters
        ----------
        event:
            The event being processed. Facts that read the current event
            (event fields, ``txn.hour``, ``counterparty.is_new``) see this
            event.
        state:
            The session state *before* this event is committed to history.
            The history it contains holds every valid, non-duplicated event
            already processed in this night, in seq order.
        required:
            The fact names to compute. Only these are computed; anything not
            in this set is left out of the response.

        Returns
        -------
        FactsMap
            Fact name -> value. A fact that cannot be computed is present
            with the value ``None`` (missing), not absent.

        Raises
        ------
        Nothing. Missing values are data, not errors.

        Notes
        -----
        **Must not mutate** ``state``. The engine owns all banking state
        mutations; the feature engine is a read-only calculator.
        """
        ...


def compute_facts(
    event: Event,
    state: SessionState,
    required: frozenset[str],
) -> FactsMap:
    """Compute facts. Module-level convenience wrapper.

    Delegates to :func:`app.features.features.compute_facts`.
    """
    from app.features.features import compute_facts as _impl

    return _impl(event, state, required)


def compute_feature(
    name: str,
    event: Event,
    history: list[HistoryEntry],
) -> FactValue:
    """Compute one named feature.

    Parameters
    ----------
    name:
        A feature keyword from the table, e.g. ``f.out_count_10m``.
    event:
        The current event. Features that count the current event read it
        here; the ones that do not ignore it.
    history:
        Every valid, non-duplicated event already processed, in seq order.

    Returns
    -------
    FactValue
        The feature value, or ``None`` when the feature has no value
        ("Missing if there is none").

    Raises
    ------
    UnsupportedFeatureError
        When ``name`` is not a known feature keyword.
    """
    from app.features.features import compute_feature as _impl

    return _impl(name, event, history)


# ===========================================================================
# Member 4 -- Engine (app/engine/)
# ===========================================================================

@runtime_checkable
class RuleEvaluatorProtocol(Protocol):
    """The evaluator's public surface, as called by the engine."""

    def evaluate_condition(
        self,
        condition: CompiledCondition,
        facts: FactsMap,
    ) -> bool:
        """Evaluate a compiled condition against a facts map.

        Parameters
        ----------
        condition:
            The compiled condition tree.
        facts:
            Every fact the ruleset may read, with its value. A fact that is
            missing is present with the value ``None``.

        Returns
        -------
        bool
            True when the condition holds.

        Raises
        ------
        Nothing. Every condition is exactly true or false; there is no third
        value and nothing ever raises (Rule Language 1.3).

        Notes
        -----
        Pure. For every operator except ``is_missing``, a fact that is
        missing, null, or of an unexpected type makes the leaf **false**.
        """
        ...

    def evaluate_ruleset(
        self,
        ruleset: CompiledRuleset,
        facts: FactsMap,
    ) -> RuleEvaluationResult:
        """Evaluate a whole ruleset against a facts map.

        Rules are evaluated in order: lower ``priority`` first, ties broken by
        ``id`` in ascending code-point order. Disabled rules are skipped
        completely.

        Parameters
        ----------
        ruleset:
            The ruleset in force.
        facts:
            The facts map for this event.

        Returns
        -------
        RuleEvaluationResult
            The matched rules in evaluation order, the decision, the reason
            codes and the actions.

        Raises
        ------
        Nothing.

        Notes
        -----
        Pure. Does not mutate any state.
        """
        ...


def evaluate_condition(condition: CompiledCondition, facts: FactsMap) -> bool:
    """Evaluate one condition. Module-level convenience wrapper.

    Delegates to :func:`app.engine.evaluator.evaluate_condition`.
    """
    from app.engine.evaluator import evaluate_condition as _impl

    return _impl(condition, facts)


def evaluate_ruleset(
    ruleset: CompiledRuleset,
    facts: FactsMap,
) -> RuleEvaluationResult:
    """Evaluate a whole ruleset. Module-level convenience wrapper.

    Delegates to :func:`app.engine.evaluator.evaluate_ruleset`.
    """
    from app.engine.evaluator import evaluate_ruleset as _impl

    return _impl(ruleset, facts)


class BankingEngineProtocol(Protocol):
    """The banking engine's public surface, as called by the gateway."""

    def decide(
        self,
        event: Event,
        state: SessionState,
    ) -> HTTPResult:
        """Run the full decision pipeline for a money event and apply it.

        The pipeline is the one in Problem Statement 10.2, in order:

        1. Money coming in -- credit the amount, answer ``APPROVE``.
        2. Frozen account -- ``DECLINE`` with ``ACCOUNT_FROZEN``.
        3. Funds -- ``DECLINE`` with ``INSUFFICIENT_FUNDS``.
        4. Rule engine -- evaluate the live ruleset.
        5. Hold capacity -- if this hour's capacity is used up, the decision
           becomes ``APPROVE`` with ``HOLD_CAPACITY_EXCEEDED``.
        6. Freeze -- if the final decision is ``DECLINE``, consider every
           evaluated, matched ``DECLINE`` rule with ``freeze=True``.
        7. Apply and store -- apply the money effect, set ``balance_after``
           and store the response under its ``seq``.

        Parameters
        ----------
        event:
            The money event being processed.
        state:
            The live session state. **This call may mutate it**: it is the
            banking boundary for balance and freeze mutations on money
            events.

        Returns
        -------
        HTTPResult
            The response to send, with the balance, the facts and the
            explanation.

        Raises
        ------
        UnknownAccountError
            When the event's account is not in the session's accounts.

        Notes
        -----
        The gateway is responsible for storing the returned response under
        its ``seq``; this call applies the money effect and returns the body.
        The gateway constructs initial account state from the opening balances.
        """
        ...

    def apply_verdict(
        self,
        event: Event,
        state: SessionState,
    ) -> HTTPResult:
        """Apply an ``ANALYST_VERDICT`` event.

        The verdict names an earlier event by ``ref_seq``. If that event's
        stored decision was ``HOLD`` and the hold is still open:

        * ``FRAUD`` returns the reserved amount to the sender (released).
        * ``LEGIT`` turns the reservation into a final debit (captured), and
          on an INTERNAL transfer credits the receiving account.

        In every other case the verdict has no money effect (Problem
        Statement 10.4).

        Parameters
        ----------
        event:
            The verdict event.
        state:
            The live session state. May be mutated.

        Returns
        -------
        HTTPResult
            The response to send. A verdict is not a money event, so the
            response is the plain ``ACK``.

        Raises
        ------
        Nothing.

        Notes
        -----
        A ``FRAUD`` verdict on a ``TRANSFER`` also tells the bank that the
        payee (``counterparty.account_id``) is a fraudster, whatever the
        decision on that transfer was. From then on
        ``counterparty.confirmed_fraud`` is true for every transfer to that
        payee.
        """
        ...


def decide(event: Event, state: SessionState) -> HTTPResult:
    """Run the decision pipeline. Module-level convenience wrapper.

    Delegates to :func:`app.engine.banking.decide`.
    """
    from app.engine.banking import decide as _impl

    return _impl(event, state)


def apply_verdict(event: Event, state: SessionState) -> HTTPResult:
    """Apply an analyst verdict. Module-level convenience wrapper.

    Delegates to :func:`app.engine.banking.apply_verdict`.
    """
    from app.engine.banking import apply_verdict as _impl

    return _impl(event, state)


# ===========================================================================
# Member 1 -- Gateway (app/gateway/)
# ===========================================================================

@runtime_checkable
class GatewayProtocol(Protocol):
    """The gateway's public surface, as used by the FastAPI app."""

    async def handle_event(self, event: Event) -> HTTPResult:
        """Handle one incoming event.

        The gateway is the **sole owner** of event sequencing, response
        caching and committing events to history.

        Parameters
        ----------
        event:
            The validated event.

        Returns
        -------
        HTTPResult
            The response to send.

        Raises
        ------
        Nothing. Every expected condition is expressed as an ``HTTPResult``
            with an error code, so the route handler never has to translate
            exceptions.

        Notes
        -----
        Only one event may mutate a session at a time; different sessions
        proceed concurrently. A pending request must never block the arrival
        of a missing sequence number. Identical pending deliveries await
        the same result, including its original HTTP status.
        """
        ...

    def get_state(self, session_id: str) -> SessionState | None:
        """The live state of a session, or ``None`` if it is unknown."""
        ...


async def handle_event(event: Event) -> HTTPResult:
    """Handle one incoming event. Module-level convenience wrapper.

    Delegates to :func:`app.gateway.service.handle_event`.
    """
    from app.gateway.service import handle_event as _impl

    return await _impl(event)


# ===========================================================================
# Shared vocabulary used by more than one module
# ===========================================================================

#: The decision a rule outcome may carry, for convenience at the call sites.
RULE_DECISION_VALUES: tuple[Decision, ...] = (Decision.APPROVE, Decision.HOLD, Decision.DECLINE)

#: The reason codes a rule outcome may carry, for convenience at the call sites.
RULE_REASON_VALUES: tuple[ReasonCode, ...] = (
    ReasonCode.ACCOUNT_TAKEOVER,
    ReasonCode.MULE_ACTIVITY,
    ReasonCode.SOCIAL_ENGINEERING_SCAM,
    ReasonCode.CARD_TESTING,
    ReasonCode.DORMANT_REACTIVATION,
    ReasonCode.NONE,
)

__all__ = [
    "BankingEngineProtocol",
    "CompilerProtocol",
    "FeatureEngineProtocol",
    "GatewayProtocol",
    "RULE_DECISION_VALUES",
    "RULE_REASON_VALUES",
    "RuleEvaluatorProtocol",
    "apply_verdict",
    "compile_rule_text",
    "compile_ruleset",
    "compute_facts",
    "compute_feature",
    "decide",
    "evaluate_condition",
    "evaluate_ruleset",
    "handle_event",
    "required_facts",
]
