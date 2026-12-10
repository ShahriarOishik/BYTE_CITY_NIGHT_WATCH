"""Deterministic condition and ruleset evaluation. **Owner: Member 4.**

Runs the live ruleset against one event and reports what matched.

Responsibilities
----------------
* Deterministic condition evaluation.
* Rule priorities and stop flags.
* Building the response's decision, reason codes, actions and explanation.

Contract
--------
* **Pure.** Never mutates any state. The banking engine owns all mutations.
* Deterministic: the same ruleset and the same facts always give the same
  result, with no time or randomness involved.
* Every condition is exactly **true or false**. There is no third value and
  nothing ever raises (Rule Language 1.3).
* Must not import ``app.gateway``.
"""

from __future__ import annotations

import unicodedata

from app.core.constants import ConditionKind, Decision, EVENT_FACT_PREFIX, Operator
from app.core.models import (
    CompiledCondition,
    CompiledRuleset,
    FactsMap,
    RuleEvaluationResult,
    RuleResult,
)

# Official decision order for multiple matches. See OPEN_QUESTIONS.md Q1–Q3.
_DECISION_SEVERITY = {Decision.APPROVE: 0, Decision.HOLD: 1, Decision.DECLINE: 2}


def _is_number(value: object) -> bool:
    """Return True when value is an int or float, excluding bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same_json_type(left: object, right: object) -> bool:
    """Return True when left and right share the same strict JSON scalar type."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool)
    if _is_number(left) or _is_number(right):
        return _is_number(left) and _is_number(right)
    if isinstance(left, str) or isinstance(right, str):
        return isinstance(left, str) and isinstance(right, str)
    return left is not None and right is not None and type(left) is type(right)


def _json_equal(left: object, right: object) -> bool:
    """Strict JSON equality: booleans are not numbers; strings are exact."""
    return _same_json_type(left, right) and left == right


def _format_fact_value(value: object) -> str:
    """Format a fact value for human-readable explanations."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def evaluate_condition(condition: CompiledCondition, facts: FactsMap) -> bool:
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
    Nothing.

    Notes
    -----
    Pure. Deterministic.
    """
    kind = condition.kind
    if kind == ConditionKind.LEAF:
        return evaluate_leaf(condition, facts)
    if kind == ConditionKind.ALL:
        return all(evaluate_condition(child, facts) for child in condition.children)
    if kind == ConditionKind.ANY:
        return any(evaluate_condition(child, facts) for child in condition.children)
    if kind == ConditionKind.NOT:
        if not condition.children:
            return False
        return not evaluate_condition(condition.children[0], facts)
    return False


def evaluate_ruleset(
    ruleset: CompiledRuleset,
    facts: FactsMap,
) -> RuleEvaluationResult:
    """Evaluate a whole ruleset against a facts map.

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
        codes, the actions, the facts and the explanation.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. Deterministic. Does not mutate any state.
    ``event.*`` fields are stripped from ``result.facts`` so they are never
    echoed in the HTTP response (AGENTS.md section 4).
    """
    public_facts: FactsMap = {
        key: value
        for key, value in facts.items()
        if not key.startswith(f"{EVENT_FACT_PREFIX}.")
    }
    matched_rules: list[str] = []
    rule_results: list[RuleResult] = []

    for rule in ruleset.enabled_rules():
        rule_facts: FactsMap = {
            name: facts.get(name, None) for name in rule.required_facts
        }
        matched = evaluate_condition(rule.when, facts)
        rule_results.append(
            RuleResult(
                rule_id=rule.id,
                matched=matched,
                outcome=rule.then if matched else None,
                facts=rule_facts,
            )
        )
        if matched:
            matched_rules.append(rule.id)
            if rule.stop:
                break

    outcomes = [rule.outcome for rule in rule_results if rule.outcome is not None]
    if not outcomes:
        outcomes = [ruleset.default]
    decision = max(
        (outcome.decision for outcome in outcomes), key=_DECISION_SEVERITY.__getitem__
    )
    reason_codes = list(dict.fromkeys(
        outcome.reason for outcome in outcomes if outcome.decision == decision
    ))
    result = RuleEvaluationResult(
        matched_rules=matched_rules,
        decision=decision,
        reason_codes=reason_codes,
        actions=[],
        facts=public_facts,
        explanation="",
        rule_results=rule_results,
    )
    result.explanation = build_explanation(result)
    return result


