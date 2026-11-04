"""Request safety around every API call.

One plain ASGI middleware that, for each HTTP request:

- refuses a body larger than the limit with 413 before anything parses it
  (by Content-Length, and again while counting the bytes actually received)
- gives the request an id, returned in the X-Request-ID header
- turns any unhandled error into a plain 500 that holds no exception text,
  stack trace or request content
- logs one line of metadata: method, path, status, time, request id, and the
  error type if there was one. Never the body, never the query string.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOGGER = logging.getLogger("contextguard.api")
REQUEST_ID_HEADER = "X-Request-ID"


class BodyTooLarge(Exception):
    pass


async def send_json(send: Send, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class SafetyMiddleware:
    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def _read_body(self, scope: Scope, receive: Receive) -> bytes:
        """The whole body, or BodyTooLarge as soon as it passes the limit."""
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = 0
                if declared > self.max_body_bytes:
                    raise BodyTooLarge
        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":  # client went away
                break
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_body_bytes:
                raise BodyTooLarge
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        return b"".join(chunks)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid.uuid4().hex[:16]
        started = time.perf_counter()
        state: dict[str, Any] = {"status": None, "error": None}

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                MutableHeaders(scope=message).append(REQUEST_ID_HEADER, request_id)
            await send(message)

        try:
            try:
                body = await self._read_body(scope, receive)
            except BodyTooLarge:
                await send_json(
                    send_with_id,
                    413,
                    {
                        "detail": f"The request is larger than {self.max_body_bytes:,} bytes.",
                        "code": "too_large",
                    },
                )
                return

            delivered = False

            async def replay() -> Message:
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()

            await self.app(scope, replay, send_with_id)
        except Exception as exc:  # the text and trace could hold request content
            state["error"] = type(exc).__name__
            if state["status"] is None:
                await send_json(
                    send_with_id,
                    500,
                    {
                        "detail": f"Internal error. Request id {request_id}.",
                        "code": "internal",
                    },
                )
        finally:
            entry = {
                "request_id": request_id,
                "method": scope.get("method"),
                "path": scope.get("path"),
                "status": state["status"],
                "ms": round((time.perf_counter() - started) * 1000),
            }
            if state["error"]:
                entry["error"] = state["error"]
            LOGGER.info(json.dumps(entry))
