"""The Night Watch HTTP endpoints."""

from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.exceptions import MalformedJsonError, NightWatchError
from app.gateway.routes import error_response, parse_event
from app.gateway.service import handle_event

app = FastAPI(
    title="Night Watch",
    description="Real-time fraud rules for Byte City Bank.",
    version="0.1.0",
)


@app.get("/health")
async def health() -> dict[str, str]:
    """Return the readiness response without changing state."""
    return {"status": "ok"}


def _reject_json_constant(value: str) -> None:
    raise ValueError(value)


@app.post("/decide")
async def decide(request: Request) -> JSONResponse:
    """Return the result for one event, or the official validation error."""
    try:
        try:
            payload = json.loads(await request.body(), parse_constant=_reject_json_constant)
        except (ValueError, RecursionError) as exc:
            raise MalformedJsonError() from exc
        event = parse_event(payload)
    except NightWatchError as exc:
        result = error_response(exc)
    else:
        result = await handle_event(event)
    return JSONResponse(status_code=result.status_code, content=result.body)


__all__ = ["app"]
