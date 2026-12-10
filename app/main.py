"""The Night Watch FastAPI application. **Owner: Member 1.**

Exposes the two endpoints the grader calls:

``GET /health``
    Returns ``{"status": "ok"}`` with HTTP 200. The grader waits up to 90
    seconds for this before the first night.

``POST /decide``
    Receives one event as JSON and returns one response.

This file is Phase 0's skeleton: the application object, the routes and the
health endpoint are in place and working; the ``/decide`` route delegates to
the gateway, whose implementation is Member 1's job in Phase 1.

Contract
--------
* The health endpoint must answer with HTTP 200 and the exact body
  ``{"status": "ok"}``.
* ``/decide`` must answer within 8 seconds per request.
* Every invalid event answers 4xx with ``{"error": "<CODE>"}``; never a 500
  for a condition the grader can produce.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.constants import ErrorCode
from app.core.exceptions import MalformedJsonError, NightWatchError
from app.core.models import HTTPResult

app = FastAPI(
    title="Night Watch",
    description=(
        "The bank's real-time rule engine. RUET CSE Fest 2K27, "
        "Byte City AI Hackathon, Mission 01."
    ),
    version="0.1.0",
)


@app.get("/health")
async def health() -> dict[str, str]:
    """Readiness probe.

    Returns
    -------
    dict[str, str]
        ``{"status": "ok"}`` with HTTP 200.
    """
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request) -> JSONResponse:
    """Handle one event and return its response.

    Parameters
    ----------
    request:
        The incoming request, whose body is one event as JSON.

    Returns
    -------
    JSONResponse
        The response for the event: HTTP 200 with the decision body, or the
        official error body with the status from Problem Statement 8.4.
    """
    from app.gateway.routes import parse_event
    from app.gateway.service import handle_event

    try:
        try:
            payload = await request.json()
        except Exception as exc:  # noqa: BLE001 - any parse failure is malformed JSON
            raise MalformedJsonError("Request body is not valid JSON") from exc

        if not isinstance(payload, dict):
            raise MalformedJsonError("Request body must be a JSON object")

        event = parse_event(payload)
        result = await handle_event(event)
    except NightWatchError as exc:
        # The gateway's own translation; falls back to the shared mapping
        # while `error_response` is still a skeleton.
        result = _to_error_result(exc)
    except NotImplementedError:
        # Phase 0 skeleton: the gateway is not implemented yet. Answer with
        # the official error shape rather than a 500, so the contract stays
        # visible and the health endpoint keeps working.
        result = HTTPResult.error(ErrorCode.MALFORMED_JSON)

    return JSONResponse(status_code=result.status_code, content=result.body)


def _to_error_result(exc: NightWatchError) -> HTTPResult:
    """Turn an exception into the official error response.

    Parameters
    ----------
    exc:
        The exception raised while handling the request.

    Returns
    -------
    HTTPResult
        The error response, with the status and body from Problem
        Statement 8.4.

    Raises
    ------
    Nothing.

    Notes
    -----
    Pure. Uses the shared ``ERROR_STATUS_CODES`` mapping, so the status and
    the error code can never drift apart.
    """
    from app.gateway.routes import error_response

    try:
        return error_response(exc)
    except NotImplementedError:
        return HTTPResult.error(exc.error_code)


__all__ = ["app"]
