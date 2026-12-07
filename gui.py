"""Nova NiceGUI front-end.

Run with the conda interpreter (the one that has NiceGUI installed):

    & 'C:\\Users\\calvi\\miniconda3\\python.exe' main.py

All data comes from ``guiapi.py``; this module only renders it.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date

from nicegui import background_tasks, run, ui

import guiapi as gui

# ---------------------------------------------------------------------------
# Theme / constants
# ---------------------------------------------------------------------------
NAV = [
    ('/', 'Dashboard', 'dashboard'),
    ('/tasks', 'Tasks', 'task_alt'),
    ('/calendar', 'Calendar', 'calendar_month'),
    ('/home-assistant', 'Home Assistant', 'home'),
    ('/classroom', 'Classroom', 'school'),
    ('/settings', 'Settings', 'settings'),
]

CARD_STYLE = (
    'background-color: #141822; '
    'border: 1px solid rgba(255, 255, 255, 0.07); '
    'border-radius: 16px;'
)

PRIORITY = {
    0: ('Low', 'grey-7'),
    1: ('Normal', 'blue-5'),
    2: ('High', 'orange-6'),
    3: ('Urgent', 'red-5'),
}
PRIORITY_OPTIONS = {value: label for value, (label, _) in PRIORITY.items()}

TOGGLE_DOMAINS = {
    'light', 'switch', 'fan', 'input_boolean',
    'automation', 'script', 'scene', 'cover', 'media_player',
}

DOMAIN_ICONS = {
    'light': 'lightbulb',
    'switch': 'toggle_on',
    'fan': 'wind_power',
    'sensor': 'sensors',
    'binary_sensor': 'sensors',
    'climate': 'thermostat',
    'media_player': 'play_circle',
    'cover': 'window',
    'automation': 'bolt',
    'script': 'description',
    'scene': 'palette',
    'person': 'person',
    'input_boolean': 'toggle_on',
}


def accent_color() -> str:
    """Current accent hex from the cached settings (no disk read)."""
    name = gui.state.settings.get('accent', 'Blue')
    return gui.ACCENT_COLORS.get(name, gui.ACCENT_COLORS['Blue'])


def ampm(value: str | None) -> str:
    """Convert a 24h time from ui.time_input to 'h:mm AM/PM'."""
    if not value:
        return ''
    try:
        hours, minutes = value.split(':')[:2]
        hour, minute = int(hours), int(minutes)
    except (TypeError, ValueError):
        return value
    period = 'AM' if hour < 12 else 'PM'
    hour = hour % 12 or 12
    return f'{hour}:{minute:02d} {period}'


def empty(text: str, icon: str = 'inbox') -> None:
    with ui.column().classes('w-full items-center justify-center gap-2 py-10 text-grey-6'):
        ui.icon(icon, size='2rem')
        ui.label(text).classes('text-sm')


def stat(label: str, value, icon: str, color: str) -> None:
    with ui.card().classes('flex-1 min-w-[150px] p-4 gap-1').style(CARD_STYLE):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label(label).classes('text-xs uppercase tracking-wider text-grey-5')
            ui.icon(icon, size='1.3rem').style(f'color: {color}')
        ui.label(str(value)).classes('text-3xl font-bold text-white')


def panel():
    return ui.card().classes('w-full p-5 gap-3').style(CARD_STYLE)


# ---------------------------------------------------------------------------
# Shared page shell
# ---------------------------------------------------------------------------
@contextmanager
def shell(active: str, title: str, subtitle: str = ''):
    gui.refresh_local()
    accent = accent_color()
    scale = float(gui.state.settings.get('gui_scale') or 1.0)

    ui.colors(primary=accent)
    ui.dark_mode(value=True)
    ui.query('body').style('background-color: #0b0d12; color: #e5e7eb;')
    ui.query('.nicegui-content').style('padding: 0; gap: 0;')
    ui.query('html').style(f'font-size: {scale * 100:.0f}%;')

    with ui.left_drawer(value=True, fixed=True).props('width=250 breakpoint=0').style(
        'background: linear-gradient(180deg, #141824 0%, #0c0f16 100%);'
        'border-right: 1px solid rgba(255, 255, 255, 0.06);'
    ):
        with ui.column().classes('w-full h-full p-4 gap-1'):
            with ui.row().classes('items-center gap-2 px-2 py-4'):
                ui.icon('auto_awesome', size='1.6rem').style(f'color: {accent}')
                ui.label('NOVA').classes('text-2xl font-black tracking-widest text-white')

            for path, label, icon in NAV:
                button = ui.button(label, icon=icon,
                                   on_click=lambda p=path: ui.navigate.to(p))
                button.props('flat no-caps').classes(
                    'w-full justify-start rounded-xl text-grey-4')
                if path == active:
                    button.style(
                        f'background-color: {accent}22; color: {accent};'
                        'font-weight: 600;'
                    )

            ui.space()

            with ui.column().classes('px-2 pb-2 gap-1 text-xs text-grey-6'):
                ui.label(f"Tasks: {gui.state.task_summary.get('pending', 0)} pending")
                ui.label(f'Classroom: {gui.state.classroom_status}')
                ui.label(f'Scale: {scale:g}x')
                ui.label('Nova Server').classes('text-grey-7 pt-2')

    with ui.column().classes(
        'w-full max-w-[1150px] mx-auto p-5 md:p-8 gap-5'
    ) as content:
        with ui.column().classes('gap-0'):
            ui.label(title).classes('text-3xl font-bold text-white')
            if subtitle:
                ui.label(subtitle).classes('text-sm text-grey-5')
        yield content


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@ui.page('/')
def dashboard_page() -> None:
    with shell('/', 'Dashboard', date.today().strftime('%A, %B %d, %Y')):

        @ui.refreshable
        def body() -> None:
            summary = gui.state.task_summary
            with ui.row().classes('w-full gap-4 flex-wrap'):
                stat('Pending', summary.get('pending', 0), 'pending_actions', '#60a5fa')
                stat('Done', summary.get('done', 0), 'task_alt', '#34d399')
                stat('Events', len(gui.state.calendar_events), 'calendar_month', '#f472b6')
                stat(
                    'Home Assistant',
                    'Online' if gui.state.ha_connected else 'Offline',
                    'home',
                    '#34d399' if gui.state.ha_connected else '#f87171',
                )

            with ui.row().classes('w-full gap-4 flex-wrap items-stretch'):
                # Due today (blue)
                with ui.card().classes('flex-1 min-w-[300px] p-5 gap-2').style(
                    'background-color: rgba(37, 99, 235, 0.14);'
                    'border: 1px solid rgba(96, 165, 250, 0.35);'
                    'border-radius: 16px;'
                ):
                    with ui.row().classes('w-full items-center gap-2'):
                        ui.icon('today', size='1.2rem').style('color: #60a5fa')
                        ui.label('Due Today').classes('text-lg font-semibold text-white')
                        ui.space()
                        ui.badge(str(len(gui.state.due_today)), color='blue-5')
                    if not gui.state.due_today:
                        ui.label('Nothing due today 🎉').classes('text-sm text-grey-4 py-4')
                    for task in gui.state.due_today:
                        with ui.row().classes('w-full items-center gap-2 py-1'):
                            ui.label('⏳')
                            ui.label(task.title).classes('text-sm text-white flex-1')
                            ui.label(task.due_time or 'Any time').classes('text-xs text-blue-2')

                # Upcoming events (green)
                with ui.card().classes('flex-1 min-w-[300px] p-5 gap-2').style(
                    'background-color: rgba(22, 163, 74, 0.12);'
                    'border: 1px solid rgba(74, 222, 128, 0.35);'
                    'border-radius: 16px;'
                ):
                    with ui.row().classes('w-full items-center gap-2'):
                        ui.icon('event', size='1.2rem').style('color: #4ade80')
                        ui.label('Upcoming Events').classes('text-lg font-semibold text-white')
                        ui.space()
                        ui.badge(str(len(gui.state.calendar_events)), color='green-6')

                    if gui.state.calendar_error:
                        ui.label('Calendar unavailable').classes('text-sm text-amber-3')
                        ui.label(gui.state.calendar_error).classes('text-xs text-grey-5')
                    elif not gui.state.calendar_events:
                        ui.label('No events cached yet.').classes('text-sm text-grey-4 py-4')
                    for event in gui.state.calendar_events[:5]:
                        shown = gui.event_display(event)
                        with ui.row().classes('w-full items-start gap-2 py-1'):
                            ui.icon('event', size='0.9rem').classes('mt-1').style('color: #4ade80')
                            with ui.column().classes('flex-1 gap-0 min-w-0'):
                                ui.label(shown['title']).classes('text-sm text-white')
                                ui.label(shown['when']).classes('text-xs text-green-2')

        async def refresh() -> None:
            ui.notify('Refreshing all data…', type='ongoing')
            await run.io_bound(gui.refresh_all)
            body.refresh()
            ui.notify('Data refreshed', type='positive')

        with ui.row().classes('w-full justify-end'):
            ui.button('Refresh all', icon='refresh', on_click=refresh).props('unelevated')

        body()

        # First visit with no calendar/HA cache: warm it in the background.
        needs_warm = (
            (not gui.state.calendar_events and not gui.state.calendar_error)
            or (not gui.state.ha_entities and not gui.state.ha_error)
        )
        if needs_warm:
            async def warm() -> None:
                await run.io_bound(gui.refresh_all)
                try:
                    body.refresh()
                except Exception:
                    pass  # page was closed while refreshing

            background_tasks.create(warm(), name='nova-dashboard-warm',
                                    context=ui.context.client)


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
@ui.page('/tasks')
def tasks_page() -> None:
    with shell('/tasks', 'Tasks', 'Everything on your plate'):

        @ui.refreshable
        def task_list() -> None:
            pending = [t for t in gui.state.tasks if t.status != 'done']
            done = [t for t in gui.state.tasks if t.status == 'done']

            def clear_done() -> None:
                gui.clear_completed_tasks()
                task_list.refresh()
                ui.notify('Completed tasks cleared', type='positive')

            with panel():
                with ui.row().classes('w-full items-center justify-between'):
                    ui.label(f'{len(pending)} pending').classes('text-sm text-grey-5')
                    if done:
                        ui.button('Clear completed', icon='delete_sweep',
                                  on_click=clear_done).props('flat dense color=grey')

                if not pending:
                    empty('All caught up 🎉', 'task_alt')
                for task in pending:
                    task_row(task, task_list.refresh)

            if done:
                with ui.expansion(f'Completed ({len(done)})', icon='task_alt').classes('w-full'):
                    for task in done:
                        task_row(task, task_list.refresh)

        def add_task() -> None:
            title = (title_input.value or '').strip()
            if not title:
                ui.notify('Please enter a task title', type='warning')
                return
            gui.add_task(
                title,
                description=description_input.value or '',
                due_date=date_input.value or '',
                due_time=ampm(time_input.value),
                priority=int(priority_input.value or 0),
            )
            title_input.value = ''
            description_input.value = ''
            date_input.value = ''
            time_input.value = ''
            task_list.refresh()
            ui.notify('Task added', type='positive')

        with panel():
            ui.label('New task').classes('text-lg font-semibold text-white')
            with ui.row().classes('w-full gap-3 flex-wrap items-end'):
                title_input = ui.input('Title').props('outlined dense').classes(
                    'flex-1 min-w-[220px]')
                date_input = ui.date_input('Due date').props('outlined dense').classes('w-44')
                time_input = ui.time_input('Due time').props('outlined dense').classes('w-36')
                priority_input = ui.select(
                    PRIORITY_OPTIONS, value=1, label='Priority',
                ).props('outlined dense').classes('w-36')
            description_input = ui.textarea('Description').props(
                'outlined dense autogrow').classes('w-full')
            with ui.row().classes('w-full justify-end'):
                ui.button('Add task', icon='add', on_click=add_task).props('unelevated')

        task_list()


def task_row(task, refresh) -> None:
    is_done = task.status == 'done'
    today = date.today().isoformat()
    is_overdue = bool(task.due_date) and task.due_date < today and not is_done
    label, color = PRIORITY.get(task.priority, PRIORITY[1])

    def toggle() -> None:
        if is_done:
            gui.reopen_task(task.id)
        else:
            gui.complete_task(task.id)
        refresh()

    def remove() -> None:
        gui.delete_task(task.id)
        refresh()
        ui.notify('Task deleted', type='positive')

    with ui.row().classes('w-full items-start gap-3 py-3 border-b border-white/5'):
        ui.button(
            icon='check_circle' if is_done else 'radio_button_unchecked',
            on_click=toggle,
        ).props('flat round dense').style(
            'color: #34d399;' if is_done else f'color: {accent_color()};'
        )

        with ui.column().classes('flex-1 gap-0 min-w-0'):
            ui.label(task.title).classes(
                'text-sm font-medium ' + ('text-grey-5 line-through' if is_done else 'text-white')
            )
            if task.description:
                ui.label(task.description).classes('text-xs text-grey-6')
            with ui.row().classes('items-center gap-2 mt-1'):
                ui.label(gui.format_task_due(task)).classes(
                    'text-xs ' + ('text-red-4' if is_overdue else 'text-grey-5')
                )
                ui.badge(label, color=color).props('outline')

        ui.button(icon='delete_outline', on_click=remove).props(
            'flat round dense color=grey-6')


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------
@ui.page('/calendar')
def calendar_page() -> None:
    with shell('/calendar', 'Calendar', 'Next 7 days'):

        @ui.refreshable
        def events_view() -> None:
            with panel():
                if gui.state.calendar_error:
                    ui.label('Google Calendar is not available').classes(
                        'text-base font-semibold text-amber-3')
                    ui.label(gui.state.calendar_error).classes('text-sm text-grey-5')
                    ui.label(
                        'Add a credentials.json file or set CALENDER_API_KEY in .env.'
                    ).classes('text-xs text-grey-6')
                if not gui.state.calendar_events:
                    empty('No events cached. Press Refresh.', 'event_busy')
                for event in gui.state.calendar_events:
                    shown = gui.event_display(event)
                    with ui.row().classes(
                        'w-full items-start gap-3 py-3 border-b border-white/5'
                    ):
                        with ui.column().classes('items-center gap-0 w-16'):
                            ui.icon('event', size='1.1rem').style(
                                f'color: {accent_color()}')
                        with ui.column().classes('flex-1 gap-0 min-w-0'):
                            ui.label(shown['title']).classes('text-sm font-medium text-white')
                            ui.label(shown['when']).classes('text-xs text-grey-5')
                            if shown['location']:
                                ui.label(shown['location']).classes('text-xs text-grey-6')
                            if shown['description']:
                                ui.label(shown['description']).classes(
                                    'text-xs text-grey-6 line-clamp-2')
                        if shown['link']:
                            ui.link('Open', shown['link']).classes('text-xs').props(
                                'target=_blank')

        async def refresh() -> None:
            ui.notify('Refreshing calendar…', type='ongoing')
            await run.io_bound(gui.refresh_calendar)
            events_view.refresh()
            if gui.state.calendar_error:
                ui.notify(gui.state.calendar_error, type='negative')
            else:
                ui.notify(f'{len(gui.state.calendar_events)} events', type='positive')

        with ui.row().classes('w-full justify-end'):
            ui.button('Refresh', icon='refresh', on_click=refresh).props('unelevated')

        events_view()


# ---------------------------------------------------------------------------
# Home Assistant
# ---------------------------------------------------------------------------
@ui.page('/home-assistant')
def home_assistant_page() -> None:
    with shell('/home-assistant', 'Home Assistant', 'Live entity states'):

        @ui.refreshable
        def entities_view() -> None:
            with panel():
                if gui.state.ha_error:
                    with ui.row().classes('items-center gap-2'):
                        ui.icon('error_outline').style('color: #f87171')
                        ui.label('Home Assistant is not available').classes(
                            'text-base font-semibold text-white')
                    ui.label(gui.state.ha_error).classes('text-sm text-grey-5')
                    ui.label('Set HA_URL and HA_TOKEN in .env.').classes(
                        'text-xs text-grey-6')
                    return

                if not gui.state.ha_entities:
                    empty('No entities cached. Press Refresh.', 'home')
                    return

                domains = sorted({e['domain'] for e in gui.state.ha_entities.values()})
                for domain in domains:
                    rows = [
                        (eid, ent)
                        for eid, ent in gui.state.ha_entities.items()
                        if ent['domain'] == domain
                    ]
                    with ui.expansion(
                        f'{domain.replace("_", " ").title()} ({len(rows)})',
                        icon=DOMAIN_ICONS.get(domain, 'devices'),
                    ).classes('w-full'):
                        for eid, entity in rows:
                            entity_row(eid, entity, entities_view.refresh)

        async def refresh() -> None:
            ui.notify('Refreshing Home Assistant…', type='ongoing')
            await run.io_bound(gui.refresh_home_assistant)
            entities_view.refresh()
            if gui.state.ha_error:
                ui.notify(gui.state.ha_error, type='negative')
            else:
                ui.notify(f'{len(gui.state.ha_entities)} entities', type='positive')

        with ui.row().classes('w-full justify-end'):
            ui.button('Refresh', icon='refresh', on_click=refresh).props('unelevated')

        entities_view()


def entity_row(entity_id: str, entity: dict, refresh) -> None:
    state = str(entity.get('state') or 'unknown')
    state_lower = state.lower()
    if state_lower in {'on', 'open', 'playing', 'home', 'heat', 'cool'}:
        color = 'green-5'
    elif state_lower in {'unavailable', 'unknown'}:
        color = 'red-5'
    elif state_lower in {'off', 'closed', 'idle', 'paused'}:
        color = 'grey-6'
    else:
        color = 'blue-5'

    async def toggle() -> None:
        try:
            await run.io_bound(gui.ha_toggle, entity_id)
        except Exception as exc:
            ui.notify(str(exc), type='negative')
            return
        refresh()

    with ui.row().classes('w-full items-center gap-3 py-2 border-b border-white/5'):
        ui.icon(DOMAIN_ICONS.get(entity['domain'], 'devices'),
                size='1.1rem').style('color: #a5b4fc')
        with ui.column().classes('flex-1 gap-0 min-w-0'):
            ui.label(entity.get('name') or entity_id).classes('text-sm text-white')
            ui.label(entity_id).classes('text-xs text-grey-6')
        ui.badge(state, color=color).props('outline')
        if entity['domain'] in TOGGLE_DOMAINS:
            ui.button(icon='power_settings_new', on_click=toggle).props(
                'flat round dense color=grey-5')


# ---------------------------------------------------------------------------
# Classroom
# ---------------------------------------------------------------------------
@ui.page('/classroom')
def classroom_page() -> None:
    with shell('/classroom', 'Google Classroom', 'Assignments sync into Tasks'):

        @ui.refreshable
        def feed_view() -> None:
            with panel():
                with ui.row().classes('w-full items-center justify-between'):
                    ui.label('Assignments').classes('text-lg font-semibold text-white')
                    ui.label(
                        f"Updated: {gui.state.classroom_last_updated or 'never'}"
                    ).classes('text-xs text-grey-5')

                assignments = [
                    a for a in gui.state.classroom_assignments
                    if a.get('type') != 'none'
                ]
                if not assignments:
                    empty('No assignments yet. Run the scraper.', 'school')
                for assignment in assignments:
                    due = ' '.join(
                        part for part in (assignment['due_date'], assignment['due_time'])
                        if part
                    )
                    is_overdue = bool(assignment['due_date']) and (
                        assignment['due_date'] < date.today().isoformat()
                    )
                    with ui.row().classes(
                        'w-full items-start gap-3 py-3 border-b border-white/5'
                    ):
                        ui.icon('assignment', size='1.1rem').style(
                            f'color: {accent_color()}').classes('mt-1')
                        with ui.column().classes('flex-1 gap-0 min-w-0'):
                            ui.label(assignment['display_title']).classes(
                                'text-sm font-medium text-white')
                            with ui.row().classes('items-center gap-2 mt-1'):
                                ui.label(due or 'No due date').classes(
                                    'text-xs ' + ('text-red-4' if is_overdue else 'text-grey-5')
                                )
                                if assignment['class_name']:
                                    ui.badge(assignment['class_name'],
                                             color='indigo-5').props('outline')

        status_label = ui.label().classes('text-sm text-grey-5')
        status_label.set_text(f'Scraper: {gui.state.classroom_status}')

        def start_scrape() -> None:
            if gui.classroom_is_running():
                ui.notify('Scraper is already running', type='info')
                return
            status = gui.run_classroom_scraper()
            if status == 'error':
                ui.notify(gui.state.classroom_error or 'Scraper unavailable',
                          type='negative')
            else:
                ui.notify('Scraper started in the background', type='ongoing')

        def save_settings() -> None:
            ui.navigate.to('/settings')

        with ui.row().classes('w-full items-center justify-between gap-3'):
            with ui.row().classes('items-center gap-3'):
                ui.icon('science', size='1.1rem').style('color: #a5b4fc')
                status_label
            with ui.row().classes('gap-2'):
                ui.button('Credentials', icon='key', on_click=save_settings).props(
                    'flat color=grey')
                ui.button('Run scraper', icon='play_arrow',
                          on_click=start_scrape).props('unelevated')

        feed_view()

        last_status = {'value': gui.state.classroom_status}

        def poll() -> None:
            current = gui.state.classroom_status
            status_label.set_text(f'Scraper: {current}')
            if current != last_status['value']:
                last_status['value'] = current
                feed_view.refresh()
                if current == 'done':
                    ui.notify('Classroom feed updated', type='positive')
                elif current == 'error':
                    ui.notify(gui.state.classroom_error or 'Scraper failed',
                              type='negative')

        ui.timer(1.0, poll)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
@ui.page('/settings')
def settings_page() -> None:
    with shell('/settings', 'Settings', 'Preferences and credentials'):
        settings = gui.state.settings

        def change_accent(event) -> None:
            try:
                gui.update_accent(event.value)
            except ValueError as exc:
                ui.notify(str(exc), type='negative')
                return
            ui.colors(primary=gui.ACCENT_COLORS[event.value])
            ui.notify(f'Accent set to {event.value}', type='positive')
            ui.timer(0.6, lambda: ui.navigate.reload(), once=True)

        def change_scale(event) -> None:
            factor = gui.update_scale(event.value)
            ui.query('html').style(f'font-size: {factor * 100:.0f}%;')
            ui.notify(f'Scale set to {factor:g}x', type='positive')

        with panel():
            ui.label('Appearance').classes('text-lg font-semibold text-white')
            with ui.row().classes('w-full gap-4 flex-wrap'):
                ui.select(
                    list(gui.ACCENT_COLORS),
                    value=settings.get('accent', 'Blue'),
                    label='Accent colour',
                    on_change=change_accent,
                ).props('outlined dense').classes('w-48')
                ui.select(
                    {value: f'{value:g}x' for value in gui.SCALE_OPTIONS},
                    value=float(settings.get('gui_scale') or 1.0),
                    label='UI scale',
                    on_change=change_scale,
                ).props('outlined dense').classes('w-40')

        with panel():
            ui.label('ESP32').classes('text-lg font-semibold text-white')
            ports = gui.list_serial_ports()
            saved_port = settings.get('esp_port', '')
            if saved_port and saved_port not in ports:
                ports.insert(0, saved_port)
            if not ports:
                ports = ['(no ports found)']
            default_port = saved_port if saved_port in ports else ports[0]

            with ui.row().classes('w-full gap-3 flex-wrap items-end'):
                port_select = ui.select(
                    ports, value=default_port, label='Serial port',
                ).props('outlined dense').classes('w-56')

                def refresh_ports() -> None:
                    found = gui.list_serial_ports()
                    if saved_port and saved_port not in found:
                        found.insert(0, saved_port)
                    if not found:
                        found = ['(no ports found)']
                    port_select.set_options(
                        found,
                        value=saved_port if saved_port in found else found[0],
                    )
                    ui.notify(f'{len(found)} port(s) found')

                def save_port() -> None:
                    value = port_select.value or ''
                    if value.startswith('('):
                        ui.notify('No serial port selected', type='warning')
                        return
                    gui.update_esp_port(value)
                    ui.notify('Serial port saved', type='positive')

                ui.button('Refresh', icon='refresh', on_click=refresh_ports).props(
                    'flat color=grey')
                ui.button('Save', icon='save', on_click=save_port).props('unelevated')

        with panel():
            ui.label('Google Classroom').classes('text-lg font-semibold text-white')
            ui.label(
                'The email is stored in settings.json; the password goes to the '
                'operating system keyring.'
            ).classes('text-xs text-grey-6')

            email_input = ui.input(
                'Email', value=settings.get('classroom_email', ''),
            ).props('outlined dense').classes('w-full max-w-lg')
            password_input = ui.input(
                'Password', password=True, password_toggle_button=True,
                placeholder='Leave blank to keep the saved password',
            ).props('outlined dense').classes('w-full max-w-lg')

            async def save_credentials() -> None:
                email = (email_input.value or '').strip()
                if not email:
                    ui.notify('Email is required', type='warning')
                    return
                try:
                    await run.io_bound(
                        gui.save_classroom_credentials,
                        email,
                        password_input.value or None,
                    )
                except Exception as exc:
                    ui.notify(str(exc), type='negative')
                    return
                password_input.value = ''
                ui.notify('Classroom credentials saved', type='positive')

            with ui.row().classes('w-full justify-end'):
                ui.button('Save credentials', icon='save',
                          on_click=save_credentials).props('unelevated')


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    gui.init()
    gui.refresh_local()

    try:
        ui.run(
            title='Nova',
            favicon='✨',
            dark=True,
            reload=False,
            show=True,
            port=8080,
        )
    except KeyboardInterrupt:
        # Ctrl+C stops uvicorn; exit quietly instead of printing a traceback.
        print('\nNova stopped.')


def nicegui_main() -> None:
    """Start the UI (called from main.py)."""
    return main()


if __name__ == '__main__':
    main()
