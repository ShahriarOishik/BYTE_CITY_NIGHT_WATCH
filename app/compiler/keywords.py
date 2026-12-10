"""Map spoken fact names and enum values to the Rule Language §2 vocabulary."""

from __future__ import annotations

import re
from functools import lru_cache

from app.core.constants import AgeBand, EntryMode, EventType, Rail, Segment, Verdict

_EVENT_TYPES = {
    "login": EventType.LOGIN,
    "device change": EventType.DEVICE_CHANGE,
    "sim swap": EventType.SIM_SWAP,
    "password reset": EventType.PASSWORD_RESET,
    "beneficiary add": EventType.BENEFICIARY_ADD,
    "transfer": EventType.TRANSFER,
    "mfs cash-out": EventType.MFS_CASHOUT,
    "card payment": EventType.CARD_TXN,
    "bill payment": EventType.BILL_PAY,
    "salary credit": EventType.SALARY_CREDIT,
    "incoming remittance": EventType.REMITTANCE_IN,
    "analyst verdict": EventType.ANALYST_VERDICT,
}
#: The plain names of the event types, as the desk says them.
EVENT_TYPE_NAMES: frozenset[str] = frozenset(_EVENT_TYPES)
_VALUES = {
    **_EVENT_TYPES,
    **{value.lower().replace("_", " "): value for cls in (Rail, Segment, EntryMode, Verdict) for value in cls},
    **{value.value: value for value in AgeBand},
    **{f"aged {value.value.replace('-', ' to ')}": value for value in AgeBand if "-" in value},
    "aged 60 or more": AgeBand.BAND_60_PLUS,
    "60 or more years old": AgeBand.BAND_60_PLUS,
    "point of sale": EntryMode.POS,
    "at a point of sale": EntryMode.POS,
    "expat_family": Segment.EXPAT_FAMILY,
}

