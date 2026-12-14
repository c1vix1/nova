# Nova GUI API (`guiapi.py`)

`guiapi.py` is the **backend only** — no NiceGUI imports, no pages. `gui.py`
imports it and renders the NiceGUI front-end. Your UI can do the same:

```python
import guiapi as gui

gui.init()          # database + local caches (no network)
gui.refresh_all()   # tasks + calendar + Home Assistant + classroom + components

for task in gui.state.tasks:
    print(gui.task_status_icon(task), task.title, gui.format_task_due(task))
```

---

## Live state (`gui.state`)

| Variable | Type | Meaning |
|---|---|---|
| `settings` | `dict` | Persisted settings (see `SETTINGS_KEYS`). |
| `tasks` | `list[Task]` | All tasks, sorted by due date/time. |
| `task_summary` | `dict` | `total`, `pending`, `done`, `overdue`, `due_today`. |
| `due_today` | `list[Task]` | Pending tasks due today. |
| `overdue` | `list[Task]` | Pending tasks past their due date. |
| `calendar_events` | `list[dict]` | Upcoming Google Calendar events. |
| `calendar_error` | `str \| None` | Last calendar error. |
| `ha_entities` | `dict` | `entity_id -> {entity_id, name, state, domain, attributes}`. |
| `ha_connected` | `bool` | Home Assistant responded. |
| `ha_error` | `str \| None` | Last Home Assistant error. |
| `classroom_assignments` | `list[dict]` | Normalised assignments from the feed. |
| `classroom_last_updated` | `str \| None` | Feed timestamp. |
| `classroom_status` | `str` | `idle`, `running`, `done`, or `error`. |
| `classroom_error` | `str \| None` | Last scraper error. |
| `serial_ports` | `list[str]` | Available serial ports. |
| `component_status` | `dict` | Result of `components.components_status()`. |
| `device` | `dict` | BLE link status (`state`, `connected`, `last_push`, `error`, …). |
| `device_revision` | `int` | Increments when the ESP32 payload changes. |
| `device_session` | `str` | Random id for this server run (resets the revision). |

`gui.get_state()` returns the whole state as a plain dict.
`gui.get_dashboard()` returns a ready-made dashboard bundle.

### Settings keys

| Key | Meaning |
|---|---|
| `esp_port` | ESP32 serial port (legacy USB transport). |
| `gui_scale` | UI scale factor (0.5 – 3.0). |
| `accent` | Accent name: `Blue`, `Green`, `Purple`, `Orange`, `Red`. |
| `theme` | `dark` or `light`. |
| `classroom_email` | Google Classroom email. |
| `class_aliases` | `{full course name: short alias}` used in tasks and the display. |
| `device_name` | BLE name the display advertises (default `Nova`). |
| `device_ble_enabled` | Run the BLE central/push loop. |
| `device_refresh_seconds` | Seconds between full pushes (60 – 86400). |
| `device_chunk_bytes` | ATT write size override (`0` = derive from MTU). |
| `device_token` | Bearer token for the HTTP device API. |
| `device_ha_entities` | Exact Home Assistant entity ids for the display. |

### Constants

- `gui.ACCENT_COLORS` — name → hex.
- `gui.SCALE_OPTIONS` — `(0.8, 1.0, 1.25, 1.5, 2.0)`.
- `gui.VARIABLES` — variable descriptions.
- `gui.SETTINGS_KEYS` — settings descriptions.
- `gui.BASE_DIR`, `gui.SETTINGS_FILE`, `gui.FEED_FILE`.

---

## Initialisation / refresh

| Function | Returns | Notes |
|---|---|---|
| `init(refresh_network=False)` | `dict` | Creates DB tables, loads settings/tasks/feed/ports. |
| `refresh_local()` | `dict` | Disk-only refresh; no network. |
| `refresh_all(days=7)` | `dict` | Everything, including Calendar + HA. |
| `refresh_tasks()` | `list[Task]` | Reloads tasks/summary/due/overdue. |
| `refresh_calendar(days=7)` | `list[dict]` | Failures go to `state.calendar_error`. |
| `refresh_home_assistant()` | `dict` | Failures go to `state.ha_error`. |
| `refresh_classroom_feed()` | `list[dict]` | Reloads `task_manager_feed.json`. |
| `refresh_components()` | `dict` | Component health check. |
| `get_state()` | `dict` | Plain-dict snapshot. |
| `get_dashboard()` | `dict` | Dashboard bundle. |

## Settings

| Function | Returns |
|---|---|
| `load_settings()` | `dict` |
| `save_settings(settings=None, **changes)` | `dict` |
| `get_setting(key, default=None)` | value |
| `update_accent(colour)` | hex string |
| `accent_color(colour=None)` | hex string |
| `update_scale(value)` | float |
| `update_esp_port(port)` | str |
| `update_classroom_email(email)` | str |
| `save_classroom_credentials(email, password=None)` | email |
| `get_classroom_credentials()` | `(email, password)` |
| `list_serial_ports()` | `list[str]` |

