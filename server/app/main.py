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
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .config import Settings, load_settings
from .db import Database
from .passwords import DUMMY_HASH, verify_password
from .llm import describe_image

BASE_DIR = Path(__file__).resolve().parent
ALLOWED_TYPES = {"image/jpeg", "image/png"}


def create_app(settings: Settings) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    latest_image = settings.data_dir / "latest.jpg"
    db = Database(settings.database_path)

    app = FastAPI(title="Smart Glasses", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.db = db
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        same_site="strict",
        https_only=settings.https_only,
        max_age=8 * 3600,
    )
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=BASE_DIR / "templates")

    # One device for now, so the live status lives in memory.
    state = {
        "status": "Waiting for a photo",
        "description": "",
        "image_version": 0,
        "updated_at": None,
    }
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

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        return templates.TemplateResponse(request, "login.html", {"error": None})

    @app.post("/login")
    async def login(request: Request):
        form = await request.form()
        username = str(form.get("username", ""))[:64]
        password = str(form.get("password", ""))[:256]
        stored = db.get_password_hash(username)
        # Unknown user: still check against a dummy hash so the response takes the same time.
        password_ok = verify_password(password, stored or DUMMY_HASH)
        if stored is not None and password_ok:
            request.session.clear()  # fresh session on login (stops session fixation)
            request.session["user"] = username
            return RedirectResponse("/", status_code=303)
        return templates.TemplateResponse(
            request, "login.html", {"error": "Wrong username or password"}, status_code=401
        )

    @app.get("/logout")
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # ---------- Dashboard (login required) ----------

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request):
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        return templates.TemplateResponse(request, "index.html", {"user": user})

    @app.get("/api/state")
    async def get_state(request: Request):
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        return JSONResponse(state)

    @app.get("/api/image")
    async def get_image(request: Request):
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="Login required")
        if not latest_image.exists():
            raise HTTPException(status_code=404, detail="No image yet")
        return FileResponse(latest_image, headers={"Cache-Control": "no-store"})

    # ---------- Device API (device token required) ----------

    @app.post("/api/capture")
    async def capture(image: UploadFile = File(...), x_device_token: str = Header(default="")):
        if not secrets.compare_digest(x_device_token, settings.device_token):
            raise HTTPException(status_code=401, detail="Bad device token")
        if image.content_type not in ALLOWED_TYPES:
            raise HTTPException(status_code=415, detail="Send a JPEG or PNG")
        image_bytes = await image.read()
        if len(image_bytes) > settings.max_image_bytes:
            raise HTTPException(status_code=413, detail="Image too large")

        latest_image.write_bytes(image_bytes)
        state["image_version"] += 1
        state["description"] = ""

        if settings.llm_backend == "none":
            set_status("Image received (LLM not connected yet)")
            return {"description": ""}

        set_status("Sending to LLM...")

        def on_text(chunk: str) -> None:
            if state["status"] != "LLM responding...":
                set_status("LLM responding...")
            state["description"] += chunk

        try:
            description = await describe_image(settings.llm_backend, image_bytes, image.content_type, on_text)
        except Exception as exc:  # show the problem on the dashboard instead of crashing
            set_status("LLM error, see server log")
            raise HTTPException(status_code=502, detail="LLM request failed") from exc

        state["description"] = description
        set_status("Done")
        return {"description": description}

    return app


def __getattr__(name: str):
    """`uvicorn app.main:app` asks for `app`; build it from the real settings only then.

    Importing this module in tests therefore never needs a .env file.
    """
    if name == "app":
        return create_app(load_settings())
    raise AttributeError(name)
