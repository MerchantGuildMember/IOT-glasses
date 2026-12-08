"""Small security helpers used by the web app.

- SecurityHeadersMiddleware: tells the browser to be strict (no framing, no
  inline scripts, HTTPS only).
- LoginRateLimiter: slows down password guessing.
- CaptureRateLimiter: stops the photo upload from running up the LLM bill.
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

    def __init__(self, max_attempts: int, lockout_seconds: int, clock=time.monotonic, max_attempts_per_ip: int | None = None):
        self.max_attempts = max_attempts
        # Also cap one IP across ALL usernames, so trying a new username each
        # time does not get around the lockout. Default: 4x the per-user limit.
        self.max_attempts_per_ip = max_attempts_per_ip or max_attempts * 4
        self.lockout_seconds = lockout_seconds
        self.clock = clock
        self._failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._ip_failures: dict[str, deque[float]] = defaultdict(deque)

    def _trim(self, failures: deque[float]) -> deque[float]:
        window_start = self.clock() - self.lockout_seconds
        while failures and failures[0] < window_start:
            failures.popleft()
        return failures

    def _recent(self, key: tuple[str, str]) -> deque[float]:
        return self._trim(self._failures[key])

    def is_locked(self, ip: str, username: str) -> bool:
        return (
            len(self._recent((ip, username.lower()))) >= self.max_attempts
            or len(self._trim(self._ip_failures[ip])) >= self.max_attempts_per_ip
        )

    def record_failure(self, ip: str, username: str) -> None:
        now = self.clock()
        self._recent((ip, username.lower())).append(now)
        self._trim(self._ip_failures[ip]).append(now)

    def reset(self, ip: str, username: str) -> None:
        # A good login clears that username only; the IP's total stays, so one
        # known account cannot be used to reset the counter for guessing others.
        self._failures.pop((ip, username.lower()), None)


# ---------- Photo upload (LLM) rate limiting ----------


class CaptureRateLimiter:
    """Limit how often /api/capture may call the LLM, which costs money.

    Three simple rules, checked only AFTER the device token is accepted (so a
    stranger spamming the endpoint cannot block the real glasses):
    - at least `min_interval` seconds between photos (default 1 per second),
    - only one LLM call at a time,
    - at most `daily_limit` photos in any 24 hours, as a hard cap on spend.

    In memory, like the login limiter: fine for one server process.
    """

    DAY = 24 * 3600

    def __init__(self, min_interval: float, daily_limit: int, clock=time.monotonic):
        self.min_interval = min_interval
        self.daily_limit = daily_limit
        self.clock = clock
        self.busy = False
        self._accepted: deque[float] = deque()

    def try_start(self) -> str | None:
        """Claim a slot. Returns None if allowed, otherwise the reason it is not."""
        now = self.clock()
        while self._accepted and self._accepted[0] <= now - self.DAY:
            self._accepted.popleft()
        if self.busy:
            return "Still describing the previous photo"
        if self._accepted and now - self._accepted[-1] < self.min_interval:
            return "Too many photos, wait a moment"
        if len(self._accepted) >= self.daily_limit:
            return "Daily photo limit reached"
        self._accepted.append(now)
        self.busy = True
        return None

    def finish(self) -> None:
        self.busy = False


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