def evaluate_leaf(condition: CompiledCondition, facts: FactsMap) -> bool:
    """Evaluate a single comparison.

    Parameters
    ----------
    condition:
        A leaf node with ``fact``, ``op`` and ``value`` set.
    facts:
        The facts map.

    Returns
    -------
    bool
        True when the comparison holds.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure.
    """
    if condition.fact is None or condition.op is None:
        return False
    fact_value = facts.get(condition.fact, None)
    return compare_values(condition.op, fact_value, condition.value)


def compare_values(
    op: Operator,
    fact_value: object,
    expected: object,
) -> bool:
    """Compare a fact value with the value a rule gives.

    Parameters
    ----------
    op:
        The operator.
    fact_value:
        The fact's value. ``None`` means missing or null.
    expected:
        The value from the rule.

    Returns
    -------
    bool
        The result of the comparison, using the strict typing rules of
        Rule Language 1.4.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. Always returns ``False`` for missing, null, or type-mismatched
    facts on every operator except ``is_missing``.
    """
    if op == Operator.IS_MISSING:
        return fact_value is None

    if fact_value is None:
        return False

    if op == Operator.EQ:
        return _json_equal(fact_value, expected)

    if op == Operator.NEQ:
        return _same_json_type(fact_value, expected) and fact_value != expected

    if op in (Operator.GT, Operator.GTE, Operator.LT, Operator.LTE):
        if not (_is_number(fact_value) and _is_number(expected)):
            return False
        if op == Operator.GT:
            return fact_value > expected  # type: ignore[operator]
        if op == Operator.GTE:
            return fact_value >= expected  # type: ignore[operator]
        if op == Operator.LT:
            return fact_value < expected  # type: ignore[operator]
        return fact_value <= expected  # type: ignore[operator]

    if op in (Operator.IN, Operator.NOT_IN):
        if not isinstance(expected, (list, tuple)):
            return False
        found = any(_json_equal(fact_value, item) for item in expected)
        return found if op == Operator.IN else not found

    if op == Operator.CONTAINS_ANY:
        if not isinstance(fact_value, str) or not isinstance(expected, (list, tuple)):
            return False
        if not expected:
            return False
        fact_norm = unicodedata.normalize("NFC", fact_value).lower()
        for item in expected:
            if isinstance(item, str):
                item_norm = unicodedata.normalize("NFC", item).lower()
                if item_norm in fact_norm:
                    return True
        return False

    return False


def build_explanation(result: RuleEvaluationResult) -> str:
    """Build the human-readable explanation of a decision.

    Parameters
    ----------
    result:
        The evaluation result.

    Returns
    -------
    str
        The explanation, for example
        ``"HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts:
        f.mins_since_sim_swap=15, counterparty.is_new=true."``

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. The explanation is required on every money event but is not
    scored (Problem Statement 8.2).
    """
    reasons = ", ".join(code.value for code in result.reason_codes) or "NONE"
    if result.matched_rules:
        source = ", ".join(result.matched_rules)
    else:
        source = "default"

    if result.facts:
        facts_str = ", ".join(
            f"{key}={_format_fact_value(value)}" for key, value in result.facts.items()
        )
        return f"{result.decision.value} by {source} ({reasons}); facts: {facts_str}."
    return f"{result.decision.value} by {source} ({reasons})."


__all__ = [
    "build_explanation",
    "compare_values",
    "evaluate_condition",
    "evaluate_leaf",
    "evaluate_ruleset",
]
