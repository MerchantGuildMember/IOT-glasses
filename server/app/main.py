"""Smart Glasses web server.

- Dashboard (login required): shows the latest image, the LLM status and the description.
- /api/capture (device token required): the Pi uploads a photo here and gets the description back.

Run locally:  uvicorn app.main:app --host 0.0.0.0 --port 8000   (from the server/ folder)

The app is built by create_app(settings). Tests call create_app with their own
settings, so they never need a real .env file or real secrets.
"""

from __future__ import annotations

import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.middleware.sessions import SessionMiddleware

from .config import Settings, load_settings
from .crypto import Encryptor
from .db import Database
from .passwords import DUMMY_HASH, verify_password
from .pubsub import MqttBridge
from .security import CaptureRateLimiter, LoginRateLimiter, SecurityHeadersMiddleware, csrf_ok, get_csrf_token, sniff_image_type
from .storage import CaptureStore
from .llm import describe_image

BASE_DIR = Path(__file__).resolve().parent


class SayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=300)
ALLOWED_TYPES = {"image/jpeg", "image/png"}


def create_app(settings: Settings) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(settings.database_path)
    store = CaptureStore(db, Encryptor(settings.data_encryption_key), settings.data_dir)

    # Live status of the capture in progress (so the dashboard can show the LLM
    # typing), plus the latest pub-sub data. Finished captures are saved,
    # encrypted, in the database.
    latest = store.latest()
    state = {
        "status": latest.status if latest else "Waiting for a photo",
        "description": latest.description if latest else "",
        "image_version": latest.id if latest else 0,
        "updated_at": latest.created_at if latest else None,
        "device": "unknown",
        "readings": {},
        "alert": None,
    }
    bridge = MqttBridge(settings, db, state)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        bridge.start()
        yield
        bridge.stop()

    app = FastAPI(title="Smart Glasses", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.bridge = bridge
    app.state.settings = settings
    app.state.db = db
    app.state.store = store
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        same_site="strict",
        https_only=settings.https_only,
        max_age=8 * 3600,
    )
    app.add_middleware(SecurityHeadersMiddleware, https_only=settings.https_only)
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=BASE_DIR / "templates")
    limiter = LoginRateLimiter(settings.login_max_attempts, settings.login_lockout_seconds)
    app.state.limiter = limiter
    capture_limiter = CaptureRateLimiter(settings.capture_min_interval_seconds, settings.capture_daily_limit)
    app.state.capture_limiter = capture_limiter

    app.state.live = state

    def set_status(status: str) -> None:
        state["status"] = status
        state["updated_at"] = time.time()

    def current_user(request: Request) -> str | None:
        """The logged-in username, or None. A deleted user loses access at once."""
        username = request.session.get("user")
        if username and db.get_password_hash(username) is not None:
            return username
        return None

    def is_logged_in(request: Request) -> bool:
        return current_user(request) is not None

    # ---------- Login ----------

    def login_form(request: Request, error: str | None, status_code: int = 200):
        return templates.TemplateResponse(
            request, "login.html", {"error": error, "csrf_token": get_csrf_token(request)}, status_code=status_code
        )

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        return login_form(request, None)

    @app.post("/login")
    async def login(request: Request):
        form = await request.form()
        if not csrf_ok(request, form.get("csrf_token")):
            return login_form(request, "Your session expired, please try again", status_code=400)

        username = str(form.get("username", ""))[:64]
        password = str(form.get("password", ""))[:256]
        client_ip = request.client.host if request.client else "unknown"
        if limiter.is_locked(client_ip, username):
            return login_form(request, "Too many failed attempts. Wait a few minutes and try again.", 429)

        stored = db.get_password_hash(username)
        # Unknown user: still check against a dummy hash so the response takes the same time.
        password_ok = verify_password(password, stored or DUMMY_HASH)
        if stored is not None and password_ok:
            limiter.reset(client_ip, username)
            request.session.clear()  # fresh session on login (stops session fixation)
            request.session["user"] = username
            get_csrf_token(request)
            return RedirectResponse("/", status_code=303)

        limiter.record_failure(client_ip, username)
        # Same message for "no such user" and "wrong password", so usernames cannot be discovered.
        return login_form(request, "Wrong username or password", status_code=401)

    @app.post("/logout")
    async def logout(request: Request):
        form = await request.form()
        if not csrf_ok(request, form.get("csrf_token")):
            raise HTTPException(status_code=400, detail="Bad CSRF token")
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # ---------- Dashboard (login required) ----------

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request):
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        return templates.TemplateResponse(
            request, "index.html", {"user": user, "csrf_token": get_csrf_token(request)}
        )

    @app.get("/api/state")
    async def get_state(request: Request):
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        return JSONResponse(state)

    @app.get("/api/image")
    async def get_image(request: Request):
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        latest = store.latest()
        loaded = store.load_image(latest.id) if latest else None
        if loaded is None:
            raise HTTPException(status_code=404, detail="No image yet")
        image_bytes, media_type = loaded
        return Response(image_bytes, media_type=media_type, headers={"Cache-Control": "no-store"})

    @app.get("/api/captures")
    async def list_captures(request: Request):
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        return [
            {"id": c.id, "created_at": c.created_at, "status": c.status, "description": c.description}
            for c in store.recent(20)
        ]

    @app.get("/api/readings")
    async def get_readings(request: Request, kind: str = "distance_mm", limit: int = 60):
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        if kind not in {"distance_mm", "temperature_c", "humidity_pct"}:
            raise HTTPException(status_code=400, detail="Unknown reading kind")
        rows = db.recent_readings(kind, max(1, min(limit, 500)))
        return [{"value": r["value"], "ts": r["created_at"]} for r in rows]

    @app.get("/api/alerts")
    async def get_alerts(request: Request):
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        return [
            {"level": r["level"], "distance_mm": r["distance_mm"], "ttc_s": r["time_to_collision_s"], "ts": r["created_at"]}
            for r in db.recent_alerts(20)
        ]

    # ---------- Commands to the glasses over pub-sub (login + CSRF) ----------

    def require_carer_post(request: Request) -> None:
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        if not csrf_ok(request, request.headers.get("X-CSRF-Token")):
            raise HTTPException(status_code=403, detail="Bad CSRF token")

    @app.post("/api/commands/say")
    async def command_say(request: Request):
        require_carer_post(request)  # check login first, before even reading the body
        try:
            body = SayRequest.model_validate_json(await request.body())
        except ValidationError:
            raise HTTPException(status_code=422, detail="Send {\"text\": \"...\"} with 1-300 characters")
        if not bridge.send_say(body.text):
            raise HTTPException(status_code=503, detail="Pub-sub is not connected")
        return {"sent": True}

    @app.post("/api/commands/capture")
    async def command_capture(request: Request):
        require_carer_post(request)
        if not bridge.send_capture():
            raise HTTPException(status_code=503, detail="Pub-sub is not connected")
        return {"sent": True}

    # ---------- Device API (device token required) ----------

    @app.post("/api/capture")
    async def capture(image: UploadFile = File(...), x_device_token: str = Header(default="")):
        if not secrets.compare_digest(x_device_token, settings.device_token):
            raise HTTPException(status_code=401, detail="Bad device token")
        if image.content_type not in ALLOWED_TYPES:
            raise HTTPException(status_code=415, detail="Send a JPEG or PNG")
        # Read one byte past the limit: enough to know it is too big, without
        # loading a huge upload into memory.
        image_bytes = await image.read(settings.max_image_bytes + 1)
        if len(image_bytes) > settings.max_image_bytes:
            raise HTTPException(status_code=413, detail="Image too large")
        if sniff_image_type(image_bytes) != image.content_type:
            raise HTTPException(status_code=415, detail="File content is not the image type it claims to be")

        # Rate limit only after the token and the file are checked, so bad
        # requests from strangers never use up the real glasses' quota.
        refused = capture_limiter.try_start()
        if refused:
            raise HTTPException(status_code=429, detail=refused, headers={"Retry-After": "1"})
        try:
            return await process_capture(image_bytes, image.content_type)
        finally:
            capture_limiter.finish()

    async def process_capture(image_bytes: bytes, content_type: str) -> dict:
        capture_id = store.save(settings.device_id, image_bytes, content_type, "Received")
        state["image_version"] = capture_id
        state["description"] = ""

        if settings.llm_backend == "none":
            set_status("Image received (LLM not connected yet)")
            store.set_result(capture_id, state["status"])
            return {"description": ""}

        set_status("Sending to LLM...")

        def on_text(chunk: str) -> None:
            if state["status"] != "LLM responding...":
                set_status("LLM responding...")
            state["description"] += chunk

        try:
            description = await describe_image(settings.llm_backend, image_bytes, content_type, on_text)
        except Exception as exc:  # show the problem on the dashboard instead of crashing
            set_status("LLM error, see server log")
            store.set_result(capture_id, state["status"])
            raise HTTPException(status_code=502, detail="LLM request failed") from exc

        state["description"] = description
        set_status("Done")
        store.set_result(capture_id, "Done", description)
        return {"description": description}

    return app


def __getattr__(name: str):
    """`uvicorn app.main:app` asks for `app`; build it from the real settings only then.

    Importing this module in tests therefore never needs a .env file.
    """
    if name == "app":
        return create_app(load_settings())
    raise AttributeError(name)
