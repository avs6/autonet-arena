"""Who is calling, and may they? Every write route depends on `require(role)`.

Identity comes from a bearer token (users.json) or, for the operator console served by this
process, from a loopback request carrying the console header and a same-origin Origin. The
console identity is one person ("local-operator"); two-person approval needs a second token.
"""

from __future__ import annotations

from ipaddress import ip_address, ip_network

from fastapi import Depends, HTTPException, Request, WebSocket
from starlette.responses import PlainTextResponse

RANK = {"viewer": 0, "partner": 1, "operator": 2, "admin": 3}
LOCAL_OPERATOR = {"name": "local-operator", "role": "admin", "partner_id": None}


class NetworkScope:
    """Only loopback and the configured LAN may reach the console at all."""

    def __init__(self, app, lan_subnet=None):
        self.app = app
        self.lan = ip_network(lan_subnet, strict=True) if lan_subnet else None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        try:
            client = ip_address(scope["client"][0]) if scope.get("client") else None
        except ValueError:
            client = None
        if client is not None and (client.is_loopback or (self.lan and client in self.lan)):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        return await PlainTextResponse("Console access is limited to the configured network.", 403)(
            scope, receive, send)


def _loopback(connection) -> bool:
    try:
        return bool(connection.client) and ip_address(connection.client.host).is_loopback
    except ValueError:
        return False


def _token_user(connection, token: str | None):
    if not token:
        return None
    return connection.app.state.runtime.users.authenticate(token)


def identity(request: Request) -> dict | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return _token_user(request, header.split(" ", 1)[1].strip())
    origin = request.headers.get("origin")
    same_origin = not origin or origin == f"{request.url.scheme}://{request.url.netloc}"
    if request.headers.get("x-anl4-console") == "1" and same_origin and _loopback(request):
        return dict(LOCAL_OPERATOR)
    return None


def require(role: str):
    def guard(request: Request) -> dict:
        user = identity(request)
        if user is None:
            raise HTTPException(401, "Sign in: send a bearer token, or use the console on this machine.")
        if RANK.get(user["role"], -1) < RANK[role]:
            raise HTTPException(403, f"This needs the {role} role.")
        return user
    guard.required_role = role  # read by the route walker test
    return Depends(guard)


def websocket_user(socket: WebSocket) -> dict | None:
    token = socket.query_params.get("token")
    if token:
        return _token_user(socket, token)
    return dict(LOCAL_OPERATOR) if _loopback(socket) else None
