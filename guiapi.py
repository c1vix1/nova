"""Nova GUI backend API.

``guiapi.py`` contains no UI code.  It exposes a single live ``state`` object
plus plain functions for every piece of data a UI needs.  ``gui.py`` imports
this module and renders the NiceGUI front-end on top of it.

Live state
----------
``state`` is a :class:`NovaState` dataclass.  Read it directly, or call
``get_state()`` for a plain-dict snapshot.

    state.settings                 dict   persisted settings
    state.tasks                    list   all tasks (Task objects)
    state.task_summary             dict   total/pending/done/overdue/due_today
    state.due_today                list   pending tasks due today
    state.overdue                  list   pending tasks past their due date
    state.calendar_events          list   Google Calendar event dicts
    state.calendar_error           str    last calendar error (or None)
    state.ha_entities              dict   entity_id -> entity dict
    state.ha_connected             bool   Home Assistant reachable
    state.ha_error                 str    last HA error (or None)
    state.classroom_assignments    list   normalised classroom assignments
    state.classroom_last_updated   str    timestamp of the last scrape
    state.classroom_status         str    idle | running | done | error
    state.classroom_error          str    last scrape error (or None)
    state.serial_ports             list   available serial port names
    state.component_status         dict   result of components_status()
    state.device                   dict   BLE link status written by blelink.py
    state.device_revision          int    increments when device payloads change

Typical UI flow
---------------
    import guiapi as gui

    gui.init()                  # DB + local caches, no network
    gui.refresh_all()           # tasks + calendar + HA + classroom assignments

    gui.add_task("Essay", due_date="2026-12-05", due_time="11:59 PM")
    gui.complete_task(task_id)
    gui.run_classroom_scraper() # background thread
    gui.save_settings(accent="Green", gui_scale=1.25)

Every refresh function is safe to call repeatedly and never raises for
network failures; errors are stored in the matching ``*_error`` variable.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

BASE_DIR = PROJECT_DIR
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
CLASSES_FILE = os.path.join(BASE_DIR, "components", "classes.json")

CLASSROOM_SERVICE = "component.classroom"

DEFAULT_SETTINGS: dict[str, Any] = {
    "esp_port": "",
    "gui_scale": 1.0,
    "accent": "Blue",
    "theme": "dark",
    "classroom_email": "",
    "class_aliases": {},
    # ESP32 / BLE display link
    "device_name": "Nova",
    "device_ble_enabled": False,
    "device_refresh_seconds": 900,
    "device_chunk_bytes": 0,
    "device_token": "",
    "device_ha_entities": [],
}

ACCENT_COLORS: dict[str, str] = {
    "Blue": "#2563eb",
    "Green": "#16a34a",
    "Purple": "#7c3aed",
    "Orange": "#ea580c",
    "Red": "#dc2626",
}

SCALE_OPTIONS = (0.8, 1.0, 1.25, 1.5, 2.0)

# Descriptions of everything in ``state`` (handy for building a UI).
VARIABLES: dict[str, str] = {
    "settings": "Persisted settings (see SETTINGS_KEYS).",
    "tasks": "All tasks as Task objects, sorted by due date/time.",
    "task_summary": "Counts: total, pending, done, overdue, due_today.",
    "due_today": "Pending tasks whose due_date is today.",
    "overdue": "Pending tasks whose due_date is before today.",
    "calendar_events": "Upcoming Google Calendar events (list of dicts).",
    "calendar_error": "Last calendar error message, or None.",
    "ha_entities": "Home Assistant entities keyed by entity_id.",
    "ha_connected": "True when Home Assistant responded to a check.",
    "ha_error": "Last Home Assistant error message, or None.",
    "classroom_assignments": "Assignments read from the SQLite assignments table.",
    "classroom_last_updated": "Timestamp of the last Classroom scrape (SQLite meta).",
    "classroom_status": "idle | running | done | error.",
    "classroom_error": "Last classroom scraper error, or None.",
    "serial_ports": "Serial ports currently available.",
    "component_status": "Result of components.components_status().",
    "device": "BLE link status written by blelink.py (state, errors, counters).",
    "device_revision": "Increments whenever the device payload content changes.",
    "device_session": "Random id for this server run (revision resets with it).",
}

SETTINGS_KEYS: dict[str, str] = {
    "esp_port": "Selected ESP32 serial port (legacy USB transport).",
    "gui_scale": "UI scale factor (0.8 - 2.0).",
    "accent": "Accent colour name (key of ACCENT_COLORS).",
    "theme": "dark or light.",
    "classroom_email": "Google Classroom account email.",
    "class_aliases": "Short display names keyed by full Google Classroom course name.",
    "device_name": "BLE name the display advertises (default Nova).",
    "device_ble_enabled": "True to run the BLE central/push loop.",
    "device_refresh_seconds": "Seconds between full snapshot pushes (60-86400).",
    "device_chunk_bytes": "ATT write size override (0 = auto from MTU).",
    "device_token": "Bearer token for the HTTP device reference API.",
    "device_ha_entities": "Optional list of Home Assistant entity ids for the display.",
}

# ---------------------------------------------------------------------------
# Imports from the rest of Nova
# ---------------------------------------------------------------------------
import dbmgr  # noqa: E402
from taskmgr.manager import manager as _tasks  # noqa: E402
from taskmgr.task import Task  # noqa: E402

_state_lock = threading.RLock()
_device_link = None
_device_fingerprint = ""


# ---------------------------------------------------------------------------
# Live state
# ---------------------------------------------------------------------------
@dataclass
class NovaState:
    settings: dict = field(default_factory=dict)
    tasks: list = field(default_factory=list)
    task_summary: dict = field(default_factory=dict)
    due_today: list = field(default_factory=list)
    overdue: list = field(default_factory=list)
    calendar_events: list = field(default_factory=list)
    calendar_error: str | None = None
    ha_entities: dict = field(default_factory=dict)
    ha_connected: bool = False
    ha_error: str | None = None
    classroom_assignments: list = field(default_factory=list)
    classroom_last_updated: str | None = None
    classroom_status: str = "idle"
    classroom_error: str | None = None
    serial_ports: list = field(default_factory=list)
    component_status: dict = field(default_factory=dict)
    device: dict = field(default_factory=dict)
    device_revision: int = 0
    device_session: str = field(default_factory=lambda: secrets.token_hex(4))


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def load_settings() -> dict:
    """Read settings.json and merge it over DEFAULT_SETTINGS."""
    data: dict = {}
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except FileNotFoundError:
        pass
    except Exception as exc:  # malformed JSON, permissions, ...
        print(f"[Nova] Settings load error: {exc}")
    merged = dict(DEFAULT_SETTINGS)
    merged.update(data)
    return merged


state = NovaState(settings=load_settings())


def save_settings(settings: dict | None = None, **changes) -> dict:
    """Merge ``settings``/``changes`` into settings.json and return the result."""
    merged = load_settings()
    if settings:
        merged.update(settings)
    merged.update(changes)
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(merged, f, indent=2)
    except Exception as exc:
        print(f"[Nova] Settings save error: {exc}")
    with _state_lock:
        state.settings = merged
    return merged


def get_setting(key: str, default=None):
    """Return one setting from disk."""
    return load_settings().get(key, default)


def update_accent(colour: str) -> str:
    """Save an accent colour name and return its hex value."""
    if colour not in ACCENT_COLORS:
        raise ValueError(f"Unknown accent colour: {colour!r}")
    save_settings(accent=colour)
    return ACCENT_COLORS[colour]


def accent_color(colour: str | None = None) -> str:
    """Return the hex value for ``colour`` (or for the saved accent)."""
    name = colour or get_setting("accent", "Blue")
    return ACCENT_COLORS.get(name, ACCENT_COLORS["Blue"])


def update_scale(value) -> float:
    """Save a clamped UI scale factor."""
    factor = float(value)
    factor = max(0.5, min(3.0, factor))
    save_settings(gui_scale=factor)
    return factor


def update_esp_port(port: str) -> str:
    """Save the selected ESP32 serial port."""
    port = (port or "").strip()
    save_settings(esp_port=port)
    return port


def update_classroom_email(email: str) -> str:
    """Save the Classroom email (password stays in the OS keyring)."""
    email = (email or "").strip()
    save_settings(classroom_email=email)
    return email


def save_classroom_credentials(email: str, password: str | None = None) -> str:
    """Save the Classroom email and (optionally) store its password in keyring."""
    email = update_classroom_email(email)
    if password:
        try:
            import keyring

            keyring.set_password(CLASSROOM_SERVICE, email, password)
        except Exception as exc:
            raise RuntimeError(f"Could not store password in keyring: {exc}") from exc
    return email


def get_classroom_credentials() -> tuple[str | None, str | None]:
    """Return (email, password) using settings.json + the OS keyring."""
    email = get_setting("classroom_email") or os.getenv("CLASSROOM_EMAIL")
    password = None
    try:
        import keyring

        if email:
            password = keyring.get_password(CLASSROOM_SERVICE, email)
        if not password:
            # Legacy entry created by older versions.
            password = keyring.get_password(CLASSROOM_SERVICE, "email")
    except Exception:
        password = None
    return email, password


# ---------------------------------------------------------------------------
# Serial ports
# ---------------------------------------------------------------------------
def list_serial_ports() -> list[str]:
    """Return available serial port names (empty list if pyserial is absent)."""
    ports: list[str] = []
    try:
        import serial.tools.list_ports as list_ports

        ports = [p.device for p in list_ports.comports()]
    except Exception:
        ports = []
    with _state_lock:
        state.serial_ports = ports
    return ports


# ---------------------------------------------------------------------------
# ESP32 device link (Nova Device Protocol v1)
# ---------------------------------------------------------------------------
def device_source() -> dict:
    """Return a consistent, shallow copy of the data the device payload needs."""
    with _state_lock:
        return {
            "settings": dict(state.settings),
            "tasks": [
                task.to_dict() if hasattr(task, "to_dict") else dict(task)
                for task in state.tasks
            ],
            "task_summary": dict(state.task_summary),
            "calendar_events": [dict(event) for event in state.calendar_events],
            "calendar_error": state.calendar_error,
            "ha_entities": dict(state.ha_entities),
            "ha_connected": state.ha_connected,
            "ha_error": state.ha_error,
            "classroom_assignments": [
                dict(assignment) for assignment in state.classroom_assignments
            ],
            "classroom_last_updated": state.classroom_last_updated,
            "classroom_status": state.classroom_status,
            "classroom_error": state.classroom_error,
            "component_status": dict(state.component_status),
            "revision": state.device_revision,
            "session": state.device_session,
        }


def device_revision_for(fingerprint: str) -> int:
    """Bump and return the device revision when payload content changes."""
    global _device_fingerprint
    with _state_lock:
        if fingerprint and fingerprint != _device_fingerprint:
            _device_fingerprint = fingerprint
            state.device_revision += 1
        return state.device_revision


def update_device_status(**fields) -> dict:
    """Merge BLE link status into ``state.device`` (called by blelink.py)."""
    with _state_lock:
        merged = dict(state.device)
        merged.update(fields)
        merged["updated_at"] = datetime.now().isoformat(timespec="seconds")
        state.device = merged
        return dict(merged)


def device_status() -> dict:
    """Return the BLE link status enriched with settings and capabilities."""
    import importlib.util

    with _state_lock:
        status = dict(state.device)
        enabled = bool(state.settings.get("device_ble_enabled"))
        name = state.settings.get("device_name") or "Nova"
        refresh = state.settings.get("device_refresh_seconds") or 900
        revision = state.device_revision
        session = state.device_session

    try:
        refresh = int(refresh)
    except (TypeError, ValueError):
        refresh = 900

    status.setdefault("state", "starting" if enabled else "disabled")
    status["enabled"] = enabled
    status["device_name"] = name
    status["refresh_seconds"] = refresh
    status["revision"] = revision
    status["session"] = session
    status["protocol"] = 1
    try:
        status["bleak_installed"] = importlib.util.find_spec("bleak") is not None
    except Exception:
        status["bleak_installed"] = False
    try:
        import deviceapi

        status["http_base"] = deviceapi.local_base_url()
        status["service_uuid"] = deviceapi.SERVICE_UUID
    except Exception:
        status["http_base"] = ""
        status["service_uuid"] = ""
    return status


def device_token() -> str:
    """Return the HTTP device token, creating one on first use."""
    token = (get_setting("device_token") or "").strip()
    if not token:
        token = secrets.token_urlsafe(24)
        save_settings(device_token=token)
    return token


def device_http_base() -> str:
    """LAN URL of the HTTP reference API."""
    try:
        import deviceapi

        return deviceapi.local_base_url()
    except Exception:
        return "http://127.0.0.1:8080"


def device_snapshot() -> dict:
    """Build and return the full NDP/1 snapshot (sections + metadata)."""
    import deviceapi

    return deviceapi.build_snapshot()


def device_dispatch(request) -> dict:
    """Dispatch one display action (task complete/reopen, HA toggle, ...)."""
    import deviceapi

    return deviceapi.dispatch_action(request)


def update_device_settings(**changes) -> dict:
    """Validate and persist ESP32/BLE display settings."""
    allowed = {
        "device_name",
        "device_ble_enabled",
        "device_refresh_seconds",
        "device_chunk_bytes",
        "device_ha_entities",
    }
    clean: dict = {}
    for key, value in changes.items():
        if key not in allowed:
            continue
        if key == "device_name":
            clean[key] = (str(value).strip() or "Nova")[:24]
        elif key == "device_ble_enabled":
            clean[key] = bool(value)
        elif key == "device_refresh_seconds":
            clean[key] = max(60, min(86400, int(value)))
        elif key == "device_chunk_bytes":
            clean[key] = max(0, min(512, int(value)))
        elif key == "device_ha_entities":
            entries = value if isinstance(value, (list, tuple)) else []
            clean[key] = [str(item).strip() for item in entries if str(item).strip()][:24]

    settings = save_settings(**clean)

    if "device_ble_enabled" in clean:
        enabled = bool(clean["device_ble_enabled"])
        update_device_status(
            state="starting" if enabled else "disabled",
            connected=False,
            pushing=False,
            error=None,
        )
        if enabled:
            start_device_link()

    link = _device_link
    if link is not None and (
        "device_name" in clean or "device_ble_enabled" in clean
    ):
        link.request_reconnect()
    return settings


def start_device_link():
    """Start the BLE worker thread (idempotent)."""
    global _device_link
    if _device_link is None:
        import blelink

        _device_link = blelink.BleLink()
    if not _device_link.running:
        _device_link.start()
    return _device_link


def stop_device_link() -> None:
    """Stop the BLE worker thread."""
    global _device_link
    if _device_link is not None:
        _device_link.stop()
        _device_link = None


def device_link():
    """Return the live BleLink object, or None when it was never started."""
    return _device_link


def push_device_snapshot() -> bool:
    """Ask the BLE worker to push a fresh snapshot as soon as it can."""
    link = _device_link
    if link is None or not link.running:
        link = start_device_link()
    if link is None:
        return False
    return link.request_push()


def reconnect_device() -> bool:
    """Drop the current BLE session and let the worker retry."""
    link = _device_link
    if link is None or not link.running:
        link = start_device_link()
    if link is None:
        return False
    return link.request_reconnect()


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
def task_to_dict(task: Task | None) -> dict | None:
    """Convert a Task to a plain dict (None passes through)."""
    if task is None:
        return None
    return task.to_dict() if hasattr(task, "to_dict") else dict(task)


def format_task_due(task: Task) -> str:
    """Human-readable due text, e.g. '2026-12-05 11:59 PM'."""
    due_date = getattr(task, "due_date", "") or ""
    due_time = getattr(task, "due_time", "") or ""
    if due_date and due_time:
        return f"{due_date} {due_time}"
    return due_date or due_time or "No due date"


def task_status_icon(task: Task) -> str:
    """'✅' when done, '⏳' while pending."""
    return "✅" if getattr(task, "status", "") == "done" else "⏳"


def task_display(task: Task) -> dict:
    """Task dict with extra display fields (due, icon, is_done)."""
    data = task.to_dict()
    data["due"] = format_task_due(task)
    data["icon"] = task_status_icon(task)
    data["is_done"] = data.get("status") == "done"
    return data


def add_task(
    title: str,
    description: str = "",
    due_date: str = "",
    due_time: str = "",
    priority: int = 0,
) -> Task:
    """Create a task, refresh the cache, and return it."""
    title = (title or "").strip()
    if not title:
        raise ValueError("Task title is required")
    task = _tasks.add(
        title=title,
        description=description or "",
        due_date=due_date or "",
        due_time=due_time or "",
        priority=int(priority or 0),
    )
    refresh_tasks()
    return task


def list_tasks(status: str | None = None) -> list[Task]:
    """Return tasks from the task manager (optionally filtered by status)."""
    return _tasks.list(status=status)


def get_task(task_id: int) -> Task | None:
    """Return one task by id."""
    return _tasks.get(task_id)


def update_task(task_id: int, **fields) -> Task | None:
    """Update allowed task fields by id and return the updated task."""
    task = _tasks.get(task_id)
    if task is None:
        return None
    allowed = ("title", "description", "due_date", "due_time", "priority", "status")
    for key in allowed:
        if key in fields and fields[key] is not None:
            value = fields[key]
            setattr(task, key, int(value) if key == "priority" else value)
    _tasks.update(task)
    refresh_tasks()
    return task


def delete_task(task_id: int) -> bool:
    """Delete a task; True when a row was removed."""
    ok = _tasks.delete(task_id)
    refresh_tasks()
    return ok


def complete_task(task_id: int) -> bool:
    """Mark a task done."""
    ok = _tasks.complete(task_id)
    refresh_tasks()
    return ok


def reopen_task(task_id: int) -> bool:
    """Mark a task pending again."""
    ok = _tasks.reopen(task_id)
    refresh_tasks()
    return ok


def clear_completed_tasks() -> int:
    """Delete every completed task and return how many were removed."""
    count = _tasks.clear_completed()
    refresh_tasks()
    return count


def task_summary() -> dict:
    """Return {total, pending, done, overdue, due_today}."""
    return _tasks.summary()


def due_today() -> list[Task]:
    """Pending tasks due today."""
    return _tasks.due_today()


def overdue_tasks() -> list[Task]:
    """Pending tasks past their due date."""
    return _tasks.overdue()


def refresh_tasks() -> list[Task]:
    """Reload tasks and all task-derived state."""
    tasks = _tasks.list()
    summary = _tasks.summary()
    today = _tasks.due_today()
    late = _tasks.overdue()
    with _state_lock:
        state.tasks = tasks
        state.task_summary = summary
        state.due_today = today
        state.overdue = late
    return tasks


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------
def _calender_module():
    try:
        import components

        return components.calender
    except Exception:
        return None


def _parse_datetime(value) -> datetime | None:
    if not value:
        return None
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def event_display(event: dict) -> dict:
    """Return an event with a ready-to-render ``when`` string."""
    start_raw = event.get("start")
    end_raw = event.get("end")
    start = _parse_datetime(start_raw)
    all_day = bool(start_raw) and len(str(start_raw)) == 10

    if all_day and start:
        when = f"{start.strftime('%a %b %d')} (all day)"
    elif start:
        when = (
            f"{start.strftime('%a %b %d, ')}"
            f"{start.strftime('%I:%M %p').lstrip('0')}"
        )
    else:
        when = str(start_raw or "No date")

    return {
        "id": event.get("id"),
        "title": event.get("summary") or "(No title)",
        "when": when,
        "start": start_raw,
        "end": end_raw,
        "location": event.get("location") or "",
        "description": event.get("description") or "",
        "link": event.get("html_link"),
    }


def get_calendar_events(days: int = 7) -> list[dict]:
    """Fetch upcoming events (raises when Calendar is not configured)."""
    module = _calender_module()
    if module is None:
        raise RuntimeError("Calendar component unavailable")
    return module.upcoming_events(days=days)


def get_today_events() -> list[dict]:
    """Fetch today's events."""
    module = _calender_module()
    if module is None:
        raise RuntimeError("Calendar component unavailable")
    return module.today_events()