# Each row matches an entire subject. This avoids mapping an unsupported
# "largest cash-out" to a count just because both mention cash-outs.
_SUBJECTS = tuple((re.compile(pattern), name) for name, pattern in {
    "event.type": r"event type|type of (?:this |the )?event",
    "event.amount": r"(?:event |transfer |payment |transaction )?amount(?: in (?:whole )?taka)?",
    "event.account_id": r"(?:customer's (?:own )?|own )?account(?: id| at the bank)?",
    "event.customer.id": r"customer(?:'s id| id)?",
    "event.customer.segment": r"(?:customer(?:'s)? )?segment",
    "event.customer.age_band": r"(?:customer(?:'s)? )?age band",
    "event.customer.account_age_days": r"(?:customer's )?account age(?: in days)?|days since (?:the )?(?:customer's )?account was opened",
    "event.customer.last_active_days": r"days since (?:the )?customer was last active(?: before tonight)?|customer's days since last activity",
    "event.customer.avg_monthly_out": r"(?:customer's )?average monthly outgo(?:ing amount)?(?: in taka)?",
    "event.customer.home_geo": r"(?:customer's )?(?:home (?:geo|location|city|district)|usual (?:city|district|city or district))",
    "event.geo": r"(?:event |transaction )?(?:geo|location)|where (?:this|the) event was made",
    "event.device_id": r"device (?:used|id)|device used (?:for|on) (?:this|the) (?:event|transaction)",
    "event.rail": r"(?:transfer )?rail",
    "event.memo": r"(?:(?:current|event|transfer|cash-out) )?memo|(?:free )?text (?:the )?customer wrote(?: on (?:this|the) (?:transfer|cash-out))?",
    "event.counterparty.account_id": r"(?:payee|counterparty)(?:'s)? account(?: id)?",
    "event.counterparty.bank": r"(?:payee|counterparty)(?:'s)? bank",
    "event.counterparty.name": r"(?:payee|counterparty)(?:'s)? name",
    "event.counterparty.first_seen": r"date (?:on which )?(?:this |the )?customer first paid (?:this|the) payee|payee's first payment date",
    "event.agent_id": r"(?:mfs )?agent(?: id| who paid (?:out )?the cash(?: out)?)?",
    "event.card_id": r"card(?: used| id)",
    "event.merchant.id": r"merchant(?:'s)?(?: id)?",
    "event.merchant.category": r"merchant(?:'s)? category|what the merchant sells",
    "event.merchant.country": r"merchant(?:'s)? country",
    "event.entry_mode": r"(?:card )?entry mode|how the card was used",
    "event.biller_category": r"biller category|kind of bill",
    "event.source": r"salary (?:source|payer)|who paid the salary",
    "event.source_country": r"remittance(?:'s)? (?:source )?country|where the remittance came from",
    "event.success": r"(?:login )?success|whether the login worked",
    "event.old_device_id": r"old device(?: id)?|device before the change",
    "event.new_device_id": r"new device(?: id)?|device after the change",
    "event.method": r"(?:current )?(?:password )?reset method|how the password was reset",
    "event.beneficiary.account_id": r"(?:saved payee|beneficiary)(?:'s)? account(?: id)?|account saved as a payee",
    "event.beneficiary.bank": r"(?:saved payee|beneficiary)(?:'s)? bank",
    "event.beneficiary.name": r"(?:saved payee|beneficiary)(?:'s)? name",
    "event.ref_seq": r"(?:analyst )?verdict reference sequence|seq of the earlier event the verdict is about",
    "event.verdict": r"(?:analyst(?:'s)? )?verdict",
    "account.balance": r"(?:available |current )?(?:account )?balance|what (?:the )?customer could still spend(?: from (?:this|the) account)?(?: just before this event)?",
    "txn.hour": (
        r"(?:local )?hour (?:in |on the clock in )?dhaka|dhaka (?:clock |time )?hour|hour a clock in dhaka showed when the event happened"
        r"|(?:local )?hour (?:of the day )?(?:on|by|in) (?:a |the )?(?:clock in dhaka|dhaka clock|dhaka time)"
        r"(?: when (?:the event|this event|it|the transaction|the payment) (?:happened|was made))?"
    ),
    "txn.geo_is_home": r"whether (?:the )?(?:event location|transaction location|geo) (?:is (?:exactly )?|matches )(?:the )?customer's (?:home location|usual city|home geo)",
    "txn.amount_pct_of_monthly_avg": (
        r"(?:transaction |payment )?amount as a percent(?:age)? of (?:the |the customer's |customer's |their )?"
        r"(?:average monthly outgoing(?: amount| payments| spending)?|monthly average(?: outgoing)?(?: amount)?|"
        r"monthly outgoing average)"
    ),
    "counterparty.is_new": r"whether (?:the |this )?payee is new|(?:the |this )?payee's newness",
    "counterparty.first_seen_days": r"(?:how many )?days (?:ago )?since (?:the |this )?customer first paid (?:the|this) payee|(?:how many )?days ago (?:the |this )?customer first paid (?:the|this) payee",
    "counterparty.confirmed_fraud": r"whether (?:the |this )?payee (?:is (?:a )?confirmed fraudster|has been confirmed as a fraudster)",
    "counterparty.mins_since_beneficiary_add": r"(?:whole |full )?minutes since (?:this |the )?customer last added (?:this |the )?payee as a beneficiary",
    "f.last_memo": r"(?:memo|text) (?:of|from|on) (?:the )?(?:latest|last) (?:earlier )?transfer (?:from|of|on) (?:the |this )?same account|(?:same account's )?(?:latest|last) transfer memo",
    "f.last_out_memo": r"memo (?:of|from|on) (?:the )?(?:latest|last) (?:earlier )?(?:transfer or mfs cash-out) (?:from|of|on) (?:the |this )?same account|(?:same account's )?(?:last|latest) transfer or mfs cash-out memo",
    "f.last_reset_method": r"(?:same customer's )?(?:latest|last|previous) password reset method|method (?:of|used in) (?:the )?(?:same )?customer's (?:latest|last) (?:earlier )?password reset",
    "f.new_device": r"(?:new device(?: id)? (?:from|of) (?:the )?(?:same )?customer's (?:latest|last) (?:earlier )?device change)",
}.items())

