# gui.py  –  NiceGUI version
# --------------------------------------------------------------
#  Project   :  Nova Server
#  GUI       :  nicegui (4.1.0) – replaces the PySide6 version
#  Author    :  c1vix1
# --------------------------------------------------------------

import os
import sys
import json
import threading
from datetime import date, datetime

# ---- ensure the project‑local modules are on the path ----
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

# NiceGUI imports
import nicegui.ui as ui
from nicegui import App, run

# Project modules (dbmgr, taskmgr, components)
import dbmgr
import taskmgr.manager as task_manager
from components import ha, calender, components_status

# ----------------------------------------------------------------------
#  Constants & default settings
# ----------------------------------------------------------------------
BASE_DIR = PROJECT_DIR
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
DEFAULT_SETTINGS = {
    "esp_port": "",
    "gui_scale": 1.0,
    "accent": "Blue",
    "theme": "dark",
    "classroom_email": "",
}
ACCENT_COLORS = {
    "Blue": "#2563eb",
    "Green": "#16a34a",
    "Purple": "#7c3aed",
    "Orange": "#ea580c",
    "Red": "#dc2626",
}

# ----------------------------------------------------------------------
#  Helper – load / save settings (JSON file)
# ----------------------------------------------------------------------
def load_settings():
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            merged = dict(DEFAULT_SETTINGS)
            merged.update(data or {})
            return merged
    except Exception as e:
        print("Settings load error:", e)
    return dict(DEFAULT_SETTINGS)


def save_settings(s):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except Exception as e:
        print("Settings save error:", e)


# ----------------------------------------------------------------------
#  Initialise DB & task‑manager cache (runs once at start)
# ----------------------------------------------------------------------
dbmgr.createTables()
# Quick migration: drop old "| Type: assignment" from descriptions
try:
    con, cur = dbmgr.connection()
    cur.execute(
        "UPDATE tasks SET description = REPLACE(description, ' | Type: assignment', '') "
        "WHERE description LIKE '% | Type: assignment%'"
    )
    con.commit()
except Exception:
    pass


# ----------------------------------------------------------------------
#  NiceGUI pages – each returns a UI layout (no return value needed;
#  we just build the UI tree).
# ----------------------------------------------------------------------


def _sidebar():
    """Left‑hand navigation bar (Pandora‑style)."""
    with ui.sidebarelement().classes('sidebar'):
        ui.label('Nova').classes('app-title')
        for name in ["Dashboard", "Tasks", "Calendar", "Home Assistant", "Classroom", "Settings"]:
            ui.button(name).classes('nav-btn').on_click(lambda n=name: switch_page(n))


def switch_page(name):
    """Hide all panels, show the selected one."""
    for key, p in pages.items():
        p.visible = (key == name)


def _card(title, content):
    with ui.card().classes('card').tight().props('shadow=1'):
        ui.label(title).classes('card-title')
        ui.label(content).classes('card-text')


# ----------------------------------------------------------------------
#  Dashboard – coloured “Due Today / Upcoming Events” boxes + summary
# ----------------------------------------------------------------------
def dashboard_page():
    with ui.column().classes('page'):
        ui.label('Nova Dashboard').classes('title')

        # ------- Top summary cards -------
        with ui.row().classes('summary-cards'):
            # Due Today
            with ui.card().classes('card due-today').tight().props('shadow=1'):
                ui.label('Due Today').classes('card-head')
                try:
                    due = task_manager.due_today()
                    ui.label(f"{len(due)} task(s)").classes('card-body')
                except Exception:
                    ui.label('—').classes('card-body')

            # Upcoming Events
            with ui.card().classes('card upcoming').tight().props('shadow=1'):
                ui.label('Upcoming Events').classes('card-head')
                try:
                    ev = calender.upcoming_events(days=7)
                    ui.label(f"{len(ev)} event(s)").classes('card-body')
                except Exception:
                    ui.label('—').classes('card-body')

            # Home Assistant
            with ui.card().classes('card ha').tight().props('shadow=1'):
                ui.label('Home Assistant').classes('card-head')
                try:
                    with ha.get_client() as c:
                        running = c.check_api_running()
                    ui.label('Connected' if running else 'Down').classes('card-body')
                except Exception:
                    ui.label('Not configured').classes('card-body')

        # ------- Main content area -------
        with ui.row().classes('main-area'):
            # Tasks column
            with ui.column().classes('tasks-col'):
                ui.label('Tasks').classes('sub-title')
                with ui.row().classes('add-row'):
                    task_title = ui.input('Title').classes('input')
                    task_date = ui.date('Due date').classes('input')
                    task_time = ui.input('Due time (HH:MM AM/PM)').classes('input')
                    priority = ui.select(['0','1','2','3'], label='Priority').classes('input')
                    ui.button('Add', on_click=lambda: add_task_nicegui(
                        task_title.value, task_date.value, task_time.value, priority.value)).classes('add-btn')
                ui.label('No tasks yet.').classes('placeholder') if not task_manager.list() else None
                # list area (simple list for now)
                for t in task_manager.list():
                    ui.label(f"{t.title} – Due {t.due_date} {t.due_time} (Prio {t.priority})").classes('task-line')

            # Calendar column
            with ui.column().classes('calendar-col'):
                ui.label('Calendar').classes('sub-title')
                ui.label('Upcoming 7‑day events will appear here.').classes('placeholder')
                # We could call calender.upcoming_events here, but keep it simple.


