"""FastAPI application factory."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from tallied import __version__
from tallied.config import get_settings
from tallied.db import get_engine

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSRF_HEADER = "x-tallied-client"
# Only our own scripts and connections. Inline styles stay allowed: React and the charts set
# style attributes. Images may be data:/blob: (QR codes, chart exports).
CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "worker-src 'self'",
        "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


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
        routes_documents,
        routes_duplicates,
        routes_export,
        routes_imports,
        routes_insights,
        routes_ledger,
        routes_openbanking,
        routes_planning,
        routes_system,
        routes_users,
    )

    for module in (
        routes_auth,
        routes_documents,
        routes_ledger,
        routes_duplicates,
        routes_planning,
        routes_insights,
        routes_imports,
        routes_openbanking,
        routes_export,
        routes_system,
        routes_users,
    ):
        app.include_router(module.router)

    @app.get("/api/health", tags=["system"])
    def health():
        with get_engine().connect() as conn:
            conn.execute(text("select 1"))
        return {"status": "ok", "version": __version__}

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        """Refuse writes that a browser sent on behalf of another site.

        Browsers attach the session cookie to requests that any page makes, including multipart
        form posts that need no CORS preflight. SameSite doesn't help: other services on the
        same host are the same site. So writes without an API token must carry our custom header
        (another origin can only send it after a CORS preflight, which this app never grants),
        and where the browser says where the request came from (Sec-Fetch-Site), it must be our
        own origin.
        """
        if request.method not in SAFE_METHODS and not request.headers.get(
            "authorization", ""
        ).lower().startswith("bearer "):
            site = request.headers.get("sec-fetch-site")
            if not request.headers.get(CSRF_HEADER) or site not in (None, "same-origin", "none"):
                return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if not request.url.path.startswith(("/api/docs", "/api/redoc")):  # Swagger UI: CDN
            response.headers.setdefault("Content-Security-Policy", CSP)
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