_SINCE = {
    "f.mins_since_sim_swap": r"sim swap",
    "f.mins_since_device_change": r"device change",
    "f.mins_since_reset": r"password reset",
    "f.mins_since_fail": r"failed login",
    "f.mins_since_login": r"successful login",
    "f.mins_since_out": r"outgoing payment(?: \([^()]+\))",
}
_WINDOW = re.compile(
    r" (?:(?:in|during|over) )?(?:the )?(?:last |previous |preceding )?(?P<window>[0-9]+) "
    r"minutes?(?: (?:before (?:this (?:event|one|transaction|payment)|now)|prior to this event))?"
    r"(?: \(both ends of the window included\))?"
    r"(?:,? (?:(?P<include>including (?:this|the current) (?:event|payment)|"
    r"including this one|(?:and )?counting this one)(?: too| if it qualifies)?|"
    r"(?:excluding|not counting) (?:this one|(?:this|the current) (?:event|payment))))?$"
)
_COUNT = r"(?:number|count) of (?:earlier |previous )?"
_TOTAL = r"(?:total|sum) (?:amount |value )?(?:of|over) (?:earlier |previous )?"
_MAX = (
    r"(?:(?:largest|highest|biggest|maximum) amount (?:of|among|over)(?: the)?|amount of the largest of(?: the)?"
    r"|(?:largest|highest|biggest|maximum)) (?:earlier |previous )?"
)
_ACCOUNT = r"(?: (?:from|of|on|by|for) (?:the |this )?(?:same |this )?account)"
_CUSTOMER = r"(?: (?:from|of|by|for) (?:the |this )?(?:same |this )?customer)"
_CARD = r"(?: (?:from|of|on|with|using|for) (?:the |this )?(?:same |this )?card)"
_DEVICE = r"(?: (?:from|of|on|with|using|for) (?:the |this )?(?:same |this )?device)"
_OUT = r"outgoing payments? \((?:a )?transfers?, mfs cash[- ]outs?, card payments?(?:,)? or bill payments?\)"
_WINDOW_FEATURES = tuple((re.compile(pattern), keys) for pattern, keys in (
    (_COUNT + r"failed logins?" + _CUSTOMER + "?", {
        **{(n, False): f"f.failed_logins_{n}m" for n in (20, 30, 45, 60)},
        (25, False): "f.failed_25m",
    }),
    (_COUNT + r"failed logins?" + _DEVICE, {(30, False): "f.dev_fail_30m"}),
    (_COUNT + _OUT + _ACCOUNT + "?", {
        **{(n, False): f"f.out_count_{n}m" for n in (10, 15, 20, 25, 30)},
        (60, False): "f.out_cnt_60m",
    }),
    (_TOTAL + _OUT + _ACCOUNT, {
        **{(n, False): f"f.out_sum_{n}m" for n in (15, 30, 60, 90)},
        (30, True): "f.out_sum_30m_inc",
    }),
    (_COUNT + r"card payments?" + _CARD, {
        (5, False): "f.card_cnt_5m", (10, False): "f.card_count_10m",
        (15, False): "f.card_txn_15m", (30, False): "f.card_30m",
    }),
    (_MAX + r"card payments?" + _CARD, {(30, False): "f.card_max_30m", (120, True): "f.card_max_120m"}),
    (_COUNT + r"(?:card payments?" + _CARD + r" (?:of|for) (?:at most|no more than) 100(?: taka)?|card payments? of 100(?: taka)? or less" + _CARD + r")", {(10, False): "f.small_card_10m"}),
    (_COUNT + r"bill payments?" + _ACCOUNT, {(20, False): "f.bills_20m"}),
    (_COUNT + r"mfs cash[- ]outs?" + _ACCOUNT, {(10, False): "f.cashouts_10m"}),
    (_COUNT + r"mfs cash[- ]outs?" + _CUSTOMER, {(60, False): "f.cash_count_60m"}),
    (_MAX + r"mfs cash[- ]outs?" + _ACCOUNT, {(45, False): "f.cash_max_45m"}),
    (_MAX + r"transfers?" + _ACCOUNT, {(60, False): "f.tr_max_60m"}),
    (_COUNT + r"(?:different|distinct) (?:mfs )?agents? (?:among|across|used for|in) (?:earlier )?mfs cash[- ]outs?" + _ACCOUNT, {(90, True): "f.agents_90m"}),
    (_COUNT + r"(?:different|distinct) (?:sending accounts|senders|payers|accounts) (?:that sent (?:a )?transfers? )?to (?:the |this )?(?:same )?payee(?: account)?", {
        (15, True): "f.senders_15m", (30, True): "f.cp_senders_30m",
        (60, True): "f.senders_to_cp_60m", (60, False): "f.payers_60m",
    }),
    (_COUNT + r"(?:different|distinct) devices (?:used for|among|in) (?:earlier )?logins?" + _CUSTOMER, {(60, False): "f.devices_60m"}),
    (_COUNT + r"(?:different|distinct) customers (?:among|in) (?:earlier )?logins? or transfers?" + _DEVICE, {(60, False): "f.dev_people_60m"}),
    (_COUNT + r"transfers? or mfs cash[- ]outs?" + _DEVICE + r" (?:of|for) (?:at least 10000(?: taka)?|10000(?: taka)? or more)", {(60, False): "f.dev_big_60m"}),
    (_TOTAL + r"transfers? or logins?" + _CUSTOMER, {(60, False): "f.cust_amt_60m"}),
    (_TOTAL + r"transfers?" + _ACCOUNT + r" to (?:new payees|payees (?:the |this )?customer (?:has )?never paid before)", {(90, False): "f.out_new_sum_90m"}),
))


