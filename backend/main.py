"""TrustGuard AI API: app setup, middleware and router wiring.

The endpoints live in routers/:
  accounts      registration, sign-in (/session/start), admin login
  monitoring    continuous verification (/session/features)
  verification  step-up re-authentication and the typing signature
  admin         trust-log history, force lock/unlock, CSV export, audit, retention
  dashboard     read-only proctor dashboard: overview, sessions, threats, audit, students
  health        /live, /ready, /health, /metrics
"""
import logging
import os
import sys
import uuid
from contextlib import asynccontextmanager

# The backend imports the shared `ml` package from the project root.
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from logging_config import setup_structured_logging

setup_structured_logging()

import redis
from config import settings, validate_production_config
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from metrics import MetricsMiddleware
from rate_limit import limiter
from routers import accounts, admin, dashboard, health, monitoring, verification
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

logger = logging.getLogger(__name__)

MAX_PAYLOAD_BYTES = 1024 * 1024  # 1 MB
FRONTEND_DIR = os.path.join(_ROOT, "frontend")
# Proctor console (React, web/): `npm run build` writes web/dist; the Docker image builds it.
CONSOLE_DIR = os.environ.get("TRUSTGUARD_CONSOLE_DIR", os.path.join(_ROOT, "web", "dist"))

# The API answers JSON only, so it gets the strictest policy. The dashboard pages
# need the Google Fonts stylesheet and inline style attributes.
API_CSP = "default-src 'self'; frame-ancestors 'none';"
UI_CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none';"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_production_config(settings)  # refuses to start production with unsafe settings
    if settings.ADMIN_PIN == "1234":
        logger.critical("[SECURITY WARNING] TRUSTGUARD_ADMIN_PIN is using default '1234'. Set this env var before production deployment.")
    if "change-in-production" in settings.JWT_SECRET_KEY:
        logger.critical("[SECURITY WARNING] TRUSTGUARD_JWT_SECRET is using default key. Set this env var before production deployment.")
    yield


app = FastAPI(title=settings.PROJECT_NAME, version=settings.VERSION, lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.exception_handler(redis.RedisError)
async def redis_exception_handler(request: Request, exc: redis.RedisError):
    """In production, fail closed if Redis (rate limits, sessions) is unavailable."""
    logger.error(f"[FAIL-CLOSED SECURITY] Redis backend error encountered: {exc}")
    if settings.ENV.lower() == "production":
        return JSONResponse(
            status_code=503,
            content={
                "error": "RateLimitingServiceUnavailable",
                "message": "Security policy enforces fail-closed behavior for rate-limited operations when Redis is unavailable.",
                "detail": "Service temporarily unavailable. Please retry shortly.",
            },
        )
    return JSONResponse(status_code=500, content={"error": "RedisError", "detail": str(exc)})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Never leak stack traces, paths or database errors to clients."""
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    logger.exception(f"[UNHANDLED EXCEPTION] Request ID: {request_id} Path: {request.url.path} Error: {exc}")
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "message": "An unexpected server error occurred.", "request_id": request_id},
    )


@app.middleware("http")
async def request_id_and_size_limit(request: Request, call_next):
    """Tag every request with an ID (for log correlation) and reject bodies over 1 MB."""
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = request_id

    content_length = request.headers.get("Content-Length")
    if content_length and int(content_length) > MAX_PAYLOAD_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "error": "PayloadTooLarge",
                "message": f"Request body size exceeds maximum limit of {MAX_PAYLOAD_BYTES} bytes.",
                "request_id": request_id,
            },
        )
    response: Response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


app.add_middleware(MetricsMiddleware)

if settings.ENABLE_HTTPS_REDIRECT:
    app.add_middleware(HTTPSRedirectMiddleware)

# Production never allows the 'null' origin (file://) or a wildcard.
_origins = settings.ALLOWED_ORIGINS
if settings.ENV.lower() == "production":
    _origins = [o for o in _origins if o not in ("null", "*")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    allow_headers=["Content-Type", "X-Admin-PIN", "Authorization"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response: Response = await call_next(request)
    is_ui = request.url.path == "/" or request.url.path.startswith(("/app", "/console"))
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = UI_CSP if is_ui else API_CSP
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    if settings.ENABLE_HTTPS_REDIRECT or request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


for _router in (health.router, accounts.router, monitoring.router, verification.router, admin.router,
                dashboard.router):
    app.include_router(_router)


# The dashboard is served by the API too (one service = one deployable live demo).
@app.get("/", include_in_schema=False)
def serve_root():
    if os.path.exists(os.path.join(FRONTEND_DIR, "index.html")):
        return RedirectResponse("/app/")
    return {"project": settings.PROJECT_NAME, "version": settings.VERSION, "status": "Running"}


if os.path.exists(FRONTEND_DIR):
    app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

if os.path.exists(os.path.join(CONSOLE_DIR, "index.html")):
    app.mount("/console/assets", StaticFiles(directory=os.path.join(CONSOLE_DIR, "assets")), name="console-assets")

    @app.get("/console", include_in_schema=False)
    @app.get("/console/{path:path}", include_in_schema=False)
    def serve_console(path: str = ""):
        """Single-page app: real files as-is, every other path gets index.html (client-side routes)."""
        candidate = os.path.realpath(os.path.join(CONSOLE_DIR, path))
        if path and candidate.startswith(os.path.realpath(CONSOLE_DIR) + os.sep) and os.path.isfile(candidate):
            return FileResponse(candidate)
        return FileResponse(os.path.join(CONSOLE_DIR, "index.html"), headers={"Cache-Control": "no-cache"})