def refresh_calendar(days: int = 7) -> list[dict]:
    """Refresh state.calendar_events; errors go into state.calendar_error."""
    try:
        events = get_calendar_events(days=days)
    except Exception as exc:
        with _state_lock:
            state.calendar_events = []
            state.calendar_error = str(exc)
        return []
    with _state_lock:
        state.calendar_events = events
        state.calendar_error = None
    return events


# ---------------------------------------------------------------------------
# Home Assistant
# ---------------------------------------------------------------------------
def _ha_module():
    try:
        import components

        return components.ha
    except Exception:
        return None


def _json_safe(value):
    """Recursively convert values so they can be JSON/UI serialised."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _entity_to_dict(entity_id: str, entity) -> dict:
    """Normalise a homeassistant_api Entity (whose ``state`` is a State model)."""
    state_obj = getattr(entity, "state", None)
    if isinstance(state_obj, str):
        state_value = state_obj
        attributes = getattr(entity, "attributes", None) or {}
    else:
        state_value = getattr(state_obj, "state", None)
        if state_value is None and state_obj is not None:
            state_value = str(state_obj)
        attributes = getattr(state_obj, "attributes", None)
        if attributes is None:
            attributes = getattr(entity, "attributes", None) or {}
    if not isinstance(attributes, dict):
        try:
            attributes = dict(attributes)
        except Exception:
            attributes = {}
    return {
        "entity_id": getattr(entity, "entity_id", entity_id),
        "name": attributes.get("friendly_name") or entity_id,
        "state": state_value,
        "domain": entity_id.split(".", 1)[0],
        "attributes": _json_safe(attributes),
    }


def ha_status() -> dict:
    """Ping Home Assistant. Returns {ok, connected, error}."""
    module = _ha_module()
    if module is None:
        return {
            "ok": False,
            "connected": False,
            "error": "Home Assistant component unavailable",
        }
    try:
        with module.get_client() as client:
            running = bool(client.check_api_running())
        return {
            "ok": running,
            "connected": running,
            "error": None if running else "Home Assistant API is not running",
        }
    except Exception as exc:
        return {"ok": False, "connected": False, "error": str(exc)}


def get_ha_entities() -> dict:
    """Return {entity_id: {entity_id, name, state, domain, attributes}}."""
    module = _ha_module()
    if module is None:
        raise RuntimeError("Home Assistant component unavailable")
    groups = module.list_entities()
    entities: dict[str, dict] = {}
    for group in (groups or {}).values():
        for key, entity in (getattr(group, "entities", None) or {}).items():
            # Entity groups are keyed by slug, so prefer the real entity_id.
            entity_id = getattr(entity, "entity_id", None) or key
            entities[entity_id] = _entity_to_dict(entity_id, entity)
    return entities


def ha_services() -> dict[str, list[str]]:
    """Return ``{domain: [service, ...]}`` from Home Assistant."""
    module = _ha_module()
    if module is None:
        raise RuntimeError("Home Assistant component unavailable")
    return module.list_services()


def refresh_home_assistant() -> dict:
    """Refresh state.ha_entities / ha_connected; never raises for network errors."""
    status = ha_status()
    if not status["connected"]:
        with _state_lock:
            state.ha_connected = False
            state.ha_entities = {}
            state.ha_error = status.get("error")
        return {}
    try:
        entities = get_ha_entities()
    except Exception as exc:
        with _state_lock:
            state.ha_connected = False
            state.ha_entities = {}
            state.ha_error = str(exc)
        return {}
    with _state_lock:
        state.ha_connected = True
        state.ha_entities = entities
        state.ha_error = None
    return entities


def ha_toggle(entity_id: str) -> bool:
    """Toggle an entity, then refresh the cached entity list."""
    module = _ha_module()
    if module is None:
        raise RuntimeError("Home Assistant component unavailable")
    result = module.toggle(entity_id)
    refresh_home_assistant()
    return result


def ha_turn_on(entity_id: str) -> bool:
    """Turn an entity on, then refresh the cached entity list."""
    module = _ha_module()
    if module is None:
        raise RuntimeError("Home Assistant component unavailable")
    result = module.turn_on(entity_id)
    refresh_home_assistant()
    return result


def ha_turn_off(entity_id: str) -> bool:
    """Turn an entity off, then refresh the cached entity list."""
    module = _ha_module()
    if module is None:
        raise RuntimeError("Home Assistant component unavailable")
    result = module.turn_off(entity_id)
    refresh_home_assistant()
    return result


def ha_call_service(domain: str, service: str, entity_id: str | None = None, **data):
    """Call any Home Assistant service, then refresh the cached entities.

    ``data`` is passed straight through as service data, so callers can use
    attributes such as ``brightness_pct``, ``temperature`` or ``rgb_color``.
    """
    module = _ha_module()
    if module is None:
        raise RuntimeError("Home Assistant component unavailable")
    payload = dict(data or {})
    if entity_id:
        payload["entity_id"] = entity_id
    result = module.trigger(domain, service, data=payload)
    refresh_home_assistant()
    return result


# ---------------------------------------------------------------------------
# Google Classroom
# ---------------------------------------------------------------------------
def _classroom_module():
    try:
        import components

        return components.classroom
    except Exception:
        return None


def _to_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def get_class_aliases() -> dict[str, str]:
    """Return the saved ``{full class name: alias}`` mapping."""
    raw = load_settings().get("class_aliases") or {}
    if not isinstance(raw, dict):
        return {}
    aliases: dict[str, str] = {}
    for name, alias in raw.items():
        name = str(name or "").strip()
        alias = str(alias or "").strip()
        if name and alias:
            aliases[name] = alias
    return aliases


def update_class_aliases(aliases: dict | None) -> dict[str, str]:
    """Replace the alias mapping (entries without an alias are dropped)."""
    clean: dict[str, str] = {}
    for name, alias in (aliases or {}).items():
        name = str(name or "").strip()
        alias = str(alias or "").strip()
        if name and alias:
            clean[name] = alias
    save_settings(class_aliases=clean)
    return clean


def set_class_alias(class_name: str, alias: str | None) -> dict[str, str]:
    """Set (or clear, when ``alias`` is blank) one class alias."""
    class_name = (class_name or "").strip()
    if not class_name:
        raise ValueError("Class name is required")
    aliases = get_class_aliases()
    alias = (alias or "").strip()
    if alias:
        aliases[class_name] = alias
    else:
        aliases.pop(class_name, None)
    return update_class_aliases(aliases)


def class_display_name(class_name: str | None) -> str:
    """Return the alias for ``class_name`` when one is configured."""
    name = (class_name or "").strip()
    if not name:
        return ""
    return get_class_aliases().get(name, name)


def classroom_classes() -> list[str]:
    """Known course names: classes.json, configured aliases, and the feed."""
    names: list[str] = []

    def _add(value) -> None:
        value = str(value or "").strip()
        if value and value not in names:
            names.append(value)

    try:
        with open(CLASSES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
        entries = data.get("classes", []) if isinstance(data, dict) else data
        for entry in entries or []:
            _add(entry)
    except Exception:
        pass

    for name in get_class_aliases():
        _add(name)

    with _state_lock:
        assignments = list(state.classroom_assignments)
    for assignment in assignments:
        full = assignment.get("class_full")
        if full:
            _add(full)
        else:
            _add(assignment.get("class_name"))

    return names


def _normalise_assignment(raw: dict, aliases: dict | None = None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = (raw.get("name") or raw.get("title") or "Classroom assignment").strip()
    class_full = (raw.get("class_full") or raw.get("class") or "").strip()
    alias_map = aliases if aliases is not None else get_class_aliases()
    class_name = alias_map.get(class_full, class_full) if class_full else ""
    year = _to_int(raw.get("year"), 0)
    month = _to_int(raw.get("month"), 0)
    day = _to_int(raw.get("day"), 0)
    hour = _to_int(raw.get("hour"), 11)
    minute = _to_int(raw.get("minute"), 59)
    period = (raw.get("period") or "pm").upper()

    due_date = f"{year:04d}-{month:02d}-{day:02d}" if year and month and day else ""
    return {
        "title": name,
        "class_name": class_name,
        "class_full": class_full,
        "display_title": f"{name} ({class_name})" if class_name else name,
        "due_date": due_date,
        "due_time": f"{hour}:{minute:02d} {period}",
        "date_type": (raw.get("dateType") or "").lower(),
        "type": (raw.get("type") or "").lower(),
        "raw": raw,
    }


def _row_fallback_raw(row: dict) -> dict:
    """Rebuild a parsed-assignment dict when the stored ``raw`` JSON is unusable."""
    due_date = str(row.get("due_date") or "")
    year = month = day = 0
    parts = due_date.split("-")
    if len(parts) == 3:
        year, month, day = (_to_int(part) for part in parts)
    hour, minute, period = 11, 59, "PM"
    pieces = str(row.get("due_time") or "").strip().split()
    if len(pieces) == 2 and ":" in pieces[0]:
        hour, minute = (_to_int(part) for part in pieces[0].split(":", 1))
        period = pieces[1].upper()
    class_name = (row.get("class_name") or "").strip()
    return {
        "name": row.get("title") or "Classroom assignment",
        "class": class_name,
        "class_full": class_name,
        "type": row.get("type") or "",
        "dateType": "",
        "year": year,
        "month": month,
        "day": day,
        "hour": hour,
        "minute": minute,
        "period": period,
    }


def load_classroom_feed() -> dict:
    """Read classroom assignments from SQLite and normalise them."""
    try:
        import dbmgr

        rows = dbmgr.get_assignments()
        last_updated = dbmgr.get_meta("classroom_last_updated")
    except Exception as exc:
        return {"last_updated": None, "assignments": [], "error": str(exc)}

    aliases = get_class_aliases()
    assignments = []
    for row in rows:
        raw = None
        try:
            raw = json.loads(row.get("raw") or "")
        except Exception:
            raw = None
        if not isinstance(raw, dict):
            raw = _row_fallback_raw(row)
        item = _normalise_assignment(raw, aliases)
        if item is not None:
            assignments.append(item)
    return {
        "last_updated": last_updated,
        "assignments": assignments,
    }


def refresh_classroom_feed() -> list[dict]:
    """Reload classroom assignments from SQLite into state."""
    feed = load_classroom_feed()
    with _state_lock:
        state.classroom_assignments = feed["assignments"]
        state.classroom_last_updated = feed["last_updated"]
        if feed.get("error"):
            state.classroom_error = feed["error"]
    return feed["assignments"]


def classroom_is_running() -> bool:
    """True while a scraper thread is active."""
    return state.classroom_status == "running"


def run_classroom_scraper(wait: bool = False) -> str:
    """Run the Classroom scraper.

    By default it runs in a background thread and returns "running" immediately.
    Pass ``wait=True`` to block and return the final status.
    """
    module = _classroom_module()
    if module is None:
        with _state_lock:
            state.classroom_status = "error"
            state.classroom_error = "Classroom component unavailable"
        return "error"
    if classroom_is_running():
        return "running"

    def _job():
        with _state_lock:
            state.classroom_status = "running"
            state.classroom_error = None
        try:
            result = module.scrape_classroom()
            refresh_classroom_feed()
            if result is None:
                raise RuntimeError(
                    "Classroom scraper failed; check the server log for details"
                )
            with _state_lock:
                state.classroom_status = "done"
                state.classroom_error = None
        except Exception as exc:
            with _state_lock:
                state.classroom_status = "error"
                state.classroom_error = str(exc)

    if wait:
        _job()
        return state.classroom_status

    threading.Thread(target=_job, daemon=True, name="nova-classroom").start()
    return "running"


# ---------------------------------------------------------------------------
# Component status + aggregate refreshes
# ---------------------------------------------------------------------------
def refresh_components() -> dict:
    """Check every component and store the result in state.component_status."""
    try:
        import components

        status = components.components_status()
    except Exception as exc:
        status = {"error": str(exc)}
    with _state_lock:
        state.component_status = status
    return status


def refresh_all(days: int = 7) -> dict:
    """Refresh tasks, calendar, Home Assistant, classroom assignments and components."""
    refresh_tasks()
    list_serial_ports()
    refresh_classroom_feed()
    refresh_calendar(days=days)
    refresh_home_assistant()
    refresh_components()
    return get_state()


def refresh_local() -> dict:
    """Refresh only disk/local data (no network calls)."""
    with _state_lock:
        state.settings = load_settings()
    refresh_tasks()
    list_serial_ports()
    refresh_classroom_feed()
    return get_state()


def get_state() -> dict:
    """Plain-dict snapshot of everything (safe to hand to a UI/JSON)."""
    with _state_lock:
        return asdict(state)


def get_dashboard() -> dict:
    """Convenience bundle for a dashboard page."""
    with _state_lock:
        return {
            "summary": dict(state.task_summary),
            "due_today": [task_display(t) for t in state.due_today],
            "overdue": [task_display(t) for t in state.overdue],
            "calendar_events": [event_display(e) for e in state.calendar_events[:5]],
            "calendar_error": state.calendar_error,
            "ha_connected": state.ha_connected,
            "ha_error": state.ha_error,
            "classroom_assignments": list(state.classroom_assignments[:5]),
            "classroom_last_updated": state.classroom_last_updated,
            "classroom_status": state.classroom_status,
        }


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
def init(refresh_network: bool = False) -> dict:
    """Initialise the database and local caches.

    Pass ``refresh_network=True`` to also fetch Calendar and Home Assistant.
    """
    dbmgr.createTables()
    with _state_lock:
        state.settings = load_settings()
    if not (get_setting("device_token") or "").strip():
        save_settings(device_token=secrets.token_urlsafe(24))
    refresh_tasks()
    list_serial_ports()
    refresh_classroom_feed()
    if refresh_network:
        refresh_calendar()
        refresh_home_assistant()
        refresh_components()
    return get_state()


def nicegui_main():
    """Start the NiceGUI UI defined in ``gui.py``."""
    import gui
    return gui.main()


__all__ = [
    "ACCENT_COLORS",
    "BASE_DIR",
    "DEFAULT_SETTINGS",
    "FEED_FILE",
    "SCALE_OPTIONS",
    "SETTINGS_FILE",
    "SETTINGS_KEYS",
    "VARIABLES",
    "NovaState",
    "state",
    "accent_color",
    "add_task",
    "classroom_is_running",
    "device_dispatch",
    "device_http_base",
    "device_link",
    "device_snapshot",
    "device_source",
    "device_status",
    "device_token",
    "push_device_snapshot",
    "reconnect_device",
    "start_device_link",
    "stop_device_link",
    "update_device_settings",
    "clear_completed_tasks",
    "class_display_name",
    "classroom_classes",
    "complete_task",
    "delete_task",
    "due_today",
    "event_display",
    "format_task_due",
    "get_calendar_events",
    "get_class_aliases",
    "get_classroom_credentials",
    "get_dashboard",
    "get_ha_entities",
    "get_setting",
    "get_state",
    "get_task",
    "get_today_events",
    "ha_call_service",
    "ha_services",
    "ha_status",
    "ha_toggle",
    "ha_turn_off",
    "ha_turn_on",
    "init",
    "list_serial_ports",
    "list_tasks",
    "load_classroom_feed",
    "load_settings",
    "nicegui_main",
    "overdue_tasks",
    "refresh_all",
    "refresh_calendar",
    "refresh_classroom_feed",
    "refresh_components",
    "refresh_home_assistant",
    "refresh_local",
    "refresh_tasks",
    "reopen_task",
    "run_classroom_scraper",
    "save_classroom_credentials",
    "save_settings",
    "set_class_alias",
    "task_display",
    "task_status_icon",
    "task_summary",
    "task_to_dict",
    "update_accent",
    "update_class_aliases",
    "update_classroom_email",
    "update_esp_port",
    "update_scale",
    "update_task",
]


if __name__ == "__main__":
    import pprint

    pprint.pprint(init())