# ----------------------------------------------------------------------
#  Tasks page – standalone form + list
# ----------------------------------------------------------------------
def tasks_page():
    with ui.column().classes('page'):
        ui.label('Tasks').classes('title')
        with ui.row().classes('form-row'):
            t_title = ui.input('Title').classes('input')
            t_date = ui.date('Due date').classes('input')
            t_time = ui.input('Due time (HH:MM AM/PM)').classes('input')
            t_pri = ui.select(['0','1','2','3'], label='Priority').classes('input')
            ui.button('Add Task', on_click=lambda: add_task_nicegui(
                t_title.value, t_date.value, t_time.value, t_pri.value)).classes('add-btn')
        ui.label('Current tasks:').classes('sub-title')
        for t in task_manager.list():
            ui.label(f"{t.title} – {t.due_date} {t.due_time} (Prio {t.priority})").classes('task-item')


# ----------------------------------------------------------------------
#  Calendar page
# ----------------------------------------------------------------------
def calendar_page():
    with ui.column().classes('page'):
        ui.label('Calendar (next 7 days)').classes('title')
        ui.label('—').classes('placeholder')  # will be filled later


# ----------------------------------------------------------------------
#  Home Assistant page
# ----------------------------------------------------------------------
def ha_page():
    with ui.column().classes('page'):
        ui.label('Home Assistant').classes('title')
        ui.label('—').classes('placeholder')


# ----------------------------------------------------------------------
#  Classroom page – run scraper, show feed
# ----------------------------------------------------------------------
def classroom_page():
    with ui.column().classes('page'):
        ui.label('Google Classroom').classes('title')

        # ---- Run scraper button ----
        with ui.row().classes('scraper-row'):
            ui.label('Feed status:').classes('label')
            feed_status = ui.label('Idle').classes('status')
        ui.button('Run Scraper', on_click=lambda: run_scraper(feed_status)).classes('scraper-btn')

        # ---- Simple feed display (last feed file) ----
        ui.label('Last updated: —').classes('last-updated')
        # Show a few assignments from the feed if it exists
        import os, json as _json
        feed_path = os.path.join(BASE_DIR, "task_manager_feed.json")
        if os.path.exists(feed_path):
            try:
                with open(feed_path, "r", encoding="utf-8") as _f:
                    data = _json.load(_f)
                assignments = data.get("assignments", [])
                ui.label(f"Last updated: {data.get('last_updated','?')}").classes('last-updated')
                for a in assignments[:5]:  # show first 5
                    txt = f"{a.get('name','?')} – {a.get('class','?')} – Due {a.get('month','?')}/{a.get('day','?')}/{a.get('year','?')}"
                    ui.label(txt).classes('assignment-line')
            except Exception as e:
                ui.label(f"Error reading feed: {e}").classes('error')