@lru_cache(maxsize=8192)
def fact_for(subject: str) -> str:
    """Resolve a normalized subject, retaining undefined facts under unknown.*.

    A trailing comma (", including this one,") is not part of the name. When
    the subject is not recognised, it is tried once more without "the" after
    a preposition ("among the MFS cash-outs" reads as "among MFS cash-outs").
    """
    subject = re.sub(r"^(?:the|a|an) ", "", subject.strip().rstrip(" ,"))
    name = _lookup(subject)
    if name is None:
        simpler = re.sub(r"\b(among|across|in|of|from|for|with|on|by|over|to) the ", r"\1 ", subject)
        if simpler != subject:
            name = _lookup(simpler)
    return name or f"unknown.{subject}"


def _lookup(subject: str) -> str | None:
    for pattern, name in _SUBJECTS:
        if pattern.fullmatch(subject):
            return name
    for name, event in _SINCE.items():
        if re.fullmatch(rf"(?:whole |full )?minutes since (?:the )?(?:(?:same |this )?(?:customer|account)'s )?(?:last |latest |most recent )?{event}(?: (?:of|for) (?:the |this )?same (?:customer|account))?", subject):
            return name
    window = _WINDOW.search(subject)
    if window:
        for pattern, keys in _WINDOW_FEATURES:
            if pattern.fullmatch(subject[:window.start()]):
                # Match digits as text so an unknown window never reaches int().
                digits = window["window"].lstrip("0") or "0"
                for (minutes, included), name in keys.items():
                    if digits == str(minutes) and bool(window["include"]) == included:
                        return name
                break
    return None


def spoken_value(text: str) -> str | None:
    """Return a published enum value for a complete phrase, if one matches."""
    result = _VALUES.get(re.sub(r"^(?:the|a|an) ", "", text))
    return result.value if result is not None else None