## Tasks

| Function | Returns |
|---|---|
| `add_task(title, description="", due_date="", due_time="", priority=0)` | `Task` |
| `list_tasks(status=None)` | `list[Task]` |
| `get_task(task_id)` | `Task \| None` |
| `update_task(task_id, **fields)` | `Task \| None` |
| `delete_task(task_id)` | `bool` |
| `complete_task(task_id)` | `bool` |
| `reopen_task(task_id)` | `bool` |
| `clear_completed_tasks()` | `int` |
| `task_summary()` | `dict` |
| `due_today()` | `list[Task]` |
| `overdue_tasks()` | `list[Task]` |
| `task_to_dict(task)` | `dict` |
| `task_display(task)` | `dict` (adds `due`, `icon`, `is_done`) |
| `format_task_due(task)` | `str` |
| `task_status_icon(task)` | `"✅"` / `"⏳"` |

Allowed `update_task` fields: `title`, `description`, `due_date`, `due_time`,
`priority`, `status`.

## Calendar

| Function | Returns |
|---|---|
| `get_calendar_events(days=7)` | `list[dict]` (raises if not configured) |
| `get_today_events()` | `list[dict]` |
| `event_display(event)` | `dict` with `title`, `when`, `location`, `link` |

## Home Assistant

| Function | Returns |
|---|---|
| `ha_status()` | `{ok, connected, error}` |
| `get_ha_entities()` | `dict` |
| `ha_services()` | `{domain: [service, ...]}` |
| `ha_toggle(entity_id)` | `bool` |
| `ha_turn_on(entity_id)` | `bool` |
| `ha_turn_off(entity_id)` | `bool` |
| `ha_call_service(domain, service, entity_id=None, **data)` | result |

The Home Assistant page exposes per-domain quick actions (toggle,
open/close, play/pause, …), brightness/temperature/volume dialogs, and a
free-form **Call service** dialog backed by `ha_services()`. Service `data`
is passed through as keyword arguments, so keys such as `brightness_pct`,
`temperature`, `rgb_color` and `volume_level` work directly.

## ESP32 device link (NDP/1)

The display protocol is documented in [ESP32_INTERFACE.md](ESP32_INTERFACE.md).
`deviceapi.py` builds the payloads and handles actions; `blelink.py` is the BLE
central. The same data is also served at `/api/device/v1/*` for testing.

| Function | Returns |
|---|---|
| `device_source()` | Consistent copy of the data used by the payload |
| `device_snapshot()` | Full snapshot bundle (sections + metadata) |
| `device_status()` | Enriched `state.device` (settings, capabilities) |
| `device_dispatch(request)` | Action response dict |
| `device_http_base()` | LAN URL for the HTTP reference API |
| `device_token()` | HTTP bearer token (creates one on first use) |
| `update_device_settings(**changes)` | Saved settings dict |
| `start_device_link()` / `stop_device_link()` | Start/stop the BLE worker |
| `push_device_snapshot()` | Queue a push |
| `reconnect_device()` | Drop the BLE session and retry |

## Google Classroom

| Function | Returns |
|---|---|
| `load_classroom_feed()` | `{last_updated, assignments}` |
| `run_classroom_scraper(wait=False)` | `"running"` (or final status with `wait=True`) |
| `classroom_is_running()` | `bool` |
| `get_class_aliases()` | `{full course name: alias}` |
| `update_class_aliases(mapping)` | saved mapping |
| `set_class_alias(class_name, alias)` | saved mapping (`alias=""` clears) |
| `class_display_name(class_name)` | alias or the original name |
| `classroom_classes()` | known course names (classes.json + aliases + feed) |

Assignments are normalised to:

```python
{
    "title": "...",
    "class_name": "...",       # alias when configured
    "class_full": "...",       # original Google Classroom course name
    "display_title": "Name (Class)",  # or just Name
    "due_date": "YYYY-MM-DD",
    "due_time": "11:59 PM",
    "date_type": "due" | "posted",
    "type": "assignment" | ...,
    "raw": {...},
}
```

Class aliases live in `settings.json` under `class_aliases` and are applied by
the scraper (so synced tasks get short titles) and again when the feed is
normalised. The Classroom page has an **Aliases** editor.

---

## The UI

`gui.py` is the NiceGUI front-end (sidebar, dashboard, tasks, calendar, Home
Assistant, classroom, device, settings). `main.py` starts it through
`gui.nicegui_main()`. The Device page (`/device`) enables the BLE link, shows
the link status and payload preview, and exposes the HTTP token. Run:

```powershell
& .\.conda\python.exe main.py
```

To build a different UI, load the backend as shown above, build your pages, and
call `ui.run(...)` from your own entry point.
