"""FastAPI application factory."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from tallied import __version__
from tallied.config import get_settings
from tallied.db import get_engine


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Tallied",
        version=__version__,
        description="Self-hosted personal finance. All money values are decimal strings.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    from tallied.api import (
        routes_auth,
        routes_imports,
        routes_insights,
        routes_ledger,
        routes_planning,
        routes_system,
    )

    for module in (
        routes_auth,
        routes_ledger,
        routes_planning,
        routes_insights,
        routes_imports,
        routes_system,
    ):
        app.include_router(module.router)

    @app.get("/api/health", tags=["system"])
    def health():
        with get_engine().connect() as conn:
            conn.execute(text("select 1"))
        return {"status": "ok", "version": __version__}

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    frontend = Path(settings.frontend_dir) if settings.frontend_dir else None
    if frontend and (frontend / "index.html").exists():
        if (frontend / "assets").exists():
            app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")
        index = frontend / "index.html"

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "not found"}, status_code=404)
            candidate = (frontend / path).resolve()
            if path and candidate.is_file() and frontend.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app
