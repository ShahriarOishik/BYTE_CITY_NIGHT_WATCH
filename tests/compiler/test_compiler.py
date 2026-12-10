from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.compiler.compiler import (
    compile_rule_text,
    compile_ruleset,
    extract_facts,
    parse_condition,
    parse_outcome,
    parse_stop_flag,
    required_facts,
    validate_condition,
)
from app.core.constants import Decision, Operator, ReasonCode
from app.core.exceptions import CompilationFailedError
from app.core.models import (
    CompiledCondition,
    CompiledOutcome,
    CompiledRule,
    RawRuleset,
)


NIGHT_0_RULE = (
    "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer "
    "to a payee they have never paid before, and on top of both of those either the "
    "amount is 50000 Taka or more or the account has already sent 1 or more outgoing "
    "payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 "
    "minutes before this one, then decline it as an account takeover, freeze the "
    "account, and don't check any further rules."
)


def leaf(fact: str, op: Operator, value: object = None) -> CompiledCondition:
    """Build an expected comparison node for an AST assertion."""
    return CompiledCondition(kind="leaf", fact=fact, op=op, value=value)


def test_night_zero_rule_compiles_to_nested_ast() -> None:
    rule = compile_rule_text("R-ATO-02", NIGHT_0_RULE)

    assert rule.then == CompiledOutcome(
        decision=Decision.DECLINE,
        reason=ReasonCode.ACCOUNT_TAKEOVER,
        freeze=True,
    )
    assert rule.stop is True
    assert rule.when == CompiledCondition(kind="all", children=[
        leaf("f.mins_since_sim_swap", Operator.LTE, 60),
        leaf("counterparty.is_new", Operator.EQ, True),
        CompiledCondition(kind="any", children=[
            leaf("event.amount", Operator.GTE, 50000),
            leaf("f.out_count_10m", Operator.GTE, 1),
        ]),
    ])
    assert rule.required_facts == {
        "f.mins_since_sim_swap",
        "counterparty.is_new",
        "event.amount",
        "f.out_count_10m",
    }


def test_night_zero_update_preserves_rephrased_rule_and_compiles_new_rule() -> None:
    path = Path(__file__).resolve().parents[2] / "docs/specifications/Night_Watch_Night_0.json"
    events = [delivery["event"] for delivery in json.loads(path.read_text())["deliveries"]]
    start = next(e["config"]["rules"] for e in events if e["type"] == "SESSION_START")
    update = next(e["rules"] for e in events if e["type"] == "RULES_UPDATE")
    initial = compile_ruleset(RawRuleset.model_validate(start))
    updated = compile_ruleset(RawRuleset.model_validate(update))
    original, new = updated.rules
    assert original.when == initial.rules[0].when
    assert original.then == initial.rules[0].then
    assert original.stop is initial.rules[0].stop is True
    assert new.when == CompiledCondition(kind="all", children=[
        leaf("f.failed_logins_45m", Operator.GTE, 2),
        leaf("f.mins_since_sim_swap", Operator.LTE, 60),
    ])
    assert new.then == CompiledOutcome(decision=Decision.HOLD, reason=ReasonCode.ACCOUNT_TAKEOVER)
    assert new.stop is False


@pytest.mark.parametrize(
    ("text", "operator", "value"),
    [
        ('the amount is 10', Operator.EQ, 10),
        ('the amount is not equal to 10', Operator.NEQ, 10),
        ('the amount is more than 10', Operator.GT, 10),
        ('the amount is at least 10', Operator.GTE, 10),
        ('the amount is less than 10', Operator.LT, 10),
        ('the amount is no more than 10', Operator.LTE, 10),
        ('the rail is one of these: "BD", "RTGS"', Operator.IN, ["BD", "RTGS"]),
        ('the rail is none of these: "BD"', Operator.NOT_IN, ["BD"]),
        ('the memo contains any of these: "cash", "bonus"', Operator.CONTAINS_ANY, ["cash", "bonus"]),
        ('the memo is missing or null', Operator.IS_MISSING, None),
    ],
)
def test_leaf_operator_forms(text: str, operator: Operator, value: object) -> None:
    leaf = parse_condition(text)
    assert leaf.kind == "leaf"
    assert leaf.op is operator
    assert leaf.value == value


