"""Compile Night Watch's spoken rules using Section 1.7's conventions."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterator
from functools import cache, lru_cache
from typing import Any

from app.compiler.keywords import (
    EVENT_TYPE_NAMES,
    fact_for,
    implied_leaf,
    spoken_value,
    verbal_comparison,
)
from app.core.constants import (
    ARRAY_OPERATORS,
    FRAUD_REASON_CODES,
    MAX_CONDITION_DEPTH,
    NUMERIC_OPERATORS,
    OUTCOME_WORDS,
    RULE_DECISIONS,
    Decision,
    Operator,
    ReasonCode,
)
from app.core.exceptions import CompilationFailedError
from app.core.models import (
    CompiledCondition,
    CompiledOutcome,
    CompiledRule,
    CompiledRuleset,
    RawRuleset,
)

_QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
_NUMBER = r"-?[0-9]+"
_INTEGER = rf"(?:the number )?({_NUMBER})(?: taka| minutes?(?: ago)?| days?(?: ago)?| times?| percent|%)?"
_STOP = re.compile(
    r"\b(?:(?P<stop>(?:don't|do not) check any further rules)|keep checking the rest)\b"
)
_DECISION = re.compile(r"\b(approve|hold|decline) it\b(?: (?:for the analysts|\(for the analysts\)))?")
_REASONS = {OUTCOME_WORDS[reason]: reason for reason in (*FRAUD_REASON_CODES, ReasonCode.NONE)}
_REASON = re.compile(r"(?:as (?:an? )?(?:" + "|".join(sorted(_REASONS.keys() - {"no fraud reason"})) + r")|with no fraud reason)\b")
_FREEZE = re.compile(r"\bfreeze the account\b")
_CONNECTORS = re.compile(r"[,;](?: (?:and|or)\b)?|\b(?:and|or)\b")
_PREDICATE = re.compile(
    r"\b(?:is missing or null|is missing|is not equal to|is something other than|"
    r"is none of|is one of|contains any of these|contains any of|is equal to|equals|"
    r"is|was|are)\b"
)
_COMPARISONS = (
    (r"at least {}", Operator.GTE), (r"no more than {}", Operator.LTE),
    (r"more than {}", Operator.GT), (r"less than {}", Operator.LT),
    (r"{} or more", Operator.GTE), (r"{} or less", Operator.LTE),
)


def _failure(message: str, rule_id: str | None = None) -> CompilationFailedError:
    return CompilationFailedError(message, rule_id=rule_id, details=[message])


def _quotes_balanced(text: str) -> bool:
    """One pass over the text, reading quotes the way _QUOTED does.

    An unterminated literal is rejected here in linear time; _QUOTED alone
    would rescan the rest of the text from every quote mark.
    """
    inside = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif inside and char == "\\":
            escaped = True
        elif char == '"':
            inside = not inside
    return not inside


def _normalize(text: str) -> str:
    if not _quotes_balanced(text):
        raise _failure("unbalanced quotes")
    parts: list[str] = []
    start = 0
    for quoted in _QUOTED.finditer(text):
        parts.extend((_prose(text[start:quoted.start()]), quoted[0]))
        start = quoted.end()
    parts.append(_prose(text[start:]))
    return "".join(parts).strip()


def _prose(text: str) -> str:
    if '"' in text:
        raise _failure("unbalanced quotes")
    return re.sub(r"\s+", " ", text.replace("’", "'").lower())


@lru_cache(maxsize=4096)
def _mask(text: str, *, groups: bool = False) -> str:
    """Hide literals, and optionally bracketed spans, without moving offsets.

    Cached: the parser asks for the same views many times while it searches
    for group boundaries, and each scan is linear in the text.
    """
    text = _QUOTED.sub(lambda match: " " * len(match[0]), text)
    if not groups:
        return text
    output = list(text)
    stack: list[str] = []
    for i, char in enumerate(text):
        if char in "([":
            stack.append(char)
        if stack:
            output[i] = " "
        if char in ")]":
            if not stack or stack.pop() != {')': '(', ']': '['}[char]:
                raise _failure("unbalanced brackets in condition")
    if stack:
        raise _failure("unbalanced brackets in condition")
    return "".join(output)


def _scalar(text: str) -> str | int | bool | None:
    value = text.strip()
    quoted = _QUOTED.fullmatch(value.removeprefix("the string "))
    if quoted:
        return re.sub(r'\\(["\\])', r'\1', quoted[0][1:-1])
    if value in {"true", "false", "null"}:
        return {"true": True, "false": False, "null": None}[value]
    enum_value = spoken_value(value)
    if enum_value is not None:
        return enum_value
    number = re.fullmatch(_INTEGER, value)
    if number:
        try:
            return int(number[1])
        except ValueError as exc:
            raise _failure("integer literal is too long") from exc
    raise _failure("expected a quoted string, integer, boolean, null, or published value")


def _array(text: str) -> list[str | int | bool | None]:
    body = re.sub(r"^these\b", "", text.strip(" :,")).strip(" :,")
    if re.fullmatch(
        r"an empty list(?: of values| of strings)?(?:,? which is (?:always|never) true)?"
        r"|\[\s*\]",
        body,
    ):
        return []
    if body.startswith("[") and body.endswith("]"):
        body = body[1:-1]
    mask = _mask(body, groups=True)
    start = 0
    values: list[str | int | bool | None] = []
    for separator in _CONNECTORS.finditer(mask):
        if separator[0] == "or" and mask[separator.end():].startswith(" more"):
            continue  # The published age band "aged 60 or more".
        values.append(_scalar(body[start:separator.start()]))
        start = separator.end()
    values.append(_scalar(body[start:]))
    return values


def _comparison(text: str) -> tuple[Operator, Any] | None:
    for pattern, operator in _COMPARISONS:
        if re.fullmatch(pattern.format(_INTEGER), text):
            # Reuse scalar validation and Python's integer limit handling.
            literal = re.sub(r"^(?:at least|no more than|more than|less than) | or (?:more|less)$", "", text)
            return operator, _scalar(literal)
    if re.match(r"^(?:at least|no more than|more than|less than)\b", text):
        raise _failure("numeric comparison requires a whole-number literal")
    return None


_GROUP_IN_SUBJECT = re.compile(
    r"(?:[,;]|\b(?:and|or)\b)\s*(?:both|either|it is not the case that|all of these|"
    r"any one of these|(?:[0-9]+|two|three|four|five|six) things)\b"
)


def _leaf(text: str) -> CompiledCondition:
    implied = implied_leaf(text)
    if implied is not None:
        fact, value = implied
        return CompiledCondition(kind="leaf", fact=fact, op=Operator.EQ, value=value)
    text = verbal_comparison(text)
    subject_view = _mask(text, groups=True)
    error = _failure("expected a complete comparison or a documented condition")
    group = _GROUP_IN_SUBJECT.search(subject_view)
    for predicate in _PREDICATE.finditer(subject_view):
        if group is not None and group.end() <= predicate.start():
            break  # No fact is named with a group in it; later subjects only grow.
        subject = text[:predicate.start()].strip()
        if not subject or '"' in subject:
            continue
        fact = fact_for(subject)
        if fact.startswith("unknown."):
            subject_mask = subject_view[:predicate.start()]
            if _joins_conditions(subject_mask):
                continue
            if _PREDICATE.search(subject_mask) and not subject.startswith(
                ("whether ", "what ", "where ", "how ")
            ):
                continue
        phrase = predicate[0]
        tail = text[predicate.end():].strip()
        try:
            if phrase in {"is missing or null", "is missing"}:
                if tail:
                    raise _failure("unexpected text after a missing-value comparison")
                op, value = Operator.IS_MISSING, None
            elif phrase in {"is one of", "is none of"}:
                op = Operator.IN if phrase == "is one of" else Operator.NOT_IN
                if _list_ends_before_a_condition(tail, fact):
                    raise _failure("a list item is a separate condition")
                value = _array(tail)
            elif phrase.startswith("contains any of"):
                op = Operator.CONTAINS_ANY
                value = _array(re.sub(r"^,?\s*ignoring case\s*:?", "", tail))
                if any(type(item) is not str for item in value):
                    raise _failure("contains_any requires string elements")
            elif phrase in {"is not equal to", "is something other than"}:
                op, value = Operator.NEQ, _scalar(tail)
            else:
                op, value = _comparison(tail) or (Operator.EQ, _scalar(tail))
            return CompiledCondition(kind="leaf", fact=fact, op=op, value=value)
        except CompilationFailedError as exc:
            error = exc
    raise error


_TYPE_NAME = "(?:" + "|".join(
    re.escape(name) + "s?" for name in sorted(EVENT_TYPE_NAMES, key=len, reverse=True)
) + ")"
_TYPE_LIST = re.compile(rf"\b{_TYPE_NAME}(?:(?:,|,? or|,? and) (?:an? )?{_TYPE_NAME})+(?![\w-])")


def _list_ends_before_a_condition(tail: str, fact: str) -> bool:
    """Whether a spoken list runs into a condition on another fact.

    "the amount is one of 1, 2, and aged 60 or more" is two conditions:
    "aged 60 or more" is a whole age-band condition, not a third amount. A
    list of age bands that ends in "aged 60 or more" stays one list.
    """
    view = _mask(tail, groups=True)
    bounds = [right for _, right, _ in _separators(view)]
    for start, end in zip(bounds, [left for left, _, _ in _separators(view)][1:] + [len(tail)]):
        implied = implied_leaf(tail[start:end].strip())
        if implied is not None and implied[0] != fact:
            return True
    return False


def _joins_conditions(view: str) -> bool:
    """Whether a connector in an undefined subject may separate conditions.

    The keyword table names its event kinds with connectors ("transfers or
    MFS cash-outs"), so an undefined variant such as a 47-minute window keeps
    them and stays one missing fact. Every other connector may separate
    conditions, so the subject is not taken as a single fact.
    """
    view = _TYPE_LIST.sub(lambda match: " " * len(match[0]), view)
    return next(_find_separators(view), None) is not None


# A list element on its own (a masked literal, number, true, false or null)
# never starts a condition, so a connector before one cannot end a condition.
_LIST_ITEM_AHEAD = re.compile(r"\s*(?:(?:-?[0-9]+|true|false|null)\s*)?(?:[,;]|\b(?:and|or)\b|$)")


def _separators(view: str) -> Iterator[tuple[int, int, str]]:
    return iter(_separator_list(view))


@lru_cache(maxsize=4096)
def _separator_list(view: str) -> tuple[tuple[int, int, str], ...]:
    return tuple(_find_separators(view))


def _find_separators(view: str) -> Iterator[tuple[int, int, str]]:
    lists = [match.start() for match in _LIST_PHRASE.finditer(view)]
    for match in _CONNECTORS.finditer(view):
        token = match[0]
        if token == "or" and re.match(r" (?:more|less|null)\b", view[match.end():]):
            continue
        if _LIST_ITEM_AHEAD.match(view, match.end()):
            continue
        opened = bisect_left(lists, match.start())
        if opened and _continues_list(view, lists[opened - 1], match.start(), match.end()):
            continue
        yield match.start(), match.end(), token


_LIST_PHRASE = re.compile(r"\bis (?:one|none) of\b")
_SUBJECT_START = re.compile(r"(?:[,;:(]|\b(?:and|or|that|both|either)\b)\s*")


def _continues_list(view: str, opened: int, left: int, right: int) -> bool:
    """Whether the item after a connector is one more value of an open list.

    In "the age band is one of these: aged 26 to 35, aged 60 or more", the
    last item reads like a whole condition on its own, but it is a value of
    the same fact as the list, so the list keeps it, also inside not, both,
    either and spoken groups. An item on another fact ("the amount is one of
    1, 2, and aged 60 or more") still starts a new condition.
    """
    end = len(view)
    for following in _CONNECTORS.finditer(view, right):
        if not (following[0] == "or" and re.match(r" (?:more|less|null)\b", view[following.end():])):
            end = following.start()
            break
    implied = implied_leaf(view[right:end].strip())
    if implied is None:
        return False
    phrase = _LIST_PHRASE.match(view, opened)
    if phrase is None or _PREDICATE.search(view, phrase.end(), left):
        return False
    head = view[:phrase.start()]
    starts = [0, *(match.end() for match in _SUBJECT_START.finditer(head))]
    for start in reversed(starts):
        fact = fact_for(head[start:].strip())
        if not fact.startswith("unknown."):
            return fact == implied[0]
    return False


def parse_condition(text: str) -> CompiledCondition:
    """Parse a condition without mutation, raising CompilationFailedError on failure."""
    def unwrap(value: str, view: str) -> bool:
        return value.startswith("(") and value.endswith(")") and not view.strip()

    @cache
    def parse(value: str, depth: int, implicit: bool = True) -> CompiledCondition:
        if depth > MAX_CONDITION_DEPTH:
            raise _failure(f"condition nesting exceeds {MAX_CONDITION_DEPTH} levels")
        value = value.strip().rstrip(".").strip()
        if not value:
            raise _failure("empty condition")
        view = _mask(value, groups=True)
        while unwrap(value, view):
            value = value[1:-1].strip()
            view = _mask(value, groups=True)
            implicit = True  # Parentheses explicitly delimit a compound condition.
        if not value:
            raise _failure("empty condition")
        if value.startswith("it is not the case that "):
            child = value.removeprefix("it is not the case that ")
            # A not inside a spoken list must not absorb its ungrouped siblings.
            return CompiledCondition(kind="not", children=[parse(child, depth + 1, implicit)])
        empty = re.fullmatch(r"(all|any)(?: one)? of an empty list of conditions(?: (?:are|is) met)?(?:,? which is (?:always|never) true)?", value)
        if empty:
            return CompiledCondition(kind=empty[1], children=[])
        heading = re.match(
            r"(all of these|any one of these|(?:[0-9]+|two|three|four|five|six) things(?: come together)?)"
            r"(?: (?:are|is) (?:met|true))?:",
            value,
        )
        if heading:
            kind = "any" if heading[1].startswith("any") else "all"
            body = value[heading.end():].strip()
            if not body:
                if heading[1].endswith("these"):
                    return CompiledCondition(kind=kind, children=[])
                raise _failure("spoken condition count does not match its list")
            children = series(body, depth + 1, kind)
            count = heading[1].split()[0]
            numbers = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
            if count not in {"all", "any"} and len(children) != (numbers.get(count) or _scalar(count)):
                raise _failure("spoken condition count does not match its list")
            return CompiledCondition(kind=kind, children=list(children))
        for marker, join, kind in (("both ", "and", "all"), ("either ", "or", "any")):
            if value.startswith(marker):
                body = value[len(marker):]
                for left, right, token in _separators(_mask(body, groups=True)):
                    if token not in {join, f", {join}", f"; {join}"}:
                        continue
                    try:
                        children = [parse(body[:left], depth + 1, False), parse(body[right:], depth + 1, False)]
                    except CompilationFailedError:
                        continue
                    return CompiledCondition(kind=kind, children=children)
                if not implicit:
                    raise _failure(f"{marker.strip()} requires two complete conditions")
        try:
            return _leaf(value)
        except CompilationFailedError as exc:
            if not implicit:
                raise
            error = exc
        for kind in ("all", "any"):
            try:
                children = series(value, depth + 1, kind)
            except CompilationFailedError:
                continue
            if len(children) > 1:
                return CompiledCondition(kind=kind, children=list(children))
        raise error

    @cache
    def series(value: str, depth: int, kind: str) -> tuple[CompiledCondition, ...]:
        value = value.strip()
        try:
            return (parse(value, depth, False),)
        except CompilationFailedError as exc:
            error = exc
        join = "and" if kind == "all" else "or"
        separators = [
            (left, right)
            for left, right, token in _separators(_mask(value, groups=True))
            if token in {join, ",", ";", f", {join}", f"; {join}"}
        ]
        # Flat leaves do not need recursive searches through shrinking suffixes.
        if separators:
            children = []
            start = 0
            try:
                for left, right in separators:
                    children.append(parse(value[start:left], depth, False))
                    start = right
                children.append(parse(value[start:], depth, False))
            except CompilationFailedError:
                pass
            else:
                if all(child.is_leaf for child in children):
                    return tuple(children)
            greedy = shortest_heads(value, separators, depth)
            if greedy is not None:
                return greedy
        for left, right in separators:
            try:
                head = parse(value[:left], depth, False)
                return (head, *series(value[right:], depth, kind))
            except CompilationFailedError:
                continue
        raise error

    def shortest_heads(
        value: str, separators: list[tuple[int, int]], depth: int
    ) -> tuple[CompiledCondition, ...] | None:
        """Split a list into its conditions, each the shortest piece that parses.

        This is the same choice the backtracking search makes first (the
        shortest head that parses), made once per child instead of once per
        suffix, so long lists of groups stay linear. A counted group ("two
        things: ...") only parses with its declared number of conditions, so
        it extends until it holds exactly that many. Returns None when some
        piece never parses; the caller then searches as before.
        """
        starts = [0, *(right for _, right in separators)]
        ends = [*(left for left, _ in separators), len(value)]
        children: list[CompiledCondition] = []
        i = 0
        while i < len(starts):
            for j in range(i, len(ends)):
                try:
                    children.append(parse(value[starts[i]:ends[j]], depth, False))
                except CompilationFailedError:
                    continue
                i = j + 1
                break
            else:
                return None
        return tuple(children)

    value = _normalize(text)
    value = re.sub(r"^(?:if|when)\s+", "", value)
    # The Night 0 wording introduces a final, explicitly grouped clause this way.
    view = _mask(value, groups=True)
    for match in reversed(list(re.finditer(r"\band on top of (?:both of those|that)\s+", view))):
        end = match.start() + len(match[0].rstrip())
        value = value[:match.start()] + "and" + value[end:]
    return parse(value, 1)


def _outcome(text: str) -> tuple[Decision, ReasonCode, bool, int, int]:
    view = _mask(text)
    decisions = list(_DECISION.finditer(view))
    reasons = list(_REASON.finditer(view))
    freezes = list(_FREEZE.finditer(view))
    if len(decisions) != 1 or len(reasons) != 1 or len(freezes) > 1:
        raise _failure("expected one decision, one reason, and at most one freeze phrase")
    decision = Decision(decisions[0][1].upper())
    reason = _REASONS[reasons[0][0].removeprefix("as ").removeprefix("an ").removeprefix("a ").removeprefix("with ")]
    if freezes and decision is not Decision.DECLINE:
        raise _failure("only a decline rule may freeze the account")
    cursor = decisions[0].end()
    for component in (*reasons, *freezes):
        if component.start() < cursor or not re.fullmatch(r"[ ,;]*(?:and )?", text[cursor:component.start()]):
            raise _failure("expected a complete outcome clause")
        cursor = component.end()
    return decision, reason, bool(freezes), decisions[0].start(), cursor


def _stop(text: str) -> re.Match[str]:
    stops = list(_STOP.finditer(_mask(text)))
    if len(stops) != 1:
        raise _failure("expected exactly one stop or continue phrase")
    return stops[0]


def parse_outcome(text: str) -> tuple[Decision, ReasonCode, bool]:
    """Return the decision, reason and freeze flag; malformed text raises a compilation error."""
    decision, reason, freeze, _, _ = _outcome(_normalize(text))
    return decision, reason, freeze


def parse_stop_flag(text: str) -> bool:
    """Return the stop flag; absent or repeated phrases raise a compilation error."""
    return _stop(_normalize(text))["stop"] is not None


def compile_rule_text(rule_id: str, text: str) -> CompiledRule:
    """Compile one rule without mutation, attaching its ID to compilation errors."""
    try:
        normalized = _normalize(text)
        decision, reason, freeze, start, end = _outcome(normalized)
        stop = _stop(normalized)
        if stop.start() < end:
            raise _failure("stop phrase precedes the outcome")
        bridge = r"[ .,;]*(?:(?:and|then|and then|once that matches|if it matches)[ ,]*)?"
        if stop.end() < len(normalized.rstrip(" .;")):
            if not re.fullmatch(bridge, normalized[end:stop.start()]):
                raise _failure("unexpected text after the stop phrase")
            end = stop.end()
            after = normalized[end:].strip(" .,;")
        else:
            after = normalized[end:stop.start()].strip(" .,;")
            after = re.sub(r"(?:^|[ ,.;])(?:and|then|and then|once that matches|if it matches)[ ,.;]*$", "", after).strip(" .,;")
        before = normalized[:start].strip(" .,;:")
        before = re.sub(r"(?:^|[ ,.;:])then[ ,.;:]*$", "", before).strip(" .,;:")
        if before and after:
            raise _failure("condition must be before or after the outcome")
        if after and not re.match(r"^(?:if|when)\b", after):
            raise _failure("expected an if or when clause after the outcome")
        condition = parse_condition(before or after)
        validate_condition(condition)
        return CompiledRule(
            id=rule_id, priority=0, enabled=True, when=condition,
            then=CompiledOutcome(decision=decision, reason=reason, freeze=freeze),
            stop=stop["stop"] is not None, required_facts=extract_facts(condition),
            text=text,
        )
    except CompilationFailedError as exc:
        raise _failure(str(exc), rule_id) from exc


def compile_ruleset(raw: RawRuleset) -> CompiledRuleset:
    """Compile all raw rules atomically, without mutating the ruleset."""
    if raw.default.decision not in RULE_DECISIONS or raw.default.reason not in {*FRAUD_REASON_CODES, ReasonCode.NONE}:
        raise _failure("invalid default rule outcome")
    compiled: list[CompiledRule] = []
    seen: set[str] = set()
    for rule in raw.rules:
        if rule.id in seen:
            raise _failure("duplicate rule ID", rule.id)
        seen.add(rule.id)
        compiled.append(compile_rule_text(rule.id, rule.text).model_copy(
            update={"priority": rule.priority, "enabled": rule.enabled},
        ))
    result = CompiledRuleset(
        version=raw.version, rules=sorted(compiled, key=lambda rule: (rule.priority, rule.id)),
        default=CompiledOutcome(decision=raw.default.decision, reason=raw.default.reason),
    )
    return result.model_copy(update={"required_facts": required_facts(result)})


def required_facts(ruleset: CompiledRuleset) -> frozenset[str]:
    """Return the internal fact union across enabled conditions without mutation."""
    return frozenset(fact for rule in ruleset.rules if rule.enabled for fact in extract_facts(rule.when))


def validate_condition(condition: CompiledCondition) -> None:
    """Validate AST depth and literal shapes, raising a compilation error on failure."""
    def scalar(value: object) -> bool:
        return value is None or type(value) in {str, int, bool}

    def visit(node: CompiledCondition, depth: int) -> None:
        if depth > MAX_CONDITION_DEPTH:
            raise _failure(f"condition nesting exceeds {MAX_CONDITION_DEPTH} levels")
        if node.kind == "leaf":
            if not node.fact or not isinstance(node.op, Operator) or node.children:
                raise _failure("invalid condition leaf")
            if node.op in NUMERIC_OPERATORS and type(node.value) is not int:
                raise _failure("numeric comparison requires an integer")
            if node.op in ARRAY_OPERATORS and (not isinstance(node.value, list) or not all(map(scalar, node.value))):
                raise _failure("membership operation requires a list of scalar values")
            if node.op is Operator.CONTAINS_ANY and not all(type(v) is str for v in node.value):
                raise _failure("contains_any requires string elements")
            if node.op in {Operator.EQ, Operator.NEQ} and not scalar(node.value):
                raise _failure("equality comparison requires a scalar value")
            return
        if node.fact is not None or node.op is not None or node.value is not None:
            raise _failure("condition group cannot contain leaf fields")
        if node.kind not in {"all", "any", "not"}:
            raise _failure("unknown condition kind")
        if node.kind == "not" and len(node.children) != 1:
            raise _failure("not requires exactly one condition")
        for child in node.children:
            visit(child, depth + 1)

    visit(condition, 1)


def extract_facts(condition: CompiledCondition) -> frozenset[str]:
    """Collect every leaf fact from a condition without mutation."""
    pending = [condition]
    facts: set[str] = set()
    while pending:
        node = pending.pop()
        if node.fact is not None:
            facts.add(node.fact)
        pending.extend(node.children)
    return frozenset(facts)


__all__ = [
    "compile_rule_text", "compile_ruleset", "extract_facts", "parse_condition",
    "parse_outcome", "parse_stop_flag", "required_facts", "validate_condition",
]