# ----------------------------------------------------------------------
#  Settings page – accent, scale, ESP port, Classroom credentials
# ----------------------------------------------------------------------
def settings_page():
    with ui.column().classes('page'):
        ui.label('Settings').classes('title')

        # ---- Accent colour ----
        with ui.row().classes('setting-row'):
            ui.label('Accent colour').classes('label')
            accent_sel = ui.select(list(ACCENT_COLORS.keys()), value=load_settings().get('accent','Blue'), on_change=lambda e: update_accent(e.value))
        # ---- GUI scale ----
        with ui.row().classes('setting-row'):
            ui.label('GUI scale').classes('label')
            scale_sel = ui.select(['0.8','1.0','1.25','1.5','2.0'],
                                  value=str(load_settings().get('gui_scale',1.0)),
                                  on_change=lambda e: update_scale(e.value))
        # ---- ESP32 serial port ----
        with ui.row().classes('setting-row'):
            ui.label('ESP32 serial port').classes('label')
            port_sel = ui.select([p.device for p in __import__('serial').tools.list_ports.comports()] or ['(none)'],
                                 value=load_settings().get('esp_port',''), on_change=lambda e: update_port(e.value))
            ui.button('Refresh ports', on_click=lambda: port_sel.set_items([p.device for p in __import__('serial').tools.list_ports.comports()] or ['(none)'])).classes('refresh-btn')
        # ---- Classroom email / password ----
        with ui.row().classes('setting-row'):
            ui.label('Classroom email').classes('label')
            email_in = ui.input(load_settings().get('classroom_email',''), on_change=lambda e: None).classes('email-in')
            ui.label('Password').classes('label')
            pw_in = ui.input(password=True, on_change=lambda e: None).classes('pw-in')

        ui.button('Save settings', on_click=lambda: save_settings_nicegui(
            accent_sel.value, scale_sel.value, port_sel.value, email_in.value, pw_in.value)).classes('save-btn')


# ----------------------------------------------------------------------
#  Internal helpers (called from the page callbacks)
# ----------------------------------------------------------------------
def add_task_nicegui(title, due_date, due_time, priority):
    try:
        task_manager.add(
            title=title.strip(),
            description='',
            due_date=due_date or '',
            due_time=due_time or '',
            priority=int(priority or 0),
        )
        ui.notify('Task added', type='positive')
    except Exception as e:
        ui.notify(f'Error adding task: {e}', type='negative')


def run_scraper(status_label):
    """Run the classroom scraper in a background thread so the UI stays responsive."""
    def _run():
        try:
            from components import classroom
            classroom.scrape_classroom()
            status_label.set_text('Done')
            ui.notify('Classroom scraper finished', type='positive')
        except Exception as e:
            status_label.set_text('Error')
            ui.notify(f'Scraper error: {e}', type='negative')

    threading.Thread(target=_run, daemon=True).start()


def update_accent(colour):
    """Update the CSS variable that NiceGUI uses for the accent colour."""
    nicergui_css = f'''
        <style>
            :root {{ --accent: {ACCENT_COLORS.get(colour, "#2563eb")}; }}
        </style>
    '''
    ui.add_head_html(nicergui_css)
    save_settings({'accent': colour, **{k: v for k, v in load_settings().items() if k != 'accent'}})


def update_scale(val):
    """Scale the whole app font size (nicegui does not have a built‑in scale)."""
    try:
        factor = float(val)
        # NiceGUI does not expose a global font‑size API, so we just store the value.
        save_settings({'gui_scale': factor, **{k: v for k, v in load_settings().items() if k != 'gui_scale'}})
        ui.notify(f'Scale set to {val}', type='info')
    except ValueError:
        ui.notify('Invalid scale value', type='negative')


def update_port(port):
    save_settings({'esp_port': port, **{k: v for k, v in load_settings().items() if k != 'esp_port'}})
    ui.notify(f'ESP32 port set to {port}', type='info')


def save_settings_nicegui(accent, scale, port, email, password):
    """Persist all settings and (optionally) store the classroom password in keyring."""
    s = {
        "accent": accent,
        "gui_scale": float(scale) if scale else 1.0,
        "esp_port": port,
        "classroom_email": email.strip() if email else "",
    }
    # If an email was supplied, store the password in the system keyring
    if email and password:
        try:
            import keyring
            keyring.set_password("component.classroom", email, password)
        except Exception as e:
            ui.notify(f'Keyring error: {e}', type='negative')
    save_settings(s)
    ui.notify('Settings saved', type='positive')


# ----------------------------------------------------------------------
#  NiceGUI app definition + entry point
# ----------------------------------------------------------------------
def nicegui_main():
    # Initialise settings (load once)
    settings = load_settings()

    # ---- Build the page router ----
    global pages
    pages = {
        "Dashboard": dashboard_page(),
        "Tasks": tasks_page(),
        "Calendar": calendar_page(),
        "Home Assistant": ha_page(),
        "Classroom": classroom_page(),
        "Settings": settings_page(),
    }

    # ---- Sidebar (visible on every page) ----
    _sidebar()

    # ---- Initial page ----
    switch_page("Dashboard")

    # ---- Apply accent colour immediately ----
    update_accent(settings.get('accent', 'Blue'))

    # ---- Run the app ----
    run(title="Nova – NiceGUI", favicon=None, reload=False)


# ----------------------------------------------------------------------
#  Entry point when the script is executed
# ----------------------------------------------------------------------
if __name__ == "__main__":
    nicegui_main()