def test_quoted_values_are_not_split_or_normalized() -> None:
    leaf = parse_condition('the memo is "keep checking the rest, now"')
    assert leaf.fact == "event.memo"
    assert leaf.value == "keep checking the rest, now"


def test_nested_groups_and_not() -> None:
    condition = parse_condition(
        "all of these: the amount is at least 10, it is not the case that "
        "the memo is missing or null"
    )
    assert condition.kind == "all"
    assert condition.children[1].kind == "not"
    assert extract_facts(condition) == {"event.amount", "event.memo"}


def test_empty_groups_have_documented_shapes() -> None:
    for text, kind in (
        ("all of these:", "all"), ("any one of these:", "any"),
        ("all of an empty list of conditions are met, which is always true", "all"),
        ("any one of an empty list of conditions is met, which is never true", "any"),
    ):
        assert parse_condition(text) == CompiledCondition(kind=kind, children=[])


def test_unknown_fact_compiles_as_stable_opaque_fact() -> None:
    first = parse_condition("the customer's risk score is at least 7")
    second = parse_condition("The customer’s  risk score is missing or null")
    assert first.fact == second.fact == "unknown.customer's risk score"


def test_type_mismatch_is_allowed_but_numeric_shape_is_strict() -> None:
    result = parse_condition("whether the payee is new equals the number 1")
    assert result == leaf("counterparty.is_new", Operator.EQ, 1)
    assert type(result.value) is int

    with pytest.raises(CompilationFailedError):
        parse_condition('the amount is at least "10"')


@pytest.mark.parametrize(
    "text",
    [
        "if the amount is 10, then approve it with no fraud reason",
        "if the amount is 10, approve it and keep checking the rest",
        "if the amount is 10, approve it with no fraud reason and keep checking the rest "
        "and decline it as card testing",
    ],
)
def test_missing_or_duplicate_outcome_parts_fail(text: str) -> None:
    with pytest.raises(CompilationFailedError):
        compile_rule_text("R-BAD", text)


def test_freeze_is_only_valid_for_decline() -> None:
    with pytest.raises(CompilationFailedError):
        compile_rule_text(
            "R-BAD",
            'if the amount is 10, approve it with no fraud reason and freeze the account '
            "and keep checking the rest",
        )


def test_depth_boundary_counts_root_and_leaf() -> None:
    nested = "it is not the case that " * 4 + "the amount is 10"
    validate_condition(parse_condition(nested))
    with pytest.raises(CompilationFailedError, match="nesting exceeds 5"):
        parse_condition("it is not the case that " + nested)


def test_fact_union_uses_enabled_rules_only_and_order_breaks_ties_by_id() -> None:
    raw = RawRuleset.model_validate(
        {
            "version": "R-1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-B",
                    "priority": 10,
                    "enabled": False,
                    "text": "if the memo is missing or null, approve it with no fraud reason and keep checking the rest",
                },
                {
                    "id": "R-A",
                    "priority": 10,
                    "enabled": True,
                    "text": 'if the amount is at least 20, hold it as account takeover and keep checking the rest',
                },
            ],
        }
    )
    before = copy.deepcopy(raw.model_dump())
    compiled = compile_ruleset(raw)
    assert [rule.id for rule in compiled.rules] == ["R-A", "R-B"]
    assert compiled.rules[1].required_facts == {"event.memo"}
    assert compiled.required_facts == {"event.amount"}
    assert raw.model_dump() == before
    assert required_facts(compiled) == {"event.amount"}


