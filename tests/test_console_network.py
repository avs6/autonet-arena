import unittest

from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from anl4.api.security import ConsoleNetworkScope


class ConsoleNetworkTests(unittest.TestCase):
    @staticmethod
    def app(subnet=None):
        app = FastAPI()
        app.add_middleware(ConsoleNetworkScope, lan_subnet=subnet)

        @app.get("/")
        def page():
            return {"ok": True}

        @app.websocket("/ws")
        async def feed(socket: WebSocket):
            await socket.accept()
            await socket.send_text("ready")
            await socket.close()

        return app

    def test_loopback_only_by_default(self):
        app = self.app()
        with TestClient(app, client=("127.0.0.1", 42000)) as local:
            self.assertEqual(local.get("/").status_code, 200)
        with TestClient(app, client=("192.168.1.42", 42000)) as remote:
            self.assertEqual(remote.get("/").status_code, 403)

    def test_lan_scope_applies_to_http_and_websocket(self):
        app = self.app("192.168.1.0/24")
        with TestClient(app, client=("192.168.1.42", 42000)) as allowed:
            self.assertEqual(allowed.get("/").status_code, 200)
            with allowed.websocket_connect("/ws") as socket:
                self.assertEqual(socket.receive_text(), "ready")
        with TestClient(app, client=("192.168.2.42", 42000)) as denied:
            self.assertEqual(denied.get("/", headers={"X-Forwarded-For": "192.168.1.42"}).status_code, 403)
            with self.assertRaises(WebSocketDisconnect):
                with denied.websocket_connect("/ws"):
                    self.fail("Client outside the LAN was admitted to the feed")
