from __future__ import annotations

import hmac
import secrets

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

CSRF_COOKIE = "catalogdesk_csrf"


def validate_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") not in request.app.state.settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


def require_csrf(request: Request) -> str:
    validate_origin(request)
    header = request.headers.get("x-csrf-token", "")
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not header or not cookie or not hmac.compare_digest(header, cookie):
        raise HTTPException(status_code=403, detail="CSRF validation failed")
    return header


def set_csrf_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=86400,
        path="/",
        secure=request.url.scheme == "https",
        httponly=False,
        samesite="strict",
    )


class LocalRequestSecurityMiddleware(BaseHTTPMiddleware):
    """Keep local APIs loopback-only and protect browser mutations against CSRF."""

    def __init__(self, app, *, api_prefix: str = "/api"):
        super().__init__(app)
        self.api_prefix = api_prefix.rstrip("/")
        self.csrf_path = f"{self.api_prefix}/security/csrf"
        self.health_path = f"{self.api_prefix}/health"

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path == self.api_prefix or path.startswith(self.api_prefix + "/"):
            host = (request.url.hostname or "").casefold()
            if host not in {"127.0.0.1", "localhost", "::1", "testserver"}:
                return JSONResponse(status_code=400, content={"detail": "Invalid host"})
            try:
                validate_origin(request)
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                try:
                    require_csrf(request)
                except HTTPException as exc:
                    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cache-Control", "no-store")
        if request.url.path in {"/docs", "/redoc"}:
            csp = "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        else:
            csp = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        response.headers.setdefault("Content-Security-Policy", csp)
        if request.url.scheme == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)
