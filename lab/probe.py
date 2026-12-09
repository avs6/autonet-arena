"""Issue the edge health request through the subscriber tunnel."""

import json
import socket
import time
from http.client import HTTPException, HTTPResponse

TUNNEL = "uesimtun0"
EDGE_IP = "10.203.30.10"
EDGE_PORT = 8080
EXPECTED_BODY = b"anl4-edge-ok"


def probe() -> dict:
    started = time.monotonic()
    result = {"interface": TUNNEL, "destination": f"{EDGE_IP}:{EDGE_PORT}"}
    try:
        socket.if_nametoindex(TUNNEL)
    except OSError:
        return {**result, "status": "missing_tunnel"}

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
            connection.settimeout(2)
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, TUNNEL.encode() + b"\0")
            connection.connect((EDGE_IP, EDGE_PORT))
            result["source_ip"] = connection.getsockname()[0]
            connection.sendall(b"GET /health HTTP/1.0\r\nHost: anl4-edge\r\n\r\n")
            with HTTPResponse(connection) as response:
                response.begin()
                healthy = response.status == 200 and response.read(256).strip() == EXPECTED_BODY
                result["http_status"] = response.status
            result["status"] = "healthy" if healthy else "unexpected_response"
    except (HTTPException, OSError, ValueError) as error:
        result.update(status="unreachable", detail=str(error))
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return result


if __name__ == "__main__":
    observation = probe()
    print(json.dumps(observation))
    raise SystemExit(0 if observation["status"] == "healthy" else 1)
