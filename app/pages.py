import json
import logging
import secrets
from datetime import datetime, timezone
from pathlib import Path

from cachetools import TTLCache
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from .config import Config, Monitor, Notification
from .status import get_status

logger = logging.getLogger("uvicorn.mesh")

router = APIRouter()
login_attempts = TTLCache(maxsize=1000, ttl=60)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["utc"] = lambda timestamp: datetime.fromtimestamp(
    timestamp, timezone.utc
).strftime("%Y-%m-%d %H:%M:%S UTC")


def context(request):
    state = request.app.state
    return {
        "status": get_status(
            state.database, state.settings.get("monitors"), state.cluster
        ),
        "dashboard_enabled": bool(Config.DASHBOARD_PASSWORD),
        "labels": {
            "up": "Operational",
            "partial": "Partial outage",
            "down": "Unreachable from measured locations",
            "unknown": "Unknown",
        },
    }


@router.get("/")
async def status_page(request: Request):
    return templates.TemplateResponse(request, "status.html", context(request))


def check_dashboard():
    if not Config.DASHBOARD_PASSWORD:
        raise HTTPException(404, "Dashboard is disabled")


def csrf(request):
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


async def read_form(request):
    form = dict(await request.form())
    token = str(form.pop("csrf", ""))
    if not secrets.compare_digest(token.encode(), csrf(request).encode()):
        raise HTTPException(403, "Invalid form token")
    return form


def redirect(path="/dashboard"):
    return RedirectResponse(path, status_code=303)


@router.get("/login")
async def login_page(request: Request):
    check_dashboard()
    if request.session.get("authenticated"):
        return redirect()
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "dashboard_enabled": True,
            "csrf": csrf(request),
            "error": None,
        },
    )


@router.post("/login")
async def login(request: Request):
    check_dashboard()
    form = await read_form(request)
    ip = request.client.host
    attempts = login_attempts.get(ip, 0)

    if attempts >= 5:
        error = "Too many attempts. Try again in a minute."
        status = 429
    elif not secrets.compare_digest(
        str(form.get("password", "")).encode(), Config.DASHBOARD_PASSWORD.encode()
    ):
        login_attempts[ip] = attempts + 1
        error = "Incorrect password."
        status = 401
    else:
        login_attempts.pop(ip, None)
        request.session.clear()
        request.session["authenticated"] = True
        return redirect()

    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "dashboard_enabled": True,
            "csrf": csrf(request),
            "error": error,
        },
        status_code=status,
    )


@router.post("/logout")
async def logout(request: Request):
    check_dashboard()
    await read_form(request)
    request.session.clear()
    return redirect("/")


def can_edit(state):
    return not Config.SYNC_CONFIG or state.cluster.is_leader


@router.get("/dashboard")
async def dashboard(request: Request, monitor: str = "", notification: str = ""):
    check_dashboard()
    if not request.session.get("authenticated"):
        return redirect("/login")
    state = request.app.state
    settings = state.settings
    monitors = settings.get("monitors")
    notifications = settings.get("notifications")
    selected_monitor = next((item for item in monitors if item["id"] == monitor), {})
    selected_notification = next(
        (item for item in notifications if item["id"] == notification), {}
    )
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            **context(request),
            "csrf": csrf(request),
            "editable": can_edit(state),
            "monitors": monitors,
            "notifications": notifications,
            "monitor": selected_monitor,
            "notification": selected_notification,
            "monitor_locked": settings.locked("monitors"),
            "notification_locked": settings.locked("notifications"),
            "monitor_version": json.dumps(settings.snapshot("monitors")["version"]),
            "notification_version": json.dumps(
                settings.snapshot("notifications")["version"]
            ),
            "sync_enabled": Config.SYNC_CONFIG,
        },
    )


@router.post("/dashboard/{section}")
async def edit_settings(section: str, request: Request):
    check_dashboard()
    if not request.session.get("authenticated"):
        raise HTTPException(401, "Login required")
    state = request.app.state
    settings = state.settings
    if section not in settings.sections:
        raise HTTPException(404, "Unknown setting")
    form = await read_form(request)
    if not can_edit(state) or settings.locked(section):
        raise HTTPException(409, "Settings are read-only on this node")
    if form.pop("version", "") != json.dumps(settings.snapshot(section)["version"]):
        raise HTTPException(409, "Settings changed. Reload and try again.")
    action = form.pop("action", "")
    original_id = form.pop("original_id", "")
    items = settings.get(section)
    if action == "delete":
        items = [item for item in items if item["id"] != original_id]
    elif action == "save":
        if section == "notifications":
            if form.get("type") != "telegram":
                form.pop("bot_token", None)
                form.pop("chat_id", None)
            elif original_id and not form.get("bot_token"):
                previous = next(
                    (item for item in items if item["id"] == original_id), {}
                )
                form["bot_token"] = previous.get("bot_token", "")
        if section == "notifications":
            if form.get("type") != "telegram":
                form.pop("bot_token", None)
                form.pop("chat_id", None)
            elif original_id and not form.get("bot_token"):
                previous = next(
                    (item for item in items if item["id"] == original_id), {}
                )
                form["bot_token"] = previous.get("bot_token", "")
        model = Monitor if section == "monitors" else Notification
        try:
            item = model.model_validate(form).model_dump()
        except ValidationError as exc:
            fields = ", ".join(
                str(error["loc"][0]) if error["loc"] else "configuration"
                for error in exc.errors()
            )
            raise HTTPException(400, "Invalid fields: " + fields) from exc
        if original_id and item["id"] != original_id:
            raise HTTPException(400, "Existing IDs cannot be changed")
        if not original_id and any(existing["id"] == item["id"] for existing in items):
            raise HTTPException(400, "ID already exists")
        items = [existing for existing in items if existing["id"] != original_id]
        items.append(item)
    else:
        raise HTTPException(400, "Unknown action")
    settings.update(section, items)
    logger.info(
        "Configuration changed: section=%s action=%s id=%s",
        section,
        action,
        original_id or form.get("id"),
    )
    return redirect()
