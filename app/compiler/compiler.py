"""English -> AST rule compiler. **Owner: Member 2.**

Turns the spoken English of a rule into an exact rule: a condition tree, an
outcome and a stop flag (Rule Language 1.1).

This module is Phase 0's skeleton. The signatures, the contracts and the
ownership are fixed here; the parsing itself is Member 2's job. Every
unimplemented entry point raises ``NotImplementedError`` and never returns a
made-up rule.

Responsibilities
----------------
* English-to-AST compilation.
* Keyword mapping (Rule Language section 2).
* Operator extraction (Rule Language 1.4).
* Nested conditions: ``all`` / ``any`` / ``not`` (Rule Language 1.3).
* AST validation.
* Compilation failure reporting (``CompilationFailedError``).
* Required fact extraction.

Contract
--------
* **Pure.** Reads a :class:`~app.core.models.RawRuleset`, returns a
  :class:`~app.core.models.CompiledRuleset`. Never mutates its input and
  never touches session or banking state.
* **Never raises** anything other than
  :class:`~app.core.exceptions.CompilationFailedError`.
* Compiling counts towards the 8-second request budget (Rule Language 1.8).
* Must not import ``app.gateway``, ``app.features`` or ``app.engine``.

Rule Language requirements this module must honour
--------------------------------------------------
* The wording is free but the meaning is fixed. Only the outcome and stop
  flag have a fixed vocabulary; conditions are expressed through the keyword
  table.
* "There are no feature declarations. Every feature of the contest is a
  keyword of the table, and a rule reads it by that keyword like any other
  fact." (Rule Language 1.1)
* A rule may, on purpose, mention something the keyword table does not
  define. Such a rule reads a **missing** fact; it is not a compilation
  failure (Rule Language 1.1, 1.6 item 5).
* At most 5 levels of nesting (Rule Language 1.1).
"""

from __future__ import annotations

from app.core.constants import MAX_CONDITION_DEPTH
from app.core.exceptions import CompilationFailedError
from app.core.models import (
    CompiledCondition,
    CompiledRule,
    CompiledRuleset,
    RawRuleset,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compile_ruleset(raw: RawRuleset) -> CompiledRuleset:
    """Compile a whole ruleset into an exact ruleset.

    Parameters
    ----------
    raw:
        The ruleset exactly as it arrived on the wire. Its ``version``,
        ``default`` and each rule's ``id``/``priority``/``enabled`` are
        already structured; only the English ``text`` needs compiling.

    Returns
    -------
    CompiledRuleset
        The compiled rules in evaluation order (lower ``priority`` first,
        ties broken by ``id`` ascending), plus the union of the facts read by
        the enabled rules.

    Raises
    ------
    CompilationFailedError
        When any rule's English cannot be turned into an exact rule. The
        caller answers 422 and keeps the previous ruleset in force.

    Notes
    -----
    Pure. Does not mutate ``raw``.
    """
    raise NotImplementedError(
        "compile_ruleset is not implemented yet (Member 2 / Phase 1). "
        "See docs/CONTRACTS.md#compiler for the contract."
    )


def compile_rule_text(rule_id: str, text: str) -> CompiledRule:
    """Compile one rule's English text into an exact rule.

    Parameters
    ----------
    rule_id:
        The rule's id. Used in error messages; never mentioned in the text.
    text:
        The whole rule in one piece of natural English: its condition, its
        outcome and its stop flag.

    Returns
    -------
    CompiledRule
        The compiled rule. ``priority`` and ``enabled`` default to ``0`` and
        ``True``; the caller overwrites them with the wire values.

    Raises
    ------
    CompilationFailedError
        When the text cannot be compiled. ``rule_id`` and ``details`` on the
        exception carry the diagnosis.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "compile_rule_text is not implemented yet (Member 2 / Phase 1). "
        "See docs/CONTRACTS.md#compiler for the contract."
    )


def required_facts(ruleset: CompiledRuleset) -> frozenset[str]:
    """Every fact name read by the enabled rules of ``ruleset``.

    Parameters
    ----------
    ruleset:
        The compiled ruleset.

    Returns
    -------
    frozenset[str]
        The fact names, e.g. ``{"f.mins_since_sim_swap",
        "counterparty.is_new", "event.amount"}``.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. The gateway uses this to decide which facts to ask the feature
    engine for. Event fields are part of the set (the evaluator needs them)
    but are **not** echoed in the HTTP ``facts`` response.
    """
    raise NotImplementedError(
        "required_facts is not implemented yet (Member 2 / Phase 1). "
        "See docs/CONTRACTS.md#compiler for the contract."
    )


# ---------------------------------------------------------------------------
# Internal helpers (skeletons -- Member 2 owns the implementation)
# ---------------------------------------------------------------------------

def parse_condition(text: str) -> CompiledCondition:
    """Parse the condition part of a rule's text into a condition tree.

    Parameters
    ----------
    text:
        The condition, in the desk's own words.

    Returns
    -------
    CompiledCondition
        The tree of leaves and ``all``/``any``/``not`` groups.

    Raises
    ------
    CompilationFailedError
        When the condition cannot be parsed, or nests deeper than
        :data:`~app.core.constants.MAX_CONDITION_DEPTH`.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "parse_condition is not implemented yet (Member 2 / Phase 1)."
    )


def parse_outcome(text: str) -> tuple:
    """Parse the outcome part of a rule's text.

    Parameters
    ----------
    text:
        The outcome, in the desk's own words.

    Returns
    -------
    tuple
        ``(decision, reason, freeze)`` where ``decision`` is a
        :class:`~app.core.constants.Decision`, ``reason`` a
        :class:`~app.core.constants.ReasonCode` and ``freeze`` a bool.

    Raises
    ------
    CompilationFailedError
        When the outcome cannot be parsed. The outcome vocabulary is fixed:
        "approve it", "hold it (for the analysts)", "decline it", the fraud
        reason names, "freeze the account" and the two stop words.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "parse_outcome is not implemented yet (Member 2 / Phase 1)."
    )


def parse_stop_flag(text: str) -> bool:
    """Parse the stop flag of a rule's text.

    Parameters
    ----------
    text:
        The whole rule text.

    Returns
    -------
    bool
        True for "don't check any further rules", False for "keep checking
        the rest". The stop flag is always said (Rule Language 1.2).

    Raises
    ------
    CompilationFailedError
        When neither form is present.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "parse_stop_flag is not implemented yet (Member 2 / Phase 1)."
    )


def validate_condition(condition: CompiledCondition) -> None:
    """Validate a compiled condition tree.

    Checks that every leaf names a keyword of the table, that the operator
    matches the kind of value it is given, and that the nesting depth is at
    most :data:`~app.core.constants.MAX_CONDITION_DEPTH`.

    Parameters
    ----------
    condition:
        The tree to validate.

    Returns
    -------
    None

    Raises
    ------
    CompilationFailedError
        When the tree is invalid.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "validate_condition is not implemented yet (Member 2 / Phase 1)."
    )


def extract_facts(condition: CompiledCondition) -> frozenset[str]:
    """Collect every fact name a condition tree reads.

    Parameters
    ----------
    condition:
        The tree to walk.

    Returns
    -------
    frozenset[str]
        The fact names, including those of nested leaves.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    raise NotImplementedError(
        "extract_facts is not implemented yet (Member 2 / Phase 1)."
    )


__all__ = [
    "compile_rule_text",
    "compile_ruleset",
    "extract_facts",
    "parse_condition",
    "parse_outcome",
    "parse_stop_flag",
    "required_facts",
    "validate_condition",
]
