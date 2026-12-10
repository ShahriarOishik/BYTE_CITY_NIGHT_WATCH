"""Gateway and session management. **Owner: Member 1.**

Owns HTTP endpoints, request validation, session management, concurrency,
event sequencing, gap timeout, idempotency and response caching.

The gateway is the sole owner of event sequencing, response caching and
committing events to history.
"""

__all__ = ["routes", "service"]