def implied_leaf(text: str) -> tuple[str, str | bool] | None:
    """Resolve English predicates that carry their own equality value."""
    entry = re.fullmatch(
        r"(?:(?:the |this )?card (?:was|is) used|(?:the |this )?(?:card )?payment (?:was|is) made|it (?:was|is) (?:made|used|paid))"
        r" (online|at (?:a |the )?point of sale|in person at (?:a |the )?point of sale)",
        text,
    )
    if entry:
        return "event.entry_mode", "ONLINE" if entry[1] == "online" else "POS"
    if re.fullmatch(
        r"(?:it|this|the (?:transaction|event|payment|transfer|cash-out)) (?:happened|was made|took place|is)"
        r" in (?:the )?customer's (?:home (?:district|city|location|geo)|usual (?:city|district)(?: or district)?)",
        text,
    ):
        return "txn.geo_is_home", True
    if re.fullmatch(r"(?:(?:it(?:'s| is)|this is) (?:a )?transfer to )?(?:a |the |this )?payee (?:they|(?:this|the) customer) (?:has |have )?never paid before|(?:it(?:'s| is) a transfer to a )?new payee|(?:the |this )?payee is new", text):
        return "counterparty.is_new", True
    if re.fullmatch(r"(?:the |this )?payee (?:is (?:a )?confirmed fraudster|has been confirmed as a fraudster)", text):
        return "counterparty.confirmed_fraud", True
    if re.fullmatch(r"(?:it(?:'s| is| was) |this (?:was|is) |(?:the |this )?(?:transfer|money) (?:was|is) )?sent (?:by|over|via) (?:npsb|beftn|rtgs|internal)", text):
        return "event.rail", text.split()[-1].upper()
    event = re.fullmatch(r"(?:it(?:'s| is)|this is) (?:a |an )?(.+)", text)
    if event and event[1] in _EVENT_TYPES:
        return "event.type", _EVENT_TYPES[event[1]].value
    age = re.fullmatch(r"(?:(?:the )?customer is )?(aged .+)", text)
    if age and (value := spoken_value(age[1])) is not None:
        return "event.customer.age_band", value
    segment = re.fullmatch(r"(?:(?:the )?customer is (?:a |an )?)?(student|salaried|business|elderly|expat family|general)(?: customers?)?", text)
    if segment:
        return "event.customer.segment", _VALUES[segment[1]].value
    return None


_SPOKEN_THRESHOLD = r"(?:(?:at least|no more than|more than|less than) -?[0-9]+|-?[0-9]+ or (?:more|less))"


def verbal_comparison(text: str) -> str:
    """Convert inflected historical comparisons into subject/predicate order."""
    elapsed = re.fullmatch(r"(?:(?:the |this )?customer's |their )(?:(?:latest |last )?(sim swap|device change|password reset|failed login|successful login) (?:happened|was)|(sim) was swapped) (.+)", text)
    if elapsed:
        event = elapsed[1] or "sim swap"
        return f"minutes since the customer's last {event} is {elapsed[3]}"
    payee = re.fullmatch(
        r"(?:(?:the |this )?customer first paid (?:the |this )?payee|(?:the |this )?payee was first paid(?: by (?:the |this )?customer)?)"
        r" (.+ days? ago.*)",
        text,
    )
    if payee:
        return f"days ago the customer first paid the payee is {payee[1]}"
    added = re.fullmatch(
        r"(?:(?:the |this )?customer (?:last )?added (?:the |this )?payee as a beneficiary|(?:the |this )?payee was (?:last )?added as a beneficiary)"
        r" (.+ minutes? ago.*)",
        text,
    )
    if added:
        return f"minutes since the customer last added the payee as a beneficiary is {added[1]}"
    logins = re.fullmatch(rf"(?:the |this )?customer (?:has )?failed to log in ({_SPOKEN_THRESHOLD}) times? (.+)", text)
    if logins and _WINDOW.fullmatch(" " + logins[2]):
        return f"number of failed logins of the same customer {logins[2]} is {logins[1]}"
    outgoing = re.fullmatch(rf"(?:(?:the |this )?account) (?:has )?(?:already )?(?:sent|made) ({_SPOKEN_THRESHOLD}) (outgoing payments?(?: \([^()]+\))?) (.+)", text)
    if outgoing and _WINDOW.fullmatch(" " + outgoing[3]):
        return f"number of {outgoing[2]} from the same account {outgoing[3]} is {outgoing[1]}"
    return text
