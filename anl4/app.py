"""The console process: one Runtime, the API, the live socket and the React app."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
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
    tmf.start_hub(app.state.runtime)
    for module in (topology, faults, incidents, harness, admin, live, show, tmf):
        app.include_router(module.router)

    # TMF630: errors under /tmf-api carry {code, reason, message, status}.
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException):
        if request.url.path.startswith("/tmf-api"):
            return JSONResponse(tmf.tmf_error(error.status_code, str(error.detail)), error.status_code, headers=error.headers)
        return await http_exception_handler(request, error)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError):
        if request.url.path.startswith("/tmf-api"):
            return JSONResponse(tmf.tmf_error(400, "Invalid request", str(error.errors()[:3])), 400)
        return await request_validation_exception_handler(request, error)

    @app.get("/api/health")
    def health():
        rt = app.state.runtime
        return {"ok": True, "topology_rev": rt.topology().rev if rt.topology() else None,
                "signals_at": rt.signals.at, "collector_error": rt.collector_error}

    if DIST.exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("tmf-api"):
                return JSONResponse(tmf.tmf_error(404, "Not found", f"No TMF API at /{path}"), 404)
            if path.startswith(("api/", "ws/", "mcp")):
                return JSONResponse({"detail": "Not found"}, 404)
            target = DIST / path
            return FileResponse(target if path and target.is_file() else DIST / "index.html")

    app.add_middleware(NetworkScope, lan_subnet=CONFIG.lan_subnet)
    return app


def serve(host: str = "127.0.0.1", port: int = 8184):
    import uvicorn
    uvicorn.run(create_app(port=port), host=host, port=port, log_level="warning")