def test_invalid_rule_does_not_return_partial_ruleset() -> None:
    raw = RawRuleset.model_validate(
        {
            "version": "R-1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-GOOD",
                    "priority": 1,
                    "enabled": True,
                    "text": 'if the amount is 10, approve it with no fraud reason and keep checking the rest',
                },
                {
                    "id": "R-BAD",
                    "priority": 2,
                    "enabled": True,
                    "text": "this has no outcome",
                },
            ],
        }
    )
    with pytest.raises(CompilationFailedError) as error:
        compile_ruleset(raw)
    assert error.value.rule_id == "R-BAD"
    assert error.value.details


@pytest.mark.parametrize(("text", "fact", "op", "value"), [
    ("the amount is 50000 Taka or more", "event.amount", Operator.GTE, 50000),
    ("the amount is -5 or less", "event.amount", Operator.LTE, -5),
    ("the amount is more than 4294967296", "event.amount", Operator.GT, 4294967296),
    ("the amount is null", "event.amount", Operator.EQ, None),
    ("the amount is one of these: -5, true, null and \"10\"", "event.amount", Operator.IN, [-5, True, None, "10"]),
    ("the amount is none of these: 5 or null", "event.amount", Operator.NOT_IN, [5, None]),
    ("the amount is one of an empty list of values, which is never true", "event.amount", Operator.IN, []),
    ("the amount is none of an empty list of values, which is always true", "event.amount", Operator.NOT_IN, []),
    ("the memo contains any of these, ignoring case: an empty list of strings", "event.memo", Operator.CONTAINS_ANY, []),
    ('the memo contains any of these, ignoring case: "", "বা,ংলা"', "event.memo", Operator.CONTAINS_ANY, ["", "বা,ংলা"]),
    ('the memo is "the sim was swapped"', "event.memo", Operator.EQ, "the sim was swapped"),
    ('the memo is "is missing or null"', "event.memo", Operator.EQ, "is missing or null"),
    (r'the memo equals "A\"b\\"', "event.memo", Operator.EQ, 'A"b\\'),
    ("the age band is 26-35", "event.customer.age_band", Operator.EQ, "26-35"),
    ("aged 60 or more", "event.customer.age_band", Operator.EQ, "60+"),
    ("elderly customers", "event.customer.segment", Operator.EQ, "ELDERLY"),
    ("sent by RTGS", "event.rail", Operator.EQ, "RTGS"),
    ("it's a card payment", "event.type", Operator.EQ, "CARD_TXN"),
    ("their SIM was swapped more than 60 minutes ago", "f.mins_since_sim_swap", Operator.GT, 60),
])
def test_exact_leaf_and_literal_meaning(text: str, fact: str, op: Operator, value: object) -> None:
    actual = parse_condition(text)
    assert actual == leaf(fact, op, value)
    if isinstance(value, list):
        assert list(map(type, actual.value)) == list(map(type, value))


