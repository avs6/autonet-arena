"""The console process: one Runtime, the API, the live socket and the React app."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from anl4.api import admin, faults, harness, incidents, live, show, tmf, topology
from anl4.api.security import NetworkScope
from anl4.config import CONFIG, ROOT
from anl4.runtime import Runtime

DIST = ROOT / "frontend" / "dist"


def create_app(runtime: Runtime | None = None, port: int = 8184) -> FastAPI:
    app = FastAPI(title="ANL4 operator console", version="4")
    app.state.runtime = runtime or Runtime(base_url=f"http://127.0.0.1:{port}")
    for module in (topology, faults, incidents, harness, admin, live, show, tmf):
        app.include_router(module.router)

    @app.get("/api/health")
    def health():
        rt = app.state.runtime
        return {"ok": True, "topology_rev": rt.topology().rev if rt.topology() else None,
                "signals_at": rt.signals.at, "collector_error": rt.collector_error}

    if DIST.exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith(("api/", "tmf-api/", "ws/", "mcp")):
                return JSONResponse({"detail": "Not found"}, 404)
            target = DIST / path
            return FileResponse(target if path and target.is_file() else DIST / "index.html")

    app.add_middleware(NetworkScope, lan_subnet=CONFIG.lan_subnet)
    return app


def serve(host: str = "127.0.0.1", port: int = 8184):
    import uvicorn
    uvicorn.run(create_app(port=port), host=host, port=port, log_level="warning")
