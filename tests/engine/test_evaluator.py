"""Unit tests for app.engine.evaluator."""

from __future__ import annotations

from app.core.constants import ConditionKind, Decision, Operator, ReasonCode
from app.core.models import (
    CompiledCondition,
    CompiledOutcome,
    CompiledRule,
    CompiledRuleset,
)
from app.engine.evaluator import (
    build_explanation,
    compare_values,
    evaluate_condition,
    evaluate_leaf,
    evaluate_ruleset,
)


def _leaf(fact: str, op: Operator, value: object = None) -> CompiledCondition:
    return CompiledCondition(
        kind=ConditionKind.LEAF,
        fact=fact,
        op=op,
        value=value,
    )


def test_compare_values_strict_equality_and_types() -> None:
    assert compare_values(Operator.EQ, "NPSB", "NPSB") is True
    assert compare_values(Operator.EQ, "NPSB", "npsb") is False
    assert compare_values(Operator.EQ, "NPSB ", "NPSB") is False
    assert compare_values(Operator.NEQ, "NPSB", "BEFTN") is True

    # Booleans are not numbers in strict JSON typing.
    assert compare_values(Operator.EQ, True, 1) is False
    assert compare_values(Operator.NEQ, True, 1) is False
    assert compare_values(Operator.EQ, True, True) is True
    assert compare_values(Operator.EQ, "1", 1) is False


def test_compare_values_numeric_and_large_ints() -> None:
    big = 10_000_000_000
    assert compare_values(Operator.GT, big, 9_999_999_999) is True
    assert compare_values(Operator.GTE, 50000, 50000) is True
    assert compare_values(Operator.LT, 49999, 50000) is True
    assert compare_values(Operator.LTE, 60, 60) is True

    assert compare_values(Operator.GT, True, 0) is False
    assert compare_values(Operator.GTE, "60", 60) is False


def test_compare_values_in_and_not_in() -> None:
    assert compare_values(Operator.IN, "NPSB", ["NPSB", "RTGS"]) is True
    assert compare_values(Operator.IN, "BEFTN", ["NPSB", "RTGS"]) is False
    assert compare_values(Operator.IN, True, [1, "true"]) is False
    assert compare_values(Operator.IN, "x", []) is False

    assert compare_values(Operator.NOT_IN, "BEFTN", ["NPSB", "RTGS"]) is True
    assert compare_values(Operator.NOT_IN, "NPSB", ["NPSB", "RTGS"]) is False
    assert compare_values(Operator.NOT_IN, 1, [True]) is True
    assert compare_values(Operator.NOT_IN, "x", []) is True


def test_compare_values_contains_any_nfc_and_empty_strings() -> None:
    # "café" in NFD vs NFC
    nfd_memo = "URGENT CAFE\u0301 BONUS"
    assert compare_values(Operator.CONTAINS_ANY, nfd_memo, ["caf\u00e9"]) is True
    assert compare_values(Operator.CONTAINS_ANY, "invest bonus", ["lotto", "bonus"]) is True
    assert compare_values(Operator.CONTAINS_ANY, "salary", ["bonus"]) is False
    assert compare_values(Operator.CONTAINS_ANY, "salary", []) is False
    assert compare_values(Operator.CONTAINS_ANY, "salary", [""]) is True
    assert compare_values(Operator.CONTAINS_ANY, "", [""]) is True
    assert compare_values(Operator.CONTAINS_ANY, 123, ["123"]) is False


def test_missing_values_and_is_missing() -> None:
    assert compare_values(Operator.IS_MISSING, None, "ignored") is True
    assert compare_values(Operator.IS_MISSING, "", None) is False
    assert compare_values(Operator.IS_MISSING, 0, None) is False
    assert compare_values(Operator.IS_MISSING, False, None) is False

    for op in (
        Operator.EQ,
        Operator.NEQ,
        Operator.GT,
        Operator.GTE,
        Operator.LT,
        Operator.LTE,
        Operator.IN,
        Operator.NOT_IN,
        Operator.CONTAINS_ANY,
    ):
        assert compare_values(op, None, "anything") is False

    # A surrounding NOT turns a missing NEQ leaf (False) into True.
    cond = CompiledCondition(
        kind=ConditionKind.NOT,
        children=[_leaf("f.mins_since_sim_swap", Operator.NEQ, 10)],
    )
    assert evaluate_condition(cond, {"f.mins_since_sim_swap": None}) is True


def test_evaluate_condition_all_any_not() -> None:
    assert evaluate_condition(CompiledCondition(kind=ConditionKind.ALL, children=[]), {}) is True
    assert evaluate_condition(CompiledCondition(kind=ConditionKind.ANY, children=[]), {}) is False

    cond = CompiledCondition(
        kind=ConditionKind.ALL,
        children=[
            _leaf("f.mins_since_sim_swap", Operator.LTE, 60),
            _leaf("counterparty.is_new", Operator.EQ, True),
            CompiledCondition(
                kind=ConditionKind.ANY,
                children=[
                    _leaf("event.amount", Operator.GTE, 50000),
                    _leaf("f.out_count_10m", Operator.GTE, 1),
                ],
            ),
        ],
    )
    facts = {
        "f.mins_since_sim_swap": 15,
        "counterparty.is_new": True,
        "event.amount": 15000,
        "f.out_count_10m": 0,
    }
    assert evaluate_condition(cond, facts) is False

    facts["f.out_count_10m"] = 1
    assert evaluate_condition(cond, facts) is True