@pytest.mark.parametrize(("subject", "fact"), [
    ("the event type", "event.type"),
    ("the amount in whole Taka", "event.amount"),
    ("the customer's own account", "event.account_id"),
    ("the customer", "event.customer.id"),
    ("the customer's segment", "event.customer.segment"),
    ("the customer's age band", "event.customer.age_band"),
    ("the customer's account age in days", "event.customer.account_age_days"),
    ("days since the customer was last active before tonight", "event.customer.last_active_days"),
    ("the customer's average monthly outgoing amount in Taka", "event.customer.avg_monthly_out"),
    ("the customer's usual city or district", "event.customer.home_geo"),
    ("where this event was made", "event.geo"),
    ("the device used on this event", "event.device_id"),
    ("the transfer rail", "event.rail"),
    ("the free text the customer wrote on this transfer", "event.memo"),
    ("the payee's account", "event.counterparty.account_id"),
    ("the payee's name", "event.counterparty.name"),
    ("the date this customer first paid this payee", "event.counterparty.first_seen"),
    ("the MFS agent who paid the cash out", "event.agent_id"),
    ("the card used", "event.card_id"),
    ("the merchant's id", "event.merchant.id"),
    ("what the merchant sells", "event.merchant.category"),
    ("the merchant's country", "event.merchant.country"),
    ("how the card was used", "event.entry_mode"),
    ("the kind of bill", "event.biller_category"),
    ("who paid the salary", "event.source"),
    ("where the remittance came from", "event.source_country"),
    ("whether the login worked", "event.success"),
    ("the device before the change", "event.old_device_id"),
    ("the device after the change", "event.new_device_id"),
    ("how the password was reset", "event.method"),
    ("the account saved as a payee", "event.beneficiary.account_id"),
    ("the saved payee's bank", "event.beneficiary.bank"),
    ("the saved payee's name", "event.beneficiary.name"),
    ("the seq of the earlier event the verdict is about", "event.ref_seq"),
    ("the analyst's verdict", "event.verdict"),
    ("the payee's bank", "event.counterparty.bank"),
    ("the available account balance", "account.balance"),
    ("the Dhaka hour", "txn.hour"),
    ("whether the event location matches the customer's usual city", "txn.geo_is_home"),
    ("the amount as a percentage of the customer's average monthly outgoing amount", "txn.amount_pct_of_monthly_avg"),
    ("whether this payee is new", "counterparty.is_new"),
    ("how many days since this customer first paid this payee", "counterparty.first_seen_days"),
    ("whether this payee has been confirmed as a fraudster", "counterparty.confirmed_fraud"),
    ("minutes since the customer last added this payee as a beneficiary", "counterparty.mins_since_beneficiary_add"),
    ("the last transfer memo", "f.last_memo"),
    ("the last transfer or MFS cash-out memo", "f.last_out_memo"),
    ("the last password reset method", "f.last_reset_method"),
    ("the new device from the customer's latest device change", "f.new_device"),
    ("minutes since the customer's latest device change", "f.mins_since_device_change"),
    ("minutes since the customer's latest failed login", "f.mins_since_fail"),
    ("minutes since the customer's latest successful login", "f.mins_since_login"),
    ("minutes since the customer's latest password reset", "f.mins_since_reset"),
    ("minutes since the customer's latest SIM swap", "f.mins_since_sim_swap"),
    ("minutes since the last outgoing payment (transfers, MFS cash-outs, card payments or bill payments)", "f.mins_since_out"),
    ("number of failed logins of the same customer in the last 25 minutes", "f.failed_25m"),
    ("number of failed logins on the same device in the last 30 minutes", "f.dev_fail_30m"),
    ("number of card payments on the same card in the last 5 minutes", "f.card_cnt_5m"),
    ("number of card payments on the same card in the last 10 minutes", "f.card_count_10m"),
    ("number of card payments on the same card in the last 15 minutes", "f.card_txn_15m"),
    ("number of card payments on the same card in the last 30 minutes", "f.card_30m"),
    ("largest amount among card payments on the same card in the last 30 minutes", "f.card_max_30m"),
    ("largest amount among card payments on the same card in the last 120 minutes, including this event", "f.card_max_120m"),
    ("number of card payments on the same card for no more than 100 Taka in the last 10 minutes", "f.small_card_10m"),
    ("number of bill payments on the same account in the last 20 minutes", "f.bills_20m"),
    ("number of MFS cash-outs on the same account in the last 10 minutes", "f.cashouts_10m"),
    ("number of MFS cash-outs by the same customer in the last 60 minutes", "f.cash_count_60m"),
    ("largest amount among MFS cash-outs on the same account in the last 45 minutes", "f.cash_max_45m"),
    ("largest amount among transfers from the same account in the last 60 minutes", "f.tr_max_60m"),
    ("number of different agents among MFS cash-outs on the same account in the last 90 minutes, including this event", "f.agents_90m"),
    ("number of different senders to this payee account in the last 15 minutes, including this event", "f.senders_15m"),
    ("number of different senders to this payee account in the last 30 minutes, including this event", "f.cp_senders_30m"),
    ("number of different senders to this payee account in the last 60 minutes, including this event", "f.senders_to_cp_60m"),
    ("number of different senders to this payee account in the last 60 minutes", "f.payers_60m"),
    ("number of distinct devices used for logins by the same customer in the last 60 minutes", "f.devices_60m"),
    ("number of distinct customers among logins or transfers on the same device in the last 60 minutes", "f.dev_people_60m"),
    ("number of transfers or MFS cash-outs on the same device of at least 10000 Taka in the last 60 minutes", "f.dev_big_60m"),
    ("sum of transfers or logins by the same customer in the last 60 minutes", "f.cust_amt_60m"),
    ("sum of transfers from the same account to new payees in the last 90 minutes", "f.out_new_sum_90m"),
    ("number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the last 60 minutes", "f.out_cnt_60m"),
    ("sum of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the last 30 minutes", "f.out_sum_30m"),
    ("sum of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the last 30 minutes, including this event", "f.out_sum_30m_inc"),
])
def test_resolve_distinct_fact_definitions(subject: str, fact: str) -> None:
    assert parse_condition(f"{subject} is missing or null") == leaf(fact, Operator.IS_MISSING)


