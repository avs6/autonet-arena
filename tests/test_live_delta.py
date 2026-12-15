from anl4.incidents.store import Symptom


def test_socket_sends_a_snapshot_then_only_what_changed(client, runtime):
    with client.websocket_connect("/ws/live") as socket:
        snapshot = socket.receive_json()
        assert snapshot["type"] == "snapshot" and snapshot["data"]["topology"]["rev"] == 1
        assert snapshot["data"]["incidents"] == []
        incident = runtime.incidents.new("cran-1-gnb-1", 1)
        incident.symptoms.append(Symptom("gnb_not_running", "cran-1-gnb-1", incident.opened_at, incident.opened_at))
        runtime.touch()
        delta = socket.receive_json()
        assert delta["type"] == "delta" and set(delta["data"]) == {"incidents"}
        assert delta["data"]["incidents"][0]["scope"] == "cran-1-gnb-1"


def test_socket_without_identity_is_closed(runtime):
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    import pytest
    from anl4.api.security import NetworkScope
    from anl4.app import create_app
    app = create_app(runtime)
    lan = TestClient(app, client=("192.168.50.20", 4000))
    app.user_middleware.clear()
    app.middleware_stack = None
    app.add_middleware(NetworkScope, lan_subnet="192.168.50.0/24")
    with pytest.raises(WebSocketDisconnect):
        with lan.websocket_connect("/ws/live") as socket:
            socket.receive_json()
