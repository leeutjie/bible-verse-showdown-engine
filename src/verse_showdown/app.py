from base64 import b64encode
from contextlib import asynccontextmanager
from hashlib import sha256
from html import escape
from pathlib import Path

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from httpx import Client
from pydantic import BaseModel
from redis import Redis
from sqlmodel import create_engine
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from . import accounts, auth, games, quotes
from .config import Settings
from .engine import Corpus
from .security import limit_api

PACKAGE = Path(__file__).parent
FRONTEND = PACKAGE / "frontend"
PACKAGED_WEB = PACKAGE / "web"
LOCAL_WEB = PACKAGE.parents[1] / "frontend" / "dist"
API_VERSION = "v1"
API_PREFIX = f"/api/{API_VERSION}"
MAX_BODY = 16_384
BROWSER_CSP = (
    "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
    "form-action 'self'"
)
SWAGGER_ASSETS = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0"
SWAGGER_JS = f"{SWAGGER_ASSETS}/swagger-ui-bundle.js"
SWAGGER_CSS = f"{SWAGGER_ASSETS}/swagger-ui.css"
REDOC_JS = "https://cdn.jsdelivr.net/npm/redoc@2.5.2/bundles/redoc.standalone.js"


class ApiMetadata(BaseModel):
    api_version: str
    esv_attribution_available: bool


