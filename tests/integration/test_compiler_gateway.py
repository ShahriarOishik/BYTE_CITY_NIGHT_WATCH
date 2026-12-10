"""Verify real compiler failures at the HTTP boundary."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.gateway import service
from app.main import app


async def test_malformed_update_returns_422_and_preserves_compiled_rules(
    night_0: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service, "_SESSIONS", {})
    monkeypatch.setattr(service, "_RUNTIMES", {})
    events = {delivery["event"]["type"]: delivery["event"] for delivery in night_0["deliveries"]}
    start = deepcopy(events["SESSION_START"])
    policy = start["config"]["rules"]
    policy["rules"] = [{
        "id": "R-original",
        "priority": 1,
        "enabled": True,
        "text": "If the amount is at least 15000 Taka, decline it as mule activity "
                "and don't check any further rules.",
    }]
    bad_update = {
        **events["RULES_UPDATE"],
        "seq": 2,
        "rules": {
            "version": "malformed",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{
                **policy["rules"][0],
                "text": "If the amount is missing or null true, approve it with "
                        "no fraud reason and keep checking the rest.",
            }],
        },
    }
    transfer = dict(events["TRANSFER"], seq=3)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/decide", json=start)
        assert response.status_code == 200 and response.json()["decision"] == "ACK"
        for _ in range(2):
            failed = await client.post("/decide", json=bad_update)
            assert (failed.status_code, failed.json()) == (422, {"error": "COMPILATION_FAILED"})
        response = await client.post("/decide", json=transfer)
        assert response.status_code == 200
        money = response.json()
        assert money["decision"] == "DECLINE"
        assert money["matched_rules"] == ["R-original"]
        assert money["balance_after"] == start["config"]["accounts"][0]["balance"]