@pytest.mark.parametrize(("subject", "prefix", "minutes"), [
    ("failed logins of the same customer", "failed_logins", (20, 30, 45, 60)),
    ("outgoing payments (transfers, MFS cash-outs, card payments or bill payments) "
     "of the same account", "out_count", (10, 15, 20, 25, 30)),
])
def test_count_windows(subject: str, prefix: str, minutes: tuple[int, ...]) -> None:
    for window in minutes:
        condition = f"the number of {subject} in the {window} minutes before this event is 3"
        assert parse_condition(condition) == leaf(f"f.{prefix}_{window}m", Operator.EQ, 3)


@pytest.mark.parametrize("minutes", [15, 30, 60, 90])
def test_sum_windows(minutes: int) -> None:
    condition = (
        "the sum of outgoing payments (transfers, MFS cash-outs, card payments or bill "
        f"payments) of the same account in the last {minutes} minutes is at least 5000"
    )
    assert parse_condition(condition) == leaf(f"f.out_sum_{minutes}m", Operator.GTE, 5000)


def test_explicit_exclusion_does_not_select_the_current_event_variant() -> None:
    prefix = "the number of different sending accounts to the same payee in the last 60 minutes"
    assert parse_condition(f"{prefix}, excluding this event is 3") == leaf(
        "f.payers_60m", Operator.EQ, 3,
    )
    assert parse_condition(f"{prefix}, including this event is 3") == leaf(
        "f.senders_to_cp_60m", Operator.EQ, 3,
    )


def test_unsupported_window_stays_missing_without_changing_supported_window() -> None:
    known = "number of failed logins by the same customer in the last 45 minutes"
    unknown = known.replace("45", "47")
    rule = compile_rule_text("R", f"If {known} is at least 2 and {unknown} is missing or null, hold it as card testing, and keep checking the rest.")
    assert rule.when.children == [
        leaf("f.failed_logins_45m", Operator.GTE, 2),
        leaf(f"unknown.{unknown}", Operator.IS_MISSING),
    ]
    assert rule.required_facts == {"f.failed_logins_45m", f"unknown.{unknown}"}


def test_quotes_survive_rule_level_outcome_and_group_parsing() -> None:
    rule = compile_rule_text(
        "R", 'If either the memo is "  then decline it as card testing, or keep checking the rest  " '
        'or the memo is " once that matches and when, বাংলা ", approve it with no fraud reason, '
        "and don’t check any further rules.",
    )
    assert rule.stop is True
    assert rule.when == CompiledCondition(kind="any", children=[
        leaf("event.memo", Operator.EQ, "  then decline it as card testing, or keep checking the rest  "),
        leaf("event.memo", Operator.EQ, " once that matches and when, বাংলা "),
    ])


def test_list_values_do_not_absorb_a_following_condition() -> None:
    actual = parse_condition('both the rail is one of RTGS and NPSB and the amount is at least 10')
    assert actual == CompiledCondition(kind="all", children=[
        leaf("event.rail", Operator.IN, ["RTGS", "NPSB"]),
        leaf("event.amount", Operator.GTE, 10),
    ])


