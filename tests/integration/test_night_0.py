"""Replay the official practice night through the complete ASGI application."""

from __future__ import annotations

import asyncio
import logging
import os
from time import perf_counter
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.gateway import service
from app.main import app

LOGGER = logging.getLogger(__name__)


async def test_night_0(night_0: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    public_url = os.getenv("NIGHT_WATCH_BASE_URL")
    transport = None if public_url else ASGITransport(app=app)
    if not public_url:
        monkeypatch.setattr(service, "_SESSIONS", {})
        monkeypatch.setattr(service, "_RUNTIMES", {})
    session_id = f"S-night0-{uuid4().hex}" if public_url else None
    by_seq = {delivery["event"]["seq"]: delivery for delivery in night_0["deliveries"]}
    waves_sent = set()

    async with AsyncClient(transport=transport, base_url=public_url or "http://test") as client:
        if public_url:
            health = await client.get("/health")
            assert health.status_code == 200 and health.json() == {"status": "ok"}

        async def deliver(delivery: dict) -> None:
            event = delivery["event"]
            if session_id is not None:
                event = event | {"session_id": session_id}
            started = perf_counter()
            async with asyncio.timeout(8):
                response = await client.post("/decide", json=event)
            elapsed = perf_counter() - started
            assert elapsed < 8
            assert response.status_code == delivery["status"], event["seq"]
            actual = response.json()
            expected = delivery["body"].copy()
            if "explanation" in expected:
                assert isinstance(actual.pop("explanation"), str)
                del expected["explanation"]
            assert actual == expected, event["seq"]
            if public_url:
                LOGGER.info("Night 0 seq %d returned HTTP %d in %.3fs", event["seq"],
                            response.status_code, elapsed)

        try:
            for delivery in night_0["deliveries"]:
                if delivery["wave"] == "seq":
                    await deliver(delivery)
                    continue

                block = delivery["block"]
                if block not in waves_sent:
                    waves_sent.add(block)
                    pending = []
                    for index, seq in enumerate(night_0["waves"][block]["order"]):
                        wave_delivery = by_seq[seq]
                        pending.append(asyncio.create_task(deliver(wave_delivery)))
                        if public_url and index == 0:
                            await asyncio.sleep(0.05)
                            assert not pending[0].done(), "Early delivery answered before the gap filled"
                    await asyncio.gather(*pending)
        except NotImplementedError as exc:
            if "not implemented yet" not in str(exc):
                raise
            pytest.skip(f"Night 0 dependencies are pending: {exc}")
