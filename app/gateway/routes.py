"""Project the official wire schema into the shared event model."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from app.core.constants import (
    FRAUD_REASON_CODES,
    RULE_DECISIONS,
    TIMEZONE_OFFSET,
    AgeBand,
    EntryMode,
    EventType,
    Rail,
    ReasonCode,
    Segment,
)
from app.core.exceptions import (
    InvalidFieldError,
    MalformedJsonError,
    MissingFieldError,
    NightWatchError,
    UnknownEventTypeError,
)
from app.core.models import (
    AccountConfig,
    Beneficiary,
    Counterparty,
    Customer,
    Event,
    HTTPResult,
    Merchant,
    RawDefault,
    RawRule,
    RawRuleset,
    SessionConfig,
)

ENVELOPE = ("session_id", "seq", "type", "ts", "received_at")
MONEY_FIELDS = ("customer", "account_id", "amount")
EVENT_FIELDS = {
    EventType.ANALYST_VERDICT: ("ref_seq", "verdict"),
    EventType.BENEFICIARY_ADD: ("customer", "beneficiary"),
    EventType.BILL_PAY: (*MONEY_FIELDS, "biller_category"),
    EventType.CARD_TXN: (*MONEY_FIELDS, "card_id", "merchant", "entry_mode"),
    EventType.DEVICE_CHANGE: ("customer", "old_device_id", "new_device_id"),
    EventType.LOGIN: ("customer", "device_id", "geo", "success"),
    EventType.MFS_CASHOUT: (*MONEY_FIELDS, "agent_id", "geo"),
    EventType.PASSWORD_RESET: ("customer", "device_id", "method"),
    EventType.REMITTANCE_IN: (*MONEY_FIELDS, "source_country"),
    EventType.RULES_UPDATE: ("rules",),
    EventType.SALARY_CREDIT: (*MONEY_FIELDS, "source"),
    EventType.SESSION_END: (),
    EventType.SESSION_START: ("config",),
    EventType.SIM_SWAP: ("customer",),
    EventType.TRANSFER: (*MONEY_FIELDS, "rail", "device_id", "geo", "counterparty"),
}
MEMO_TYPES = {EventType.TRANSFER, EventType.MFS_CASHOUT}
BLOCKS = {
    "customer": Customer,
    "counterparty": Counterparty,
    "beneficiary": Beneficiary,
    "merchant": Merchant,
    "config": SessionConfig,
    "default": RawDefault,
}
TIMESTAMP_FIELDS = {"ts", "received_at", "night_start", "night_end"}
DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
TIMESTAMP = DATE + r"T[0-9]{2}:[0-9]{2}:[0-9]{2}" + re.escape(TIMEZONE_OFFSET)


def _project(payload: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise InvalidFieldError("Expected an object")
    result = {}
    for field in fields:
        value = payload.get(field)
        if field not in payload or (value is None and field != "first_seen"):
            raise MissingFieldError(field)
        if field in BLOCKS:
            value = _project(value, tuple(BLOCKS[field].model_fields))
        elif field == "rules":
            # The name is used for the ruleset object and its nested rule array.
            if fields == tuple(RawRuleset.model_fields):
                if not isinstance(value, list):
                    raise InvalidFieldError(field)
                value = [_project(rule, tuple(RawRule.model_fields)) for rule in value]
            else:
                value = _project(value, tuple(RawRuleset.model_fields))
        elif field == "accounts":
            if not isinstance(value, list):
                raise InvalidFieldError(field)
            value = [_project(account, tuple(AccountConfig.model_fields)) for account in value]
        elif field in TIMESTAMP_FIELDS or (field == "first_seen" and value is not None):
            pattern = DATE if field == "first_seen" else TIMESTAMP
            if not isinstance(value, str) or not re.fullmatch(pattern, value):
                raise InvalidFieldError(field)
        result[field] = value
    return result


def parse_event(payload: Any) -> Event:
    """Return a validated event from one JSON object without touching state.

    Raises MalformedJsonError, MissingFieldError, InvalidFieldError or
    UnknownEventTypeError for the corresponding official validation failures.
    """
    if not isinstance(payload, dict):
        raise MalformedJsonError()
    envelope = _project(payload, ENVELOPE)
    if not isinstance(envelope["type"], str):
        raise InvalidFieldError("type")
    try:
        event_type = EventType(envelope["type"])
    except ValueError as exc:
        raise UnknownEventTypeError() from exc

    fields = _project(payload, EVENT_FIELDS[event_type])
    if event_type in MEMO_TYPES and "memo" in payload:
        fields["memo"] = payload["memo"]
    try:
        event = Event.model_validate_json(json.dumps(envelope | fields), strict=True)
    except ValidationError as exc:
        raise InvalidFieldError(str(exc.errors(include_input=False)[0]["loc"])) from exc
    _validate_values(event)
    return event


def validate_event(event: Event) -> None:
    """Validate a constructed Event without touching state.

    Raises MissingFieldError or InvalidFieldError for schema violations.
    Account membership is validated by the service against session state.
    """
    parse_event(event.model_dump(mode="json", exclude_unset=True))


def _validate_values(event: Event) -> None:
    if event.seq < 1 or (event.seq == 1) != (event.type == EventType.SESSION_START):
        raise InvalidFieldError("seq")
    if event.received_at < event.ts:
        raise InvalidFieldError("received_at")
    if event.amount is not None and event.amount <= 0:
        raise InvalidFieldError("amount")
    if event.ref_seq is not None and event.ref_seq < 1:
        raise InvalidFieldError("ref_seq")
    if event.entry_mode is not None and event.entry_mode not in EntryMode:
        raise InvalidFieldError("entry_mode")
    if event.customer is not None:
        customer = event.customer
        if customer.segment not in Segment or customer.age_band not in AgeBand:
            raise InvalidFieldError("customer segment or age_band")
        if min(customer.account_age_days, customer.last_active_days, customer.avg_monthly_out) < 0:
            raise InvalidFieldError("customer metrics")
    if event.counterparty is not None:
        if event.rail == Rail.INTERNAL and event.counterparty.account_id == event.account_id:
            raise InvalidFieldError("counterparty.account_id")
        first_seen = event.counterparty.first_seen
        if first_seen is not None and first_seen > event.ts.date():
            raise InvalidFieldError("counterparty.first_seen")

    raw = event.rules
    if event.config is not None:
        config = event.config
        if config.night_end <= config.night_start:
            raise InvalidFieldError("night_end")
        if config.hold_capacity_per_hour < 0 or config.gap_timeout_ms <= 0:
            raise InvalidFieldError("hold capacity or gap timeout")
        account_ids = {account.account_id for account in config.accounts}
        customer_ids = {account.customer_id for account in config.accounts}
        if len(account_ids) != len(config.accounts) or len(customer_ids) != len(config.accounts):
            raise InvalidFieldError("duplicate account or customer")
        raw = config.rules
    if raw is not None:
        if raw.default.decision not in RULE_DECISIONS or (
            raw.default.reason != ReasonCode.NONE and raw.default.reason not in FRAUD_REASON_CODES
        ):
            raise InvalidFieldError("rules.default")
        if len({rule.id for rule in raw.rules}) != len(raw.rules):
            raise InvalidFieldError("duplicate rule id")


def error_response(exc: NightWatchError) -> HTTPResult:
    """Return the official status and error body without changing state."""
    return HTTPResult.error(exc.error_code)


__all__ = ["error_response", "parse_event", "validate_event"]