@pytest.mark.parametrize(("heading", "join", "kind"), [
    ("all of these", "and", "all"),
    ("any one of these", "or", "any"),
])
def test_long_flat_conditions_preserve_order_and_facts(heading: str, join: str, kind: str) -> None:
    clauses = [f"the amount is at least {n} Taka" for n in range(1, 551)]
    body = ", ".join(clauses[:-1]) + f", {join} " + clauses[-1]
    rule = compile_rule_text(
        "R-long", f"If {heading}: {body}, approve it with no fraud reason and keep checking the rest.",
    )
    assert rule.when.kind == kind
    assert rule.when.children == [
        leaf("event.amount", Operator.GTE, n) for n in range(1, 551)
    ]
    assert rule.required_facts == {"event.amount"}


def test_negation_inside_spoken_list_does_not_absorb_its_next_sibling() -> None:
    condition = parse_condition(
        "all of these: it is not the case that the memo is missing or null, "
        "and the rail is RTGS"
    )
    assert condition == CompiledCondition(kind="all", children=[
        CompiledCondition(kind="not", children=[leaf("event.memo", Operator.IS_MISSING)]),
        leaf("event.rail", Operator.EQ, "RTGS"),
    ])


def test_negation_can_cover_an_explicitly_grouped_conjunction() -> None:
    compound = CompiledCondition(kind="all", children=[
        leaf("event.memo", Operator.IS_MISSING),
        leaf("event.rail", Operator.EQ, "RTGS"),
    ])
    for grouping in ("both the memo is missing or null and the rail is RTGS",
                     "(the memo is missing or null and the rail is RTGS)"):
        condition = parse_condition(f"all of these: it is not the case that {grouping}")
        assert condition == CompiledCondition(kind="all", children=[
            CompiledCondition(kind="not", children=[compound]),
        ])


@pytest.mark.parametrize("condition", [
    'the memo is "unterminated',
    'the amount is (at least 10',
    'the amount is at least true',
    'the amount is at least 1.5',
    'the amount is at least 50k',
    'the memo contains any of these, ignoring case: "Cash", 1',
    'the amount is 10 and the memo is "verify" or the rail is RTGS',
    'three things: the amount is 10, the rail is RTGS',
    'the amount is at least ten is 42',
    'the amount is missing true',
    'the amount is missing or null true',
    'both the amount is missing or null true and the rail is RTGS',
])
def test_reject_malformed_or_ambiguous_conditions(condition: str) -> None:
    with pytest.raises(CompilationFailedError):
        parse_condition(condition)


def test_outcome_helpers_validate_repeat_phrases() -> None:
    assert parse_outcome("hold it for the analysts as mule activity") == (Decision.HOLD, ReasonCode.MULE_ACTIVITY, False)
    assert parse_stop_flag("and don’t check any further rules") is True
    with pytest.raises(CompilationFailedError):
        parse_outcome("decline it as mule activity and freeze the account and freeze the account")
    with pytest.raises(CompilationFailedError):
        parse_stop_flag("keep checking the rest and don't check any further rules")
    with pytest.raises(CompilationFailedError):
        parse_stop_flag("don't check any further ruleset")


def test_validate_condition_rejects_bad_shape_but_allows_ignored_missing_value() -> None:
    validate_condition(leaf("event.memo", Operator.IS_MISSING, {"ignored": True}))
    with pytest.raises(CompilationFailedError):
        validate_condition(leaf("event.amount", Operator.GTE, True))
    with pytest.raises(CompilationFailedError):
        validate_condition(CompiledCondition(kind="not", children=[]))


def test_ruleset_handles_empty_rules_and_rejects_duplicate_ids() -> None:
    raw = RawRuleset.model_validate({"version": "R", "default": {"decision": "APPROVE", "reason": "NONE"}})
    assert compile_ruleset(raw).required_facts == frozenset()
    rule = {"id": "dup", "enabled": True, "priority": 0,
            "text": "If sent by RTGS, approve it with no fraud reason and keep checking the rest."}
    raw = RawRuleset.model_validate({**raw.model_dump(), "rules": [rule, rule]})
    with pytest.raises(CompilationFailedError, match="duplicate rule ID") as error:
        compile_ruleset(raw)
    assert error.value.rule_id == "dup"