def oidc_client(settings: Settings):
    """Create the OpenID Connect client when an issuer is configured.

    Args:
        settings: Provider issuer and application credentials.

    Returns:
        The registered OIDC client, or None when single sign-on is disabled.
    """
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
    """Build the Bible Verse Showdown API and serve its browser frontend.

    Args:
        settings: Explicit application settings. When omitted, read the environment.

    Returns:
        The configured FastAPI application.
    """
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Open shared services at startup and release them at shutdown.

        Args:
            app: Application that owns the corpus, database, Redis, and optional ESV client.

        Yields:
            Control to FastAPI after assigning the services to application state.
        """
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
        title="Bible Verse Showdown",
        version=API_VERSION,
        description=(
            "Authenticated requests use an application session cookie. "
            "API writes require an Origin header matching the configured public origin."
        ),
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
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
        """Validate API writes and add browser security headers.

        Args:
            request: Incoming request, including its origin and body length headers.
            call_next: Callable that dispatches an accepted request.

        Returns:
            The downstream response or a rejection with the same security headers.
        """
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
        response.headers.setdefault("Content-Security-Policy", BROWSER_CSP)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if api_path:
            response.headers["Cache-Control"] = "no-store"
        if config.secure_cookies:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=config.allowed_hosts, www_redirect=False
    )
    if config.trusted_proxy_ip is not None:
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=[str(config.trusted_proxy_ip)])

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError):
        """Report invalid input without echoing submitted values.

        Args:
            _request: Request associated with the validation failure.
            error: Field validation errors reported by FastAPI.

        Returns:
            A 422 response containing field locations, messages, and error types.
        """
        errors = [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.get("/healthz", include_in_schema=False)
    def health() -> dict[str, str]:
        """Report that the application is running.

        Returns:
            A liveness status. This endpoint does not probe the database or Redis.
        """
        return {"status": "ok"}

    @app.get("/docs", include_in_schema=False, response_class=HTMLResponse)
    def swagger_ui(request: Request) -> HTMLResponse:
        """Serve the interactive Swagger UI with its page-specific browser policy.

        Args:
            request: Incoming request, including the application's mount prefix.

        Returns:
            The Swagger UI page with access to the local OpenAPI schema.
        """
        root_path = request.scope.get("root_path", "").rstrip("/")
        response = get_swagger_ui_html(
            openapi_url=f"{root_path}{app.openapi_url}",
            title=f"{app.title} - Swagger UI",
            swagger_js_url=SWAGGER_JS,
            swagger_css_url=SWAGGER_CSS,
            swagger_favicon_url="data:,",
            swagger_ui_parameters={"validatorUrl": None},
        )
        # FastAPI includes an inline initializer. Allow exactly the script it generated.
        initializer = response.body.split(b"<script>", 1)[1].split(b"</script>", 1)[0]
        script_hash = b64encode(sha256(initializer).digest()).decode("ascii")
        response.headers["Content-Security-Policy"] = (
            f"{BROWSER_CSP}; script-src {SWAGGER_JS} 'sha256-{script_hash}'; "
            f"style-src 'self' {SWAGGER_CSS}; img-src 'self' data:"
        )
        return response

    @app.get("/redoc", include_in_schema=False, response_class=HTMLResponse)
    def redoc(request: Request) -> HTMLResponse:
        """Serve the ReDoc API reference with its page-specific browser policy.

        Args:
            request: Incoming request, including the application's mount prefix.

        Returns:
            The ReDoc page with access to the local OpenAPI schema.
        """
        root_path = request.scope.get("root_path", "").rstrip("/")
        response = get_redoc_html(
            openapi_url=f"{root_path}{app.openapi_url}",
            title=f"{app.title} - ReDoc",
            redoc_js_url=REDOC_JS,
            redoc_favicon_url="data:,",
            with_google_fonts=False,
        )
        response.headers["Content-Security-Policy"] = (
            f"{BROWSER_CSP}; script-src {REDOC_JS}; style-src 'self' 'unsafe-inline'; "
            "worker-src blob:; img-src 'self' data: https://cdn.redoc.ly/redoc/logo-mini.svg"
        )
        return response

    api = APIRouter(dependencies=[Depends(limit_api)])
    api.include_router(auth.router)
    api.include_router(accounts.router)
    api.include_router(games.router)
    api.include_router(quotes.router)
    app.include_router(api, prefix=API_PREFIX)
    app.include_router(api, prefix="/api", include_in_schema=False)

    @app.get(f"{API_PREFIX}/meta", tags=["metadata"], dependencies=[Depends(limit_api)])
    def api_metadata() -> ApiMetadata:
        """Report the current API version and available site copyright information."""
        return ApiMetadata(
            api_version=API_VERSION,
            esv_attribution_available=bool(config.esv_copyright_notice.strip()),
        )

    web = next(
        (
            directory
            for directory in (PACKAGED_WEB, LOCAL_WEB)
            if (directory / "index.html").is_file() and (directory / "assets").is_dir()
        ),
        None,
    )
    app.mount("/assets", StaticFiles(directory=web / "assets" if web else FRONTEND), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        """Serve the built frontend or the unbundled solo playtest.

        Returns:
            The application's HTML entry page.
        """
        return FileResponse((web or FRONTEND) / "index.html", headers={"Cache-Control": "no-cache"})

    if web is not None:
        for path in (
            "/solo",
            "/solo/{game_id}",
            "/rooms",
            "/rooms/{code}",
            "/profile",
            "/admin",
            "/about",
            "/how-to-play",
        ):
            app.add_api_route(path, index, methods=["GET"], include_in_schema=False)

    @app.get("/esv-attribution.css", include_in_schema=False)
    def attribution_styles():
        """Serve the standalone attribution page's stylesheet."""
        return FileResponse(FRONTEND / "style.css", media_type="text/css")

    @app.get("/esv-attribution", include_in_schema=False)
    def esv_attribution() -> HTMLResponse:
        """Show the configured ESV copyright notice.

        Returns:
            An HTML page with the escaped notice and a link to ESV.org.

        Raises:
            HTTPException: If no notice is configured.
        """
        if not config.esv_copyright_notice.strip():
            raise HTTPException(404, "ESV attribution is unavailable.")
        notice = "</p><p>".join(escape(line) for line in config.esv_copyright_notice.splitlines())
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>ESV copyright notice</title><link rel="stylesheet" href="/esv-attribution.css">'
            f"<main><h1>ESV copyright notice</h1><p>{notice}</p>"
            '<p><a href="https://www.esv.org/">ESV.org</a></p>'
            '<p><a href="/">Back to Bible Verse Showdown</a></p></main></html>'
        )

    return app
