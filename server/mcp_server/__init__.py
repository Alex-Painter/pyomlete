"""Omlete over MCP, so another agent can do anything a person can in the apps (docs/MCP.md).

`endpoint` is the Streamable HTTP endpoint main.py serves at /mcp. It answers
only requests that carry MCP_TOKEN, and nothing at all while MCP_TOKEN is unset,
so deploying it opens nothing until the token is set on Railway.
"""

import hmac
import json
import logging
import os
import re
from urllib.parse import parse_qs

from mcp_server import api
from mcp_server.tools import mcp

__all__ = ["api", "mcp", "endpoint", "new_session_manager"]


def new_session_manager():
    """A fresh session manager for `endpoint` to hand requests to, to run for the app's lifetime.

    One runs once, so each start of the app (main.py's lifespan, each test) needs its own.
    FastMCP only builds one lazily and keeps it in `_session_manager`, so that is
    reset here; tests/test_mcp_tools.py starts the app several times, which
    catches an SDK upgrade that changes this.
    """
    mcp._session_manager = None
    mcp.streamable_http_app()
    return mcp.session_manager


class _HideToken(logging.Filter):
    """Keeps `?token=` out of uvicorn's access log, which Railway keeps."""

    _token = re.compile(r"([?&]token=)[^&\s]*")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                self._token.sub(r"\1[hidden]", a) if isinstance(a, str) else a for a in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(_HideToken())


def _presented(scope) -> str | None:
    """The token a request carries: `Authorization: Bearer <token>`, or `?token=` for clients that can't set headers."""
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            scheme, _, token = value.decode("latin-1").partition(" ")
            if scheme.lower() == "bearer" and token.strip():
                return token.strip()
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    return query.get("token", [None])[0]


async def _refuse(send, status: int, detail: str, headers: list | None = None) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), *(headers or [])],
    })
    await send({"type": "http.response.body", "body": body})


async def _handle(scope, receive, send) -> None:
    expected = os.environ.get("MCP_TOKEN", "")
    if not expected:
        await _refuse(send, 503, "MCP isn't set up on this server: set MCP_TOKEN.")
        return
    presented = _presented(scope) or ""
    if not hmac.compare_digest(presented.encode(), expected.encode()):
        await _refuse(
            send, 401, "Send the Omlete MCP token as a Bearer token.", [(b"www-authenticate", b"Bearer")]
        )
        return
    await mcp.session_manager.handle_request(scope, receive, send)


class _Endpoint:
    """The MCP endpoint, behind the household's token.

    A class, not a function, so Starlette's Route hands it the raw ASGI call
    rather than wrapping it as a request handler.
    """

    async def __call__(self, scope, receive, send) -> None:
        await _handle(scope, receive, send)


endpoint = _Endpoint()