# ---------------------------------------------------------------------------
# Regressions: connectors inside undefined facts, list items, many groups
# ---------------------------------------------------------------------------

_DEVICE_BIG = (
    "the number of transfers or MFS cash-outs from the same device of 10000 Taka "
    "or more in the {} minutes before this one"
)
_HOLD = ", hold it for the analysts as mule activity, and keep checking the rest."


def test_unsupported_window_with_or_in_the_name_stays_one_missing_fact() -> None:
    rule = compile_rule_text("R", f"If {_DEVICE_BIG.format(47)} is at least 1{_HOLD}")
    assert rule.when.kind == "leaf"
    assert rule.when.fact.startswith("unknown.")
    assert (rule.when.op, rule.when.value) == (Operator.GTE, 1)


def test_supported_window_with_or_in_the_name_is_still_the_feature() -> None:
    rule = compile_rule_text("R", f"If {_DEVICE_BIG.format(60)} is at least 1{_HOLD}")
    assert rule.when == leaf("f.dev_big_60m", Operator.GTE, 1)


def test_a_condition_before_an_undefined_fact_is_not_absorbed() -> None:
    rule = compile_rule_text("R", f"If aged 60 or more and the risk score is at least 5{_HOLD}")
    assert rule.when == CompiledCondition(kind="all", children=[
        leaf("event.customer.age_band", Operator.EQ, "60+"),
        leaf("unknown.risk score", Operator.GTE, 5),
    ])


@pytest.mark.parametrize("text", [
    "the amount is one of [1, 2], and aged 60 or more",
    "the amount is one of these: 1, 2, and aged 60 or more",
    "(the amount is one of 1, 2), and aged 60 or more",
])
def test_a_list_does_not_swallow_the_next_condition(text: str) -> None:
    assert parse_condition(text) == CompiledCondition(kind="all", children=[
        leaf("event.amount", Operator.IN, [1, 2]),
        leaf("event.customer.age_band", Operator.EQ, "60+"),
    ])


def test_many_counted_groups_with_either_lists_and_negation_compile() -> None:
    group = (
        'two things: either the amount is at least 5 or the amount is less than 2, '
        'and it is not the case that the rail is one of these: "RTGS", "NPSB"'
    )
    rule = compile_rule_text("R", "If 20 things come together: " + ", ".join([group] * 20) + _HOLD)
    expected_group = CompiledCondition(kind="all", children=[
        CompiledCondition(kind="any", children=[
            leaf("event.amount", Operator.GTE, 5),
            leaf("event.amount", Operator.LT, 2),
        ]),
        CompiledCondition(kind="not", children=[
            leaf("event.rail", Operator.IN, ["RTGS", "NPSB"]),
        ]),
    ])
    assert rule.when == CompiledCondition(kind="all", children=[expected_group] * 20)


_AGE_LIST = "the customer's age band is one of these: aged 26 to 35, aged 60 or more"
_NOT_AGES = CompiledCondition(kind="not", children=[
    leaf("event.customer.age_band", Operator.IN, ["26-35", "60+"]),
])


@pytest.mark.parametrize(("text", "expected"), [
    (f"it is not the case that {_AGE_LIST}", _NOT_AGES),
    (f"all of these: it is not the case that {_AGE_LIST}, the amount is at least 5",
     CompiledCondition(kind="all", children=[_NOT_AGES, leaf("event.amount", Operator.GTE, 5)])),
    (f"both {_AGE_LIST} and the amount is at least 5",
     CompiledCondition(kind="all", children=[
         leaf("event.customer.age_band", Operator.IN, ["26-35", "60+"]),
         leaf("event.amount", Operator.GTE, 5),
     ])),
])
def test_a_group_keeps_the_last_value_of_its_list(text: str, expected: CompiledCondition) -> None:
    assert parse_condition(text) == expected


