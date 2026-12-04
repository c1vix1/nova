"""Nova GUI backend API.

``gui.py`` no longer contains any UI code.  It exposes a single live ``state``
object plus plain functions for every piece of data a UI needs.  Build your
NiceGUI (or Qt, or web) front-end on top of this module.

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
    state.classroom_last_updated   str    timestamp from the feed file
    state.classroom_status         str    idle | running | done | error
    state.classroom_error          str    last scrape error (or None)
    state.serial_ports             list   available serial port names
    state.component_status         dict   result of components_status()

Typical UI flow
---------------
    import gui

    gui.init()                  # DB + local caches, no network
    gui.refresh_all()           # tasks + calendar + HA + classroom feed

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
FEED_FILE = os.path.join(BASE_DIR, "task_manager_feed.json")

CLASSROOM_SERVICE = "component.classroom"

DEFAULT_SETTINGS: dict[str, Any] = {
    "esp_port": "",
    "gui_scale": 1.0,
    "accent": "Blue",
    "theme": "dark",
    "classroom_email": "",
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
    "classroom_assignments": "Assignments from task_manager_feed.json.",
    "classroom_last_updated": "Timestamp from the classroom feed.",
    "classroom_status": "idle | running | done | error.",
    "classroom_error": "Last classroom scraper error, or None.",
    "serial_ports": "Serial ports currently available.",
    "component_status": "Result of components.components_status().",
}

SETTINGS_KEYS: dict[str, str] = {
    "esp_port": "Selected ESP32 serial port (e.g. COM3).",
    "gui_scale": "UI scale factor (0.8 - 2.0).",
    "accent": "Accent colour name (key of ACCENT_COLORS).",
    "theme": "dark or light.",
    "classroom_email": "Google Classroom account email.",
}

# ---------------------------------------------------------------------------
# Imports from the rest of Nova
# ---------------------------------------------------------------------------
import dbmgr  # noqa: E402
from taskmgr.manager import manager as _tasks  # noqa: E402
from taskmgr.task import Task  # noqa: E402

_state_lock = threading.RLock()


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
    attributes = getattr(entity, "attributes", None) or {}
    return {
        "entity_id": getattr(entity, "entity_id", entity_id),
        "name": attributes.get("friendly_name") or entity_id,
        "state": getattr(entity, "state", None),
        "domain": entity_id.split(".", 1)[0],
        "attributes": _json_safe(dict(attributes)),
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
        for entity_id, entity in (getattr(group, "entities", None) or {}).items():
            entities[entity_id] = _entity_to_dict(entity_id, entity)
    return entities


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
    """Call any Home Assistant service, then refresh the cached entities."""
    module = _ha_module()
    if module is None:
        raise RuntimeError("Home Assistant component unavailable")
    result = module.trigger(domain, service, entity_id=entity_id, data=data or None)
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


def _normalise_assignment(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = (raw.get("name") or raw.get("title") or "Classroom assignment").strip()
    class_name = raw.get("class", "") or ""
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
        "display_title": f"{name} ({class_name})" if class_name else name,
        "due_date": due_date,
        "due_time": f"{hour}:{minute:02d} {period}",
        "date_type": (raw.get("dateType") or "").lower(),
        "type": (raw.get("type") or "").lower(),
        "raw": raw,
    }


def load_classroom_feed() -> dict:
    """Read task_manager_feed.json and normalise it."""
    try:
        with open(FEED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except FileNotFoundError:
        return {"last_updated": None, "assignments": []}
    except Exception as exc:
        return {"last_updated": None, "assignments": [], "error": str(exc)}

    assignments = [
        item
        for item in (_normalise_assignment(a) for a in data.get("assignments", []))
        if item is not None
    ]
    return {
        "last_updated": data.get("last_updated"),
        "assignments": assignments,
    }


def refresh_classroom_feed() -> list[dict]:
    """Reload the classroom feed into state."""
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
            module.scrape_classroom()
            refresh_classroom_feed()
            if not os.path.exists(FEED_FILE):
                raise RuntimeError("Scraper finished but did not write a feed file")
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
    """Refresh tasks, calendar, Home Assistant, classroom feed and components."""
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
    refresh_tasks()
    list_serial_ports()
    refresh_classroom_feed()
    if refresh_network:
        refresh_calendar()
        refresh_home_assistant()
        refresh_components()
    return get_state()


def nicegui_main():
    """UI entry point used by main.py.

    ``gui.py`` intentionally contains no UI.  Build your NiceGUI pages and
    replace this body with your ``ui.run(...)`` call, using the variables and
    functions above.
    """
    init()
    print(
        "\nNova backend is ready, but no UI is built yet.\n"
        "Build your NiceGUI pages and start them from gui.nicegui_main().\n"
        "See the gui module docstring and gui.VARIABLES for available data.\n"
    )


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
    "clear_completed_tasks",
    "complete_task",
    "delete_task",
    "due_today",
    "event_display",
    "format_task_due",
    "get_calendar_events",
    "get_classroom_credentials",
    "get_dashboard",
    "get_ha_entities",
    "get_setting",
    "get_state",
    "get_task",
    "get_today_events",
    "ha_call_service",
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
    "task_display",
    "task_status_icon",
    "task_summary",
    "task_to_dict",
    "update_accent",
    "update_classroom_email",
    "update_esp_port",
    "update_scale",
    "update_task",
]


if __name__ == "__main__":
    import pprint

    pprint.pprint(init())