def test_evaluate_ruleset_priority_tie_break_stop_and_event_stripping() -> None:
    r_disabled = CompiledRule(
        id="R-00",
        priority=1,
        enabled=False,
        when=_leaf("f.x", Operator.EQ, 1),
        then=CompiledOutcome(decision=Decision.DECLINE, reason=ReasonCode.CARD_TESTING),
        stop=True,
        required_facts=frozenset({"f.x"}),
    )
    r_b = CompiledRule(
        id="R-B",
        priority=10,
        enabled=True,
        when=_leaf("f.x", Operator.EQ, 1),
        then=CompiledOutcome(decision=Decision.DECLINE, reason=ReasonCode.MULE_ACTIVITY),
        stop=False,
        required_facts=frozenset({"f.x"}),
    )
    r_a = CompiledRule(
        id="R-A",
        priority=10,
        enabled=True,
        when=_leaf("f.x", Operator.EQ, 1),
        then=CompiledOutcome(decision=Decision.HOLD, reason=ReasonCode.ACCOUNT_TAKEOVER),
        stop=False,
        required_facts=frozenset({"f.x"}),
    )
    r_c = CompiledRule(
        id="R-C",
        priority=20,
        enabled=True,
        when=_leaf("event.amount", Operator.GTE, 100),
        then=CompiledOutcome(decision=Decision.APPROVE, reason=ReasonCode.ACCOUNT_TAKEOVER),
        stop=True,
        required_facts=frozenset({"event.amount"}),
    )
    ruleset = CompiledRuleset(
        version="R-1",
        default=CompiledOutcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
        rules=[r_b, r_disabled, r_c, r_a],
        required_facts=frozenset({"f.x", "event.amount"}),
    )

    result = evaluate_ruleset(ruleset, {"f.x": 1, "event.amount": 500})
    # R-A comes before R-B on tie-break, R-C runs after R-B because stop=False
    assert result.matched_rules == ["R-A", "R-B", "R-C"]
    assert [rule.rule_id for rule in result.rule_results] == ["R-A", "R-B", "R-C"]
    assert result.decision == Decision.DECLINE
    assert result.reason_codes == [ReasonCode.MULE_ACTIVITY]
    # event.* must never be echoed in result.facts
    assert result.facts == {"f.x": 1}
    assert result.explanation == (
        "DECLINE by R-A, R-B, R-C (MULE_ACTIVITY); facts: f.x=1."
    )


def test_winning_reasons_preserve_first_occurrence_order() -> None:
    outcomes = [
        (Decision.HOLD, ReasonCode.CARD_TESTING),
        (Decision.DECLINE, ReasonCode.MULE_ACTIVITY),
        (Decision.APPROVE, ReasonCode.NONE),
        (Decision.DECLINE, ReasonCode.ACCOUNT_TAKEOVER),
        (Decision.DECLINE, ReasonCode.MULE_ACTIVITY),
        (Decision.DECLINE, ReasonCode.DORMANT_REACTIVATION),
    ]
    ruleset = CompiledRuleset(
        version="R-1",
        default=CompiledOutcome(decision=Decision.HOLD, reason=ReasonCode.NONE),
        rules=[
            CompiledRule(
                id=f"R-{index}", priority=index, enabled=True,
                when=CompiledCondition(kind="all", children=[]),
                then=CompiledOutcome(decision=decision, reason=reason),
                stop=index == 4,
            )
            for index, (decision, reason) in enumerate(outcomes)
        ],
    )
    result = evaluate_ruleset(ruleset, {})
    assert result.decision == Decision.DECLINE
    assert result.matched_rules == ["R-0", "R-1", "R-2", "R-3", "R-4"]
    assert result.reason_codes == [ReasonCode.MULE_ACTIVITY, ReasonCode.ACCOUNT_TAKEOVER]


def test_evaluate_ruleset_stop_halts_later_rules_and_default_when_none_match() -> None:
    r_stop = CompiledRule(
        id="R-1",
        priority=5,
        enabled=True,
        when=_leaf("f.flag", Operator.EQ, True),
        then=CompiledOutcome(
            decision=Decision.DECLINE,
            reason=ReasonCode.ACCOUNT_TAKEOVER,
            freeze=True,
        ),
        stop=True,
        required_facts=frozenset({"f.flag"}),
    )
    r_later = CompiledRule(
        id="R-2",
        priority=10,
        enabled=True,
        when=_leaf("f.later", Operator.EQ, True),
        then=CompiledOutcome(decision=Decision.HOLD, reason=ReasonCode.MULE_ACTIVITY),
        stop=False,
        required_facts=frozenset({"f.later"}),
    )
    ruleset = CompiledRuleset(
        version="R-1",
        default=CompiledOutcome(decision=Decision.HOLD, reason=ReasonCode.CARD_TESTING),
        rules=[r_stop, r_later],
        required_facts=frozenset({"f.flag", "f.later"}),
    )

    matched = evaluate_ruleset(ruleset, {"f.flag": True, "f.later": True})
    assert matched.matched_rules == ["R-1"]
    assert [rule.rule_id for rule in matched.rule_results] == ["R-1"]
    assert matched.decision == Decision.DECLINE
    assert matched.facts == {"f.flag": True, "f.later": True}

    continued = evaluate_ruleset(ruleset, {"f.flag": False, "f.later": True})
    assert continued.matched_rules == ["R-2"]
    assert continued.reason_codes == [ReasonCode.MULE_ACTIVITY]

    no_match = evaluate_ruleset(ruleset, {"f.flag": False, "f.later": None})
    assert no_match.matched_rules == []
    assert no_match.decision == Decision.HOLD
    assert no_match.reason_codes == [ReasonCode.CARD_TESTING]
    assert build_explanation(no_match) == (
        "HOLD by default (CARD_TESTING); facts: f.flag=false, f.later=null."
    )
