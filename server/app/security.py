"""Small security helpers used by the web app.

- SecurityHeadersMiddleware: tells the browser to be strict (no framing, no
  inline scripts, HTTPS only).
- LoginRateLimiter: slows down password guessing.
- CSRF tokens: stop another website from submitting our forms.
- sniff_image_type: checks the real file type from its first bytes.
"""

from __future__ import annotations

import hmac
import secrets
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

# ---------- HTTP security headers ----------

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "script-src 'self'; "  # no inline <script>, so injected HTML cannot run JavaScript
    "style-src 'self'; "
    "frame-ancestors 'none'; "  # nobody can put our page in an <iframe> (clickjacking)
    "form-action 'self'; "
    "base-uri 'none'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, https_only: bool = False):
        super().__init__(app)
        self.https_only = https_only

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if self.https_only:
            # Browser remembers for a year: only ever use HTTPS for this site.
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


# ---------- Login rate limiting ----------


class LoginRateLimiter:
    """Lock out a (client IP, username) pair after too many failed logins.

    Kept in memory, which is fine for one server process. The clock is passed
    in so tests can move time forward without sleeping.
    """

    def __init__(self, max_attempts: int, lockout_seconds: int, clock=time.monotonic):
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self.clock = clock
        self._failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def _recent(self, key: tuple[str, str]) -> deque[float]:
        window_start = self.clock() - self.lockout_seconds
        failures = self._failures[key]
        while failures and failures[0] < window_start:
            failures.popleft()
        return failures

    def is_locked(self, ip: str, username: str) -> bool:
        return len(self._recent((ip, username.lower()))) >= self.max_attempts

    def record_failure(self, ip: str, username: str) -> None:
        self._recent((ip, username.lower())).append(self.clock())

    def reset(self, ip: str, username: str) -> None:
        self._failures.pop((ip, username.lower()), None)


# ---------- CSRF ----------

CSRF_SESSION_KEY = "csrf_token"


def get_csrf_token(request: Request) -> str:
    """One random token per session, put in a hidden field of every form."""
    token = request.session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        request.session[CSRF_SESSION_KEY] = token
    return token


def csrf_ok(request: Request, submitted: str | None) -> bool:
    expected = request.session.get(CSRF_SESSION_KEY)
    return bool(expected and submitted) and hmac.compare_digest(str(submitted), expected)


# ---------- Uploaded file type ----------


def sniff_image_type(data: bytes) -> str | None:
    """Return the real image type from the file's "magic bytes", or None.

    The Content-Type header is chosen by the sender, so it can lie. The first
    bytes of a JPEG or PNG are fixed, so we check those instead.
    """
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None
