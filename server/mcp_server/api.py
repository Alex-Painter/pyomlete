"""How the MCP tools reach Omlete: through its own HTTP API, as the web and iOS apps do.

Every tool is a request to a route in main.py, so an agent gets exactly what a
person gets in the apps: the same validation, the same answers and the same
side effects (analytics, pushes, Chef's memory). Nothing here touches the
database, so a route and its tool cannot drift apart.

Mounted in the API server the requests go straight into the app in memory
(`use_app`). Run on its own (`python -m mcp_server`) they go over the network
to a deployed API (`use_url`).
"""

from typing import Any

import httpx
from mcp.server.fastmcp.exceptions import ToolError

# Longer than the slowest route an agent waits on: planning a week or a Chef
# reply, which are model calls of a minute or two.
REMOTE_TIMEOUT = httpx.Timeout(300, connect=10)

_transport: httpx.AsyncBaseTransport | None = None
_base_url = "http://omlete.internal"


_in_process = False


def use_app(app) -> None:
    """Send the tools' requests into this ASGI app, in memory."""
    global _transport, _base_url, _in_process
    # A crash in a route comes back as the 500 the apps would see, not as the exception.
    _transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    _base_url = "http://omlete.internal"
    _in_process = True


def use_url(url: str) -> None:
    """Send the tools' requests to a deployed Omlete API, such as https://omlete-api.up.railway.app."""
    global _transport, _base_url, _in_process
    _transport = httpx.AsyncHTTPTransport(retries=1)
    _base_url = url.rstrip("/")
    _in_process = False


def _outer_origin() -> str | None:
    """The scheme and host the agent reached /mcp on, while a tool runs for an HTTP request.

    In-process requests carry it, so a route that builds a URL from its own
    request (Google's calendar callback) builds the API's real one.
    """
    from mcp_server.tools import mcp

    try:
        request = mcp.get_context().request_context.request
    except (LookupError, ValueError, AttributeError):
        return None
    host = request.headers.get("host") if request is not None else None
    return f"{request.url.scheme}://{host}" if host else None


def _client() -> httpx.AsyncClient:
    if _transport is None:
        raise ToolError("This MCP server isn't connected to an Omlete API.")
    base = (_outer_origin() if _in_process else None) or _base_url
    return httpx.AsyncClient(transport=_transport, base_url=f"{base}/api", timeout=REMOTE_TIMEOUT)


def _detail(response: httpx.Response) -> str:
    """The route's own words for a refusal, which are written for people."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:300] or response.reason_phrase
    detail = body.get("detail", body) if isinstance(body, dict) else body
    if isinstance(detail, list):
        # FastAPI's 422: say which field and why, without the noise.
        return "; ".join(
            f"{'.'.join(str(p) for p in e.get('loc', [])[1:]) or 'request'}: {e.get('msg')}"
            for e in detail
            if isinstance(e, dict)
        ) or str(detail)
    if isinstance(detail, dict):
        return detail.get("message") or detail.get("detail") or str(detail)
    return str(detail)


async def raw(method: str, path: str, **kwargs) -> httpx.Response:
    """The response to one request, whatever its status."""
    async with _client() as client:
        try:
            return await client.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            raise ToolError(f"Couldn't reach Omlete: {exc.__class__.__name__}") from exc


async def call(method: str, path: str, **kwargs) -> Any:
    """The JSON answer to one request. A refusal becomes a ToolError in the route's words."""
    response = await raw(method, path, **kwargs)
    if response.status_code >= 400:
        raise ToolError(f"{_detail(response)} ({response.status_code})")
    if response.status_code == 204 or not response.content:
        return None
    return response.json()


async def get(path: str, **params) -> Any:
    return await call("GET", path, params={k: v for k, v in params.items() if v is not None})


async def post(path: str, body: Any = None, **kwargs) -> Any:
    return await call("POST", path, json=body, **kwargs)


async def put(path: str, body: Any = None, **kwargs) -> Any:
    return await call("PUT", path, json=body, **kwargs)


async def patch(path: str, body: Any = None) -> Any:
    return await call("PATCH", path, json=body)


async def delete(path: str) -> Any:
    return await call("DELETE", path)
