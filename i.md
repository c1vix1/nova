# GUI info

Done. gui.py is now backend‑only (no NiceGUI imports), so you can build the UI yourself on top of it. I also added GUI_API.md with the full reference.

Variables you can bind to — gui.state

| Variable | Type | Meaning |
| :--- | :---: | ---: |
| settings | dict | saved settings |
| tasks | list[Task] | all tasks |
| task_summary | dict | total, pending, done, overdue, due_today |
| due_today | list[Task] | tasks due today |
| overdue | list[Task] | past‑due tasks |
| calendar_events | list[dict] | upcoming events |
| calendar_error | str/None | calendar error |
| ha_entities | dict | entity_id -> entity |
| ha_connected | bool | HA reachable |
| ha_error | str / None | HA error |
| classroom_assignments | list[dict] | normalised assignments |
| classroom_last_updated | str / None | feed timestamp |
| classroom_statu | str | idle / running / done / error |
| serial_ports | list[str] | available ports |
| classroom_error | str / None | scraper error |
| component_status | dict | component health |

Also gui.get_state() returns all of it as a plain dict, and gui.get_dashboard() returns a ready‑made dashboard bundle.

Settings keys
esp_port, gui_scale, accent, theme, classroom_email

Constants: ACCENT_COLORS, SCALE_OPTIONS, VARIABLES, SETTINGS_KEYS, BASE_DIR, SETTINGS_FILE, FEED_FILE.

Functions implemented in gui.py
Init/refresh: init(), refresh_local(), refresh_all(), refresh_tasks(), refresh_calendar(), refresh_home_assistant(), refresh_classroom_feed(), refresh_components()
Settings: load_settings, save_settings, get_setting, update_accent, accent_color, update_scale, update_esp_port, update_classroom_email, save_classroom_credentials, get_classroom_credentials, list_serial_ports
Tasks: add_task, list_tasks, get_task, update_task, delete_task, complete_task, reopen_task, clear_completed_tasks, task_summary, due_today, overdue_tasks, plus display helpers task_to_dict, task_display, format_task_due, task_status_icon
Calendar: get_calendar_events, get_today_events, event_display
Home Assistant: ha_status, get_ha_entities, ha_toggle, ha_turn_on, ha_turn_off, ha_call_service
Classroom: load_classroom_feed, run_classroom_scraper(wait=False), classroom_is_running
Notes
gui.py now works in both Python installs (no nicegui dependency).
nicegui_main() is left as the place to start your UI; python main.py currently initialises the backend and prints a reminder.
The old code called task_manager.add() on the module instead of the singleton — that's fixed by binding from taskmgr.manager import manager.
Network calls never crash the UI: failures land in calendar_error / ha_error / classroom_error.
Example:

import gui

gui.init()
gui.refresh_all()

for t in gui.state.tasks:
    print(gui.task_status_icon(t), t.title, "—", gui.format_task_due(t))
Build your pages, then put ui.run(...) inside gui.nicegui_main().