"""Replay the official practice night through the complete ASGI application."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.gateway import service
from app.main import app


async def test_night_0(night_0: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "_SESSIONS", {})
    monkeypatch.setattr(service, "_RUNTIMES", {})
    by_seq = {delivery["event"]["seq"]: delivery for delivery in night_0["deliveries"]}
    waves_sent = set()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        async def deliver(delivery: dict) -> None:
            async with asyncio.timeout(8):
                response = await client.post("/decide", json=delivery["event"])
            assert response.status_code == delivery["status"], delivery["event"]["seq"]
            actual = response.json()
            expected = delivery["body"].copy()
            if "explanation" in expected:
                assert isinstance(actual.pop("explanation"), str)
                del expected["explanation"]
            assert actual == expected, delivery["event"]["seq"]

        try:
            for delivery in night_0["deliveries"]:
                if delivery["wave"] == "seq":
                    await deliver(delivery)
                    continue

                block = delivery["block"]
                if block not in waves_sent:
                    waves_sent.add(block)
                    pending = []
                    for seq in night_0["waves"][block]["order"]:
                        wave_delivery = by_seq[seq]
                        pending.append(asyncio.create_task(deliver(wave_delivery)))
                        await asyncio.sleep(0)
                    await asyncio.gather(*pending)
        except NotImplementedError as exc:
            if "not implemented yet" not in str(exc):
                raise
            pytest.skip(f"Night 0 dependencies are pending: {exc}")
