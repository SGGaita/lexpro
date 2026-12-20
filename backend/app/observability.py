"""Logging, request IDs and error tracking (issue #8).

* Every request gets an ID: the caller's ``X-Request-ID`` if it looks sane, else
  Vercel's ``x-vercel-id``, else a new UUID. It is returned in ``X-Request-ID`` and
  attached to every log line and Sentry event for that request.
* Logs are one JSON object per line (``LOG_FORMAT=json``, the default outside
  development) so Vercel/any log drain can filter by request_id, tenant_id, status...
* Sentry is enabled only when ``SENTRY_DSN`` is set. Personal data is scrubbed:
  no cookies, auth headers, request bodies or query strings leave the server; users
  are identified by id only.
"""
import json
import logging
import re
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.config import settings

request_id_var: ContextVar[str] = ContextVar("lexpro_request_id", default="-")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._:\-]{8,128}$")

log = logging.getLogger("lexpro.request")


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with the request context when there is one."""

    RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
            "env": settings.ENVIRONMENT,
        }
        for key, value in record.__dict__.items():
            if key not in self.RESERVED and not key.startswith("_"):
                out[key] = value
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = f"{record.levelname:<7} [{request_id_var.get()[:12]}] {record.name}: {record.getMessage()}"
        extra = {k: v for k, v in record.__dict__.items() if k in ("method", "path", "status", "duration_ms")}
        if extra:
            base += " " + " ".join(f"{k}={v}" for k, v in extra.items())
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    fmt = settings.LOG_FORMAT or ("text" if settings.is_development else "json")
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.LOG_LEVEL.upper())
    # Uvicorn's own access log would duplicate ours without the request context.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True


def _incoming_id(request: Request) -> str:
    for header in ("x-request-id", "x-vercel-id"):
        value = request.headers.get(header, "")
        if _SAFE_ID.match(value):
            return value
    return uuid.uuid4().hex


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Request ID in, request ID out, one access log line per request."""

    async def dispatch(self, request: Request, call_next):
        rid = _incoming_id(request)
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            auth = getattr(request.state, "auth", None) or {}
            level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 and status != 401 else logging.INFO
            log.log(level, "request", extra={
                "method": request.method,
                "path": request.url.path,          # no query string: it can carry search terms
                "status": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "tenant_id": auth.get("tid"),
                "user_id": auth.get("sub"),
            })
            request_id_var.reset(token)


# ─── Sentry ──────────────────────────────────────────────────────────────────

_SCRUB_HEADERS = {"cookie", "authorization", "x-lexpro-csrf", "set-cookie"}


def _before_send(event, hint):
    """Strip anything that could identify a client or carry a credential."""
    req = event.get("request") or {}
    req.pop("cookies", None)
    req.pop("data", None)
    req.pop("query_string", None)
    if isinstance(req.get("headers"), dict):
        req["headers"] = {k: v for k, v in req["headers"].items() if k.lower() not in _SCRUB_HEADERS}
    event["request"] = req
    user = event.get("user") or {}
    event["user"] = {"id": user.get("id")} if user.get("id") else {}
    event.setdefault("tags", {})["request_id"] = request_id_var.get()
    return event


def init_sentry() -> bool:
    if not settings.SENTRY_DSN:
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        release=settings.RELEASE or None,
        send_default_pii=False,
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        before_send=_before_send,
        max_request_body_size="never",
    )
    return True


def tag_user(user_id: str, tenant_id: str) -> None:
    """Called after authentication so errors show which firm/user (ids only)."""
    if not settings.SENTRY_DSN:
        return
    import sentry_sdk

    sentry_sdk.set_user({"id": user_id})
    sentry_sdk.set_tag("tenant_id", tenant_id)


# ─── Security headers ─────────────────────────────────────────────────────────

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Headers for API responses. Client data must never be cached by browsers or proxies."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        h.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith(("/api/docs", "/api/redoc")):
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if not settings.is_development:
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response
