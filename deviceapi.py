"""Nova Device Protocol (NDP/1).

This module is the **server half** of the ESP32 e-ink display link.  It does not
import Bluetooth libraries and it does not render anything.  It builds the
transport-neutral payloads, chunks them for BLE, dispatches actions coming back
from the display, and (optionally) serves the same payloads over HTTP for
firmware testing or a Wi-Fi fallback.

Wire model
----------
The display is a BLE peripheral.  The Nova server is the BLE central: it scans
for the display, connects, and writes a snapshot made of six *sections*:

    1  meta        protocol, revision, section hashes, refresh interval
    2  tasks       pending tasks + summary
    3  calendar    next events
    4  classroom   upcoming assignments
    5  ha          a small curated Home Assistant selection
    6  status      component health / errors

Every section is compact ASCII JSON.  Each section is split into frames:

    byte 0  protocol version (0x01)
    byte 1  message type (0x01 section data, 0x02 action response)
    byte 2  section id (0 for action responses)
    byte 3  chunk index (0 based)
    byte 4  chunk count (1..255)
    byte 5+ JSON fragment (UTF-8/ASCII)

The display reassembles a section until it has ``chunk count`` frames.  A frame
with ``chunk index == 0`` resets the assembly buffer for that section.

See ``ESP32_INTERFACE.md`` for the complete hand-off specification.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import socket
import sys
from datetime import date, datetime

try:  # FastAPI ships with NiceGUI; the CLI keeps working without it.
    from fastapi import Request as _FastAPIRequest
    from fastapi.responses import JSONResponse as _FastAPIResponse
except Exception:  # pragma: no cover - optional at import time
    _FastAPIRequest = object
    _FastAPIResponse = None

# ---------------------------------------------------------------------------
# Protocol constants
# ---------------------------------------------------------------------------
PROTOCOL_VERSION = 1
SERVER_NAME = "Nova"

SERVICE_UUID = "4e4f5641-0001-4e4f-5641-4e4f56410000"
CHAR_SNAPSHOT = "4e4f5641-0002-4e4f-5641-4e4f56410000"  # server -> display (write)
CHAR_REQUEST = "4e4f5641-0003-4e4f-5641-4e4f56410000"   # display -> server (notify)
CHAR_RESPONSE = "4e4f5641-0004-4e4f-5641-4e4f56410000"  # server -> display (write)
CHAR_INFO = "4e4f5641-0005-4e4f-5641-4e4f56410000"      # display -> server (read)

SECTION_META = 1
SECTION_TASKS = 2
SECTION_CALENDAR = 3
SECTION_CLASSROOM = 4
SECTION_HA = 5
SECTION_STATUS = 6
SECTION_ORDER = (
    SECTION_META,
    SECTION_TASKS,
    SECTION_CALENDAR,
    SECTION_CLASSROOM,
    SECTION_HA,
    SECTION_STATUS,
)
SECTION_NAMES = {
    SECTION_META: "meta",
    SECTION_TASKS: "tasks",
    SECTION_CALENDAR: "calendar",
    SECTION_CLASSROOM: "classroom",
    SECTION_HA: "home_assistant",
    SECTION_STATUS: "status",
}

FRAME_SECTION = 0x01
FRAME_RESPONSE = 0x02
HEADER_SIZE = 5
MAX_CHUNKS = 255

TASK_LIMIT = 12
CALENDAR_LIMIT = 8
CLASSROOM_LIMIT = 6
HA_LIMIT = 12
HA_ENTITY_LIMIT = 24

HA_TOGGLE_DOMAINS = {
    "light",
    "switch",
    "fan",
    "input_boolean",
    "automation",
    "script",
    "scene",
    "cover",
    "media_player",
}
HA_ACTIVE_STATES = {
    "on",
    "open",
    "playing",
    "home",
    "heat",
    "cool",
    "unlocked",
}

ACTIONS = (
    "device.ping",
    "device.sync",
    "task.complete",
    "task.reopen",
    "ha.toggle",
)

DEFAULT_REFRESH_SECONDS = 900
MAX_REQUEST_BYTES = 512


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def local_now() -> datetime:
    """Current local time with a UTC offset."""
    return datetime.now().astimezone()


def clip(value, limit: int) -> str:
    """Collapse whitespace and truncate ``value`` to ``limit`` characters."""
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def parse_due(due_date: str, due_time: str = "") -> datetime | None:
    """Parse Nova's ``YYYY-MM-DD`` + ``h:mm AM/PM`` fields into a datetime."""
    due_date = (due_date or "").strip()
    if not due_date:
        return None
    try:
        day = date.fromisoformat(due_date)
    except ValueError:
        return None

    hour, minute = 0, 0
    match = re.match(r"^\s*(\d{1,2}):(\d{2})\s*(AM|PM)?\s*$", due_time or "", re.I)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2))
        period = (match.group(3) or "").upper()
        if period == "AM" and hour == 12:
            hour = 0
        elif period == "PM" and hour != 12:
            hour += 12
    return datetime(
        day.year, day.month, day.day, min(23, max(0, hour)), min(59, max(0, minute))
    )