@pytest.mark.parametrize(("heading", "join", "kind", "group"), [
    ("all of these", "and", "all", "both the amount is at least 5 and the rail is RTGS"),
    ("any one of these", "or", "any", "either the amount is at least 5 or the rail is RTGS"),
])
def test_long_lists_of_groups_compile(heading: str, join: str, kind: str, group: str) -> None:
    body = ", ".join([group] * 59) + f", {join} " + group
    condition = parse_condition(f"{heading}: {body}")
    assert condition.kind == kind
    assert len(condition.children) == 60
    assert {child.kind for child in condition.children} == {kind}


def test_forty_mixed_counted_groups_compile() -> None:
    group = (
        'two things: either the amount is at least 5 or the amount is less than 2, '
        'and it is not the case that the rail is one of these: "RTGS", "NPSB"'
    )
    condition = parse_condition("40 things come together: " + ", ".join([group] * 40))
    assert len(condition.children) == 40
    assert condition.children[39].children[1] == CompiledCondition(kind="not", children=[
        leaf("event.rail", Operator.IN, ["RTGS", "NPSB"]),
    ])


def test_an_unterminated_literal_with_many_escapes_is_rejected() -> None:
    text = 'If the memo is "' + '\\"' * 8000 + _HOLD
    with pytest.raises(CompilationFailedError, match="unbalanced quotes"):
        compile_rule_text("R", text)


@pytest.mark.parametrize("heading", ["all of these", "all of these are met", "all of these are true"])
def test_spoken_group_heading_may_say_it_is_met(heading: str) -> None:
    condition = parse_condition(f"{heading}: the amount is at least 1, and the rail is RTGS")
    assert condition == CompiledCondition(kind="all", children=[
        leaf("event.amount", Operator.GTE, 1),
        leaf("event.rail", Operator.EQ, "RTGS"),
    ])


def test_any_heading_may_say_it_is_met() -> None:
    condition = parse_condition("any one of these is met: the amount is at least 1, or the rail is RTGS")
    assert condition.kind == "any" and len(condition.children) == 2


@pytest.mark.parametrize(("text", "fact", "op", "value"), [
    ("it was sent by RTGS", "event.rail", Operator.EQ, "RTGS"),
    ("the card was used online", "event.entry_mode", Operator.EQ, "ONLINE"),
    ("the payment was made at a point of sale", "event.entry_mode", Operator.EQ, "POS"),
    ("the transaction happened in the customer's home district", "txn.geo_is_home", Operator.EQ, True),
    ("the hour on a Dhaka clock is at least 1", "txn.hour", Operator.GTE, 1),
    ("the amount as a percentage of the customer's average monthly outgoing is at least 300",
     "txn.amount_pct_of_monthly_avg", Operator.GTE, 300),
    ("the payee was first paid 30 days ago or less", "counterparty.first_seen_days", Operator.LTE, 30),
    ("the payee was added as a beneficiary 10 minutes ago or less",
     "counterparty.mins_since_beneficiary_add", Operator.LTE, 10),
    ("the largest transfer from the same account in the 60 minutes before this one is at least 40000",
     "f.tr_max_60m", Operator.GTE, 40000),
    ("the number of different agents among the MFS cash-outs of the same account in the 90 minutes "
     "before this event, including this one, is at least 3", "f.agents_90m", Operator.GTE, 3),
])
def test_more_desk_wordings_reach_their_keyword(text: str, fact: str, op: Operator, value: object) -> None:
    assert parse_condition(text) == leaf(fact, op, value)


@pytest.mark.parametrize("text", [
    "When the amount is at least 5: hold it for the analysts as mule activity, and keep checking the rest.",
    "Hold it for the analysts as mule activity when the amount is at least 5. Then keep checking the rest.",
])
def test_outcome_placement_variants(text: str) -> None:
    rule = compile_rule_text("R", text)
    assert rule.when == leaf("event.amount", Operator.GTE, 5)
    assert (rule.then.decision, rule.stop) == (Decision.HOLD, False)
