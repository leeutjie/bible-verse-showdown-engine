from contextlib import asynccontextmanager
from html import escape
from pathlib import Path

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from httpx import Client
from redis import Redis
from sqlmodel import create_engine
from starlette.middleware.sessions import SessionMiddleware

from . import auth, games
from .config import Settings
from .engine import Corpus
from .security import limit_api

PACKAGE = Path(__file__).parent
FRONTEND = PACKAGE / "frontend"
MAX_BODY = 16_384


def oidc_client(settings: Settings):
    if not settings.oidc_issuer:
        return None
    return OAuth().register(
        name="sso",
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret.get_secret_value(),
        server_metadata_url=f"{settings.oidc_issuer.rstrip('/')}/.well-known/openid-configuration",
        client_kwargs={
            "scope": "openid profile",
            "code_challenge_method": "S256",
            "timeout": 5.0,
        },
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        corpus = Corpus(PACKAGE / "data" / "asv.txt")
        engine = create_engine(config.database_url.get_secret_value(), pool_pre_ping=True)
        redis = Redis.from_url(
            config.redis_url.get_secret_value(), socket_connect_timeout=1, socket_timeout=1
        )
        app.state.database, app.state.redis, app.state.corpus = engine, redis, corpus
        esv_http = Client(timeout=4, trust_env=False) if config.esv_api_key else None
        app.state.esv_http = esv_http
        try:
            yield
        finally:
            if esv_http is not None:
                esv_http.close()
            redis.close()
            engine.dispose()

    app = FastAPI(
        title="Verse Showdown", version="0.1.0", docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.state.settings = config
    app.state.oauth = oidc_client(config)
    app.add_middleware(
        SessionMiddleware,
        secret_key=config.session_secret.get_secret_value(),
        session_cookie="__Host-vs_oidc" if config.secure_cookies else "vs_oidc",
        max_age=600,
        https_only=config.secure_cookies,
        same_site="lax",
    )

    @app.middleware("http")
    async def browser_security(request: Request, call_next):
        response = None
        api_path = request.url.path.startswith("/api/")
        if api_path and request.method not in {"GET", "HEAD", "OPTIONS"}:
            length = request.headers.get("Content-Length", "")
            if request.headers.get("Origin") != config.origin:
                response = JSONResponse({"detail": "Invalid request origin."}, status_code=403)
            elif (
                request.headers.get("Transfer-Encoding")
                or not length.isascii()
                or not length.isdecimal()
            ):
                response = JSONResponse({"detail": "Content-Length is required."}, status_code=411)
            elif len(length) > 8 or int(length) > MAX_BODY:
                response = JSONResponse({"detail": "Request body is too large."}, status_code=413)
        if response is None:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if api_path:
            response.headers["Cache-Control"] = "no-store"
        if config.secure_cookies:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError):
        errors = [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.get("/healthz", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    api = APIRouter(prefix="/api", dependencies=[Depends(limit_api)])
    api.include_router(auth.router)
    api.include_router(games.router)
    app.include_router(api)
    app.mount("/assets", StaticFiles(directory=FRONTEND), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND / "index.html")

    @app.get("/esv-attribution", include_in_schema=False)
    def esv_attribution() -> HTMLResponse:
        if not config.esv_copyright_notice.strip():
            raise HTTPException(404, "ESV attribution is unavailable.")
        notice = "</p><p>".join(escape(line) for line in config.esv_copyright_notice.splitlines())
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>ESV copyright notice</title><link rel="stylesheet" href="/assets/style.css">'
            f"<main><h1>ESV copyright notice</h1><p>{notice}</p>"
            '<p><a href="https://www.esv.org/">ESV.org</a></p>'
            '<p><a href="/">Back to Verse Showdown</a></p></main></html>'
        )

    return app