def parse_iso(value) -> datetime | None:
    """Parse an ISO timestamp, tolerating a trailing ``Z``."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _dumps(obj) -> bytes:
    """Compact, ASCII-only JSON bytes (UTF-8 is still valid ASCII here)."""
    return json.dumps(
        obj, separators=(",", ":"), ensure_ascii=True, default=str
    ).encode("ascii")


def json_bytes(obj) -> bytes:
    """Public wrapper used by the BLE transport for action responses."""
    return _dumps(obj)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _is_overdue(due_date: str) -> bool:
    return bool(due_date) and due_date < date.today().isoformat()


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------
def _tasks_section(src: dict) -> dict:
    today = date.today().isoformat()
    rows = []
    for task in src.get("tasks") or []:
        if (task.get("status") or "pending") == "done":
            continue
        due_date = str(task.get("due_date") or "").strip()
        due_time = str(task.get("due_time") or "").strip()
        due_at = parse_due(due_date, due_time)
        rows.append(
            {
                "id": task.get("id"),
                "title": clip(task.get("title"), 80),
                "due_date": due_date,
                "due_time": due_time,
                "due_at": due_at.isoformat(timespec="minutes") if due_at else None,
                "priority": int(task.get("priority") or 0),
                "overdue": _is_overdue(due_date),
                "today": due_date == today,
            }
        )

    rows.sort(
        key=lambda row: (
            0 if row["overdue"] else 1 if row["today"] else 2,
            row["due_date"] or "9999-12-31",
            row["due_at"] or "9999-12-31T23:59",
        )
    )
    return {
        "summary": dict(src.get("task_summary") or {}),
        "items": rows[:TASK_LIMIT],
        "hidden": max(0, len(rows) - TASK_LIMIT),
    }


def _when(event: dict) -> tuple[str, bool]:
    start_raw = event.get("start")
    all_day = bool(start_raw) and len(str(start_raw)) == 10
    start = parse_iso(start_raw)
    if all_day and start:
        return f"{start.strftime('%a %b %d')} (all day)", True
    if start:
        return (
            f"{start.strftime('%a %b %d, ')}"
            f"{start.strftime('%I:%M %p').lstrip('0')}",
            False,
        )
    return str(start_raw or "No date"), all_day


def _calendar_section(src: dict) -> dict:
    rows = []
    for event in (src.get("calendar_events") or [])[:CALENDAR_LIMIT]:
        when, all_day = _when(event)
        rows.append(
            {
                "title": clip(event.get("summary") or "(No title)", 60),
                "when": when,
                "start": event.get("start"),
                "end": event.get("end"),
                "all_day": all_day,
                "location": clip(event.get("location"), 40) or None,
            }
        )
    return {
        "items": rows,
        "error": clip(src.get("calendar_error"), 120) or None,
        "total": len(src.get("calendar_events") or []),
    }


def _classroom_section(src: dict) -> dict:
    rows = []
    for assignment in src.get("classroom_assignments") or []:
        if (assignment.get("type") or "").lower() == "none":
            continue
        due_date = str(assignment.get("due_date") or "").strip()
        due_time = str(assignment.get("due_time") or "").strip()
        due_at = parse_due(due_date, due_time)
        rows.append(
            {
                "title": clip(assignment.get("title"), 60),
                "class_name": clip(assignment.get("class_name"), 32) or None,
                "due_date": due_date,
                "due_time": due_time,
                "due_at": due_at.isoformat(timespec="minutes") if due_at else None,
                "overdue": _is_overdue(due_date),
            }
        )
    rows.sort(key=lambda row: (row["due_date"] or "9999-12-31", row["due_at"] or ""))
    return {
        "items": rows[:CLASSROOM_LIMIT],
        "hidden": max(0, len(rows) - CLASSROOM_LIMIT),
        "last_updated": src.get("classroom_last_updated"),
        "status": src.get("classroom_status") or "idle",
        "error": clip(src.get("classroom_error"), 120) or None,
    }


def _ha_row(entity_id: str, entity: dict) -> dict:
    attributes = entity.get("attributes") or {}
    domain = entity.get("domain") or entity_id.split(".", 1)[0]
    return {
        "entity_id": entity_id,
        "name": clip(entity.get("name") or entity_id, 28),
        "state": clip(entity.get("state") or "unknown", 24),
        "domain": domain,
        "unit": clip(attributes.get("unit_of_measurement"), 8) or None,
        "controllable": domain in HA_TOGGLE_DOMAINS,
    }


def _ha_section(src: dict) -> dict:
    entities = src.get("ha_entities") or {}
    wanted = (src.get("settings") or {}).get("device_ha_entities") or []

    if wanted:
        rows = [
            _ha_row(entity_id, entities[entity_id])
            for entity_id in wanted[:HA_ENTITY_LIMIT]
            if entity_id in entities
        ]
    else:
        controllable = [
            (entity_id, entity)
            for entity_id, entity in entities.items()
            if (entity.get("domain") or "") in HA_TOGGLE_DOMAINS
        ]
        sensors = [
            (entity_id, entity)
            for entity_id, entity in entities.items()
            if (entity.get("domain") or "") in {"sensor", "binary_sensor", "person"}
        ]

        def _active(item) -> int:
            return 0 if str(item[1].get("state") or "").lower() in HA_ACTIVE_STATES else 1

        controllable.sort(key=lambda item: (_active(item), item[1].get("name") or item[0]))
        sensors.sort(key=lambda item: item[1].get("name") or item[0])
        rows = [
            _ha_row(entity_id, entity)
            for entity_id, entity in (controllable[:8] + sensors[:4])
        ]

    return {
        "connected": bool(src.get("ha_connected")),
        "error": clip(src.get("ha_error"), 120) or None,
        "items": rows[:HA_LIMIT],
        "total_available": len(entities),
    }


def _status_section(src: dict) -> dict:
    components = src.get("component_status") or {}
    errors = {}
    for key in ("calendar_error", "ha_error", "classroom_error"):
        value = clip(src.get(key), 120)
        if value:
            errors[key.replace("_error", "")] = value
    return {
        "calendar_ok": not bool(src.get("calendar_error")),
        "ha_ok": bool(src.get("ha_connected")),
        "classroom_ok": bool(src.get("classroom_last_updated"))
        and src.get("classroom_status") != "error",
        "classroom_status": src.get("classroom_status") or "idle",
        "components": {
            str(key): bool((value or {}).get("ok"))
            for key, value in components.items()
            if isinstance(value, dict)
        },
        "errors": errors,
    }


_SECTION_BUILDERS = (
    (SECTION_TASKS, _tasks_section),
    (SECTION_CALENDAR, _calendar_section),
    (SECTION_CLASSROOM, _classroom_section),
    (SECTION_HA, _ha_section),
    (SECTION_STATUS, _status_section),
)


def _item_count(section_id: int, data: dict) -> int:
    if section_id == SECTION_TASKS:
        return int((data.get("summary") or {}).get("pending") or len(data.get("items") or []))
    return len(data.get("items") or [])


# ---------------------------------------------------------------------------
# Snapshot building
# ---------------------------------------------------------------------------
def build_snapshot() -> dict:
    """Build every section, stamp a revision, and return the transfer bundle.

    The returned dict contains the ``raw`` bytes of each section so both the BLE
    transport and the HTTP preview use exactly the same payload.
    """
    import guiapi

    src = guiapi.device_source()
    sections: dict[int, dict] = {}
    fingerprint = hashlib.sha256()

    for section_id, builder in _SECTION_BUILDERS:
        data = builder(src)
        raw = _dumps(data)
        entry = {
            "id": section_id,
            "name": SECTION_NAMES[section_id],
            "data": data,
            "raw": raw,
            "bytes": len(raw),
            "sha256": _sha(raw),
            "items": _item_count(section_id, data),
        }
        sections[section_id] = entry
        fingerprint.update(f"{section_id}:{entry['sha256']}".encode("ascii"))

    revision = guiapi.device_revision_for(fingerprint.hexdigest()[:16])

    settings = src.get("settings") or {}
    try:
        refresh = int(settings.get("device_refresh_seconds") or DEFAULT_REFRESH_SECONDS)
    except (TypeError, ValueError):
        refresh = DEFAULT_REFRESH_SECONDS
    refresh = max(60, min(86400, refresh))

    now = local_now()
    meta = {
        "protocol": PROTOCOL_VERSION,
        "server": SERVER_NAME,
        "device_name": clip(settings.get("device_name") or SERVER_NAME, 24),
        "revision": revision,
        "session": src.get("session") or "",
        "generated_at": now.isoformat(timespec="seconds"),
        "next_refresh_seconds": refresh,
        "actions": list(ACTIONS),
        "sections": [
            {
                "id": entry["id"],
                "name": entry["name"],
                "bytes": entry["bytes"],
                "sha256": entry["sha256"],
                "items": entry["items"],
            }
            for entry in (sections[sid] for sid in SECTION_ORDER if sid != SECTION_META)
        ],
        "limits": {
            "tasks": TASK_LIMIT,
            "calendar": CALENDAR_LIMIT,
            "classroom": CLASSROOM_LIMIT,
            "home_assistant": HA_LIMIT,
        },
    }
    meta_raw = _dumps(meta)
    sections[SECTION_META] = {
        "id": SECTION_META,
        "name": SECTION_NAMES[SECTION_META],
        "data": meta,
        "raw": meta_raw,
        "bytes": len(meta_raw),
        "sha256": _sha(meta_raw),
        "items": len(meta["sections"]),
    }

    return {
        "protocol": PROTOCOL_VERSION,
        "device": SERVER_NAME,
        "revision": revision,
        "generated_at": meta["generated_at"],
        "next_refresh_seconds": refresh,
        "order": list(SECTION_ORDER),
        "sections": sections,
        "total_bytes": sum(entry["bytes"] for entry in sections.values()),
    }


def snapshot_json() -> dict:
    """JSON-friendly snapshot for the HTTP reference API."""
    snapshot = build_snapshot()
    return {
        "protocol": snapshot["protocol"],
        "device": snapshot["device"],
        "revision": snapshot["revision"],
        "generated_at": snapshot["generated_at"],
        "next_refresh_seconds": snapshot["next_refresh_seconds"],
        "total_bytes": snapshot["total_bytes"],
        "sections": [
            {
                "id": snapshot["sections"][section_id]["id"],
                "name": snapshot["sections"][section_id]["name"],
                "bytes": snapshot["sections"][section_id]["bytes"],
                "sha256": snapshot["sections"][section_id]["sha256"],
                "items": snapshot["sections"][section_id]["items"],
                "data": snapshot["sections"][section_id]["data"],
            }
            for section_id in snapshot["order"]
        ],
    }


# ---------------------------------------------------------------------------
# Framing (server reference implementation)
# ---------------------------------------------------------------------------
def encode_frames(
    section_id: int,
    raw: bytes,
    chunk_size: int,
    message_type: int = FRAME_SECTION,
) -> list[bytes]:
    """Split ``raw`` into NDP frames with a ``chunk_size`` byte ATT payload."""
    if not 0 <= int(section_id) <= 255:
        raise ValueError("section_id must be 0..255")
    if not 0 <= int(message_type) <= 255:
        raise ValueError("message_type must be 0..255")
    if chunk_size <= HEADER_SIZE:
        raise ValueError(f"chunk_size must be greater than {HEADER_SIZE}")

    capacity = int(chunk_size) - HEADER_SIZE
    count = max(1, (len(raw) + capacity - 1) // capacity)
    if count > MAX_CHUNKS:
        raise ValueError(
            f"section {section_id} needs {count} chunks; max is {MAX_CHUNKS}"
        )

    frames = []
    for index in range(count):
        header = bytes(
            [
                PROTOCOL_VERSION,
                int(message_type),
                int(section_id),
                index,
                count,
            ]
        )
        frames.append(header + raw[index * capacity : (index + 1) * capacity])
    return frames


def decode_frames(frames) -> dict[tuple[int, int], bytes]:
    """Reference reassembly, used by tests and useful to firmware authors.

    Returns ``{(message_type, section_id): raw_bytes}``.
    """
    buffers: dict[tuple[int, int], dict] = {}
    for frame in frames:
        frame = bytes(frame)
        if len(frame) < HEADER_SIZE:
            raise ValueError("frame shorter than the 5 byte header")
        version, message_type, section_id, index, count = frame[:5]
        if version != PROTOCOL_VERSION:
            raise ValueError(f"unsupported protocol version {version}")
        if count == 0:
            raise ValueError("chunk count must be >= 1")
        if index >= count:
            raise ValueError("chunk index outside chunk count")

        key = (message_type, section_id)
        if index == 0:
            # A transfer restarts at frame zero; drop any partial buffer.
            state = {"count": count, "parts": {}}
            buffers[key] = state
        else:
            state = buffers.get(key)
            if state is None:
                state = {"count": count, "parts": {}}
                buffers[key] = state
            if state["count"] != count:
                raise ValueError(
                    f"chunk count changed mid-transfer for {key}: "
                    f"{state['count']} -> {count}"
                )
        state["parts"][index] = frame[HEADER_SIZE:]

    output = {}
    for key, state in buffers.items():
        if len(state["parts"]) != state["count"]:
            raise ValueError(
                f"incomplete transfer for {key}: "
                f"{len(state['parts'])}/{state['count']} chunks"
            )
        output[key] = b"".join(state["parts"][i] for i in range(state["count"]))
    return output


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------
def _error(request_id, code: str, message: str, action: str | None = None) -> dict:
    return {
        "id": request_id,
        "ok": False,
        "action": action,
        "error": {"code": code, "message": clip(message, 160)},
        "server_time": local_now().isoformat(timespec="seconds"),
    }


def dispatch_action(request) -> dict:
    """Handle one action request from the display.  Never raises."""
    import guiapi

    request_id = None
    try:
        if isinstance(request, (bytes, bytearray)):
            request = bytes(request).decode("utf-8")
        if isinstance(request, str):
            request = json.loads(request)
        if not isinstance(request, dict):
            raise ValueError("request must be a JSON object")
    except Exception as exc:
        return _error(None, "bad_json", f"Invalid request JSON: {exc}")

    request_id = request.get("id")
    action = str(request.get("action") or "").strip()
    params = request.get("params") or {}
    if not isinstance(params, dict):
        return _error(request_id, "bad_params", "params must be an object", action)

    try:
        if action == "device.ping":
            return _ok(request_id, action, {"pong": True})

        if action == "device.sync":
            return _ok(request_id, action, {"queued": True})

        if action in {"task.complete", "task.reopen"}:
            try:
                task_id = int(params.get("task_id"))
            except (TypeError, ValueError):
                return _error(
                    request_id, "bad_param", "task_id must be an integer", action
                )
            if action == "task.complete":
                changed = guiapi.complete_task(task_id)
            else:
                changed = guiapi.reopen_task(task_id)
            if not changed:
                return _error(
                    request_id, "not_found", f"Task {task_id} was not found", action
                )
            task = guiapi.get_task(task_id)
            return _ok(
                request_id,
                action,
                {
                    "task_id": task_id,
                    "status": getattr(task, "status", None),
                },
            )

        if action == "ha.toggle":
            entity_id = str(params.get("entity_id") or "").strip()
            if not entity_id:
                return _error(
                    request_id, "bad_param", "entity_id is required", action
                )
            domain = entity_id.split(".", 1)[0]
            if domain not in HA_TOGGLE_DOMAINS:
                return _error(
                    request_id,
                    "unsupported",
                    f"{domain} entities cannot be toggled",
                    action,
                )
            if entity_id not in guiapi.state.ha_entities:
                return _error(
                    request_id, "not_found", f"{entity_id} is not cached", action
                )
            guiapi.ha_toggle(entity_id)
            entity = guiapi.state.ha_entities.get(entity_id) or {}
            return _ok(
                request_id,
                action,
                {"entity_id": entity_id, "state": entity.get("state")},
            )

        return _error(request_id, "unknown_action", f"Unknown action {action!r}", action)
    except Exception as exc:  # network failures, HA errors, ...
        return _error(request_id, "internal", str(exc), action)


def _ok(request_id, action: str, result: dict) -> dict:
    import guiapi

    return {
        "id": request_id,
        "ok": True,
        "action": action,
        "revision": guiapi.state.device_revision,
        "result": result,
        "server_time": local_now().isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------------------
# HTTP reference API (also a Wi-Fi fallback transport)
# ---------------------------------------------------------------------------
def _request_token(request) -> str:
    token = (request.headers.get("x-nova-token") or "").strip()
    authorization = (request.headers.get("authorization") or "").strip()
    if not token and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    return token


def _authorized(request) -> bool:
    import guiapi

    expected = (guiapi.get_setting("device_token") or "").strip()
    if not expected:
        return True
    return hmac.compare_digest(_request_token(request), expected)


def local_base_url(port: int = 8080) -> str:
    """Best-effort URL the display or a phone on the LAN can reach."""
    host = "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            host = sock.getsockname()[0]
    except Exception:
        try:
            host = socket.gethostbyname(socket.gethostname())
        except Exception:
            pass
    return f"http://{host}:{port}"


def register_routes(app, prefix: str = "/api/device/v1"):
    """Attach the HTTP reference endpoints to a FastAPI/Starlette app."""
    if getattr(app, "_nova_device_routes", False):
        return app
    if _FastAPIResponse is None:
        raise RuntimeError("FastAPI is required for the device HTTP API")

    app._nova_device_routes = True

    def _unauthorized():
        return _FastAPIResponse(
            {"ok": False, "error": {"code": "unauthorized", "message": "Invalid token"}},
            status_code=401,
        )

    @app.get(prefix + "/health")
    def device_health():
        import guiapi

        return {
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "device": SERVER_NAME,
            "revision": guiapi.state.device_revision,
            "server_time": local_now().isoformat(timespec="seconds"),
        }

    @app.get(prefix + "/snapshot")
    def device_snapshot_http(request: _FastAPIRequest):
        if not _authorized(request):
            return _unauthorized()
        return snapshot_json()

    @app.get(prefix + "/sections/{section_id}")
    def device_section_http(section_id: int, request: _FastAPIRequest):
        if not _authorized(request):
            return _unauthorized()
        snapshot = snapshot_json()
        for section in snapshot["sections"]:
            if section["id"] == section_id:
                return section
        return _FastAPIResponse(
            {
                "ok": False,
                "error": {
                    "code": "bad_section",
                    "message": f"Unknown section {section_id}",
                },
            },
            status_code=404,
        )

    @app.post(prefix + "/action")
    async def device_action_http(request: _FastAPIRequest):
        import asyncio

        if not _authorized(request):
            return _unauthorized()
        try:
            payload = await request.json()
        except Exception as exc:
            return _FastAPIResponse(
                {
                    "ok": False,
                    "error": {"code": "bad_json", "message": str(exc)},
                },
                status_code=400,
            )
        return await asyncio.to_thread(dispatch_action, payload)

    return app


# ---------------------------------------------------------------------------
# Self test
# ---------------------------------------------------------------------------
def selftest() -> int:
    """Build a snapshot, round-trip frames, and exercise an action."""
    import guiapi

    guiapi.init()
    snapshot = build_snapshot()

    print(f"NDP/{PROTOCOL_VERSION} snapshot revision {snapshot['revision']}")
    print(f"{'id':>3}  {'section':<16} {'bytes':>6}  {'chunks@239':>10}  sha256")
    for section_id in snapshot["order"]:
        entry = snapshot["sections"][section_id]
        chunks = len(encode_frames(section_id, entry["raw"], 239))
        print(
            f"{section_id:>3}  {entry['name']:<16} {entry['bytes']:>6}  "
            f"{chunks:>10}  {entry['sha256']}"
        )

    for section_id in snapshot["order"]:
        entry = snapshot["sections"][section_id]
        frames = encode_frames(section_id, entry["raw"], 239)
        decoded = decode_frames(frames)
        assert decoded[(FRAME_SECTION, section_id)] == entry["raw"]
        json.loads(entry["raw"])
    print("frame round-trip: ok")

    for action in ("device.ping", "device.frobnicate"):
        print("action:", json.dumps(dispatch_action({"id": "t", "action": action})))

    print(f"total payload: {snapshot['total_bytes']} bytes")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    if "--dump" in sys.argv:
        print(json.dumps(snapshot_json(), indent=2))
        raise SystemExit(0)
    print(__doc__)
