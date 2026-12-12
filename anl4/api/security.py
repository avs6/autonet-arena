"""Console host and client scope, plus the same-origin write guard."""

from ipaddress import ip_address, ip_network

from fastapi import HTTPException, Request
from starlette.responses import PlainTextResponse


class ConsoleNetworkScope:
    """Apply the same source address policy to HTTP and WebSocket requests."""

    def __init__(self, app, lan_subnet=None):
        self.app = app
        self.lan_subnet = ip_network(lan_subnet, strict=True) if lan_subnet else None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        address = scope.get("client")
        try:
            client = ip_address(address[0]) if address else None
        except ValueError:
            client = None
        if client is not None and (client.is_loopback or self.lan_subnet and client in self.lan_subnet):
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await PlainTextResponse("Console access is limited to the configured network.", status_code=403)(
                scope, receive, send)


def local_write(request: Request):
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    if request.headers.get("x-anl4-console") != "1" or (origin and origin != expected):
        raise HTTPException(403, "This action requires the local operator console.")


def bearer_user(request: Request):
    users = getattr(request.app.state, "users", None)
    header = request.headers.get("authorization", "")
    if users is None or not header.lower().startswith("bearer "):
        return None
    return users.authenticate(header.split(" ", 1)[1].strip())


def _local_operator(request: Request) -> bool:
    if request.headers.get("x-anl4-console") != "1":
        return False
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    return not origin or origin == expected


def operator_write(request: Request):
    """A local operator console or an operator/admin bearer token."""
    if _local_operator(request):
        return
    user = bearer_user(request)
    if user and user.get("role") in {"admin", "operator"}:
        return
    raise HTTPException(403, "Operator access required.")


def admin_write(request: Request):
    """User administration is local or restricted to the admin role."""
    if _local_operator(request):
        return
    user = bearer_user(request)
    if user and user.get("role") == "admin":
        return
    raise HTTPException(403, "Admin access required.")
