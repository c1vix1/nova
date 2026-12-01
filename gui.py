import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import Qt, QDate, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QLabel,
    QPushButton,
    QLineEdit,
    QTextEdit,
    QComboBox,
    QDateEdit,
    QScrollArea,
    QFrame,
    QStackedWidget,
    QMessageBox,
    QSizePolicy,
)

from taskmgr.manager import manager as task_manager
from components import ha, calender, components_status

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
DEFAULT_SETTINGS = {"esp_port": "", "gui_scale": 1.0, "accent": "Blue", "theme": "dark"}
ACCENT_COLORS = {
    "Blue": "#2563eb",
    "Green": "#16a34a",
    "Purple": "#7c3aed",
    "Orange": "#ea580c",
    "Red": "#dc2626",
}


def load_settings():
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            merged = dict(DEFAULT_SETTINGS)
            merged.update(data or {})
            return merged
    except Exception:
        pass
    return dict(DEFAULT_SETTINGS)


def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
    except Exception as e:
        print("Settings save error:", e)


class Worker(QThread):
    finished = Signal(object)

    def __init__(self, func):
        super().__init__()
        self.func = func

    def run(self):
        try:
            self.func()
            self.finished.emit(None)
        except Exception as e:
            self.finished.emit(e)


class NovaWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nova Server")
        self.resize(1200, 800)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Sidebar
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(200)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(12, 16, 12, 16)
        sidebar_layout.setSpacing(6)

        title_lbl = QLabel("Nova")
        title_lbl.setObjectName("appTitle")
        sidebar_layout.addWidget(title_lbl)

        self.stack = QStackedWidget()
        self.pages = []
        self.sidebar_buttons = []
        page_defs = [
            ("Dashboard", self._build_dashboard),
            ("Tasks", self._build_tasks),
            ("Calendar", self._build_calendar),
            ("Home Assistant", self._build_ha),
            ("Classroom", self._build_classroom),
            ("Settings", self._build_settings),
        ]
        for name, builder in page_defs:
            page = builder()
            self.pages.append(page)
            self.stack.addWidget(page)
            btn = QPushButton(name)
            btn.setObjectName("navButton")
            btn.setCheckable(True)
            btn.clicked.connect(lambda checked, i=len(self.pages)-1: self.switch_page(i))
            sidebar_layout.addWidget(btn)
            self.sidebar_buttons.append(btn)

        sidebar_layout.addStretch()
        self.sidebar_buttons[0].setChecked(True)

        layout.addWidget(self.sidebar)
        layout.addWidget(self.stack, 1)

        self.refresh_all()

    # ---------- Dashboard ----------
    def _build_dashboard(self):
        w = QWidget()
        v = QVBoxLayout(w)
        # Summary cards at top
        top = QHBoxLayout()
        self.dash_tasks_lbl = QLabel("Tasks: -")
        self.dash_cal_lbl = QLabel("Calendar: -")
        self.dash_ha_lbl = QLabel("Home Assistant: -")
        for lbl in (self.dash_tasks_lbl, self.dash_cal_lbl, self.dash_ha_lbl):
            lbl.setStyleSheet("font-size: 16px; font-weight: bold;")
            top.addWidget(lbl)
        top.addStretch()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_all)
        top.addWidget(refresh_btn)
        v.addLayout(top)

        # Colored boxes below
        mid = QHBoxLayout()
        self.dash_due_area = self._scroll_area()
        self.dash_events_area = self._scroll_area()
        self.dash_due_area.widget().setStyleSheet(
            "background-color: rgba(37, 99, 235, 0.25); border-radius: 12px; padding: 10px;"
        )
        self.dash_events_area.widget().setStyleSheet(
            "background-color: rgba(37, 99, 235, 0.25); border-radius: 12px; padding: 10px;"
        )
        mid.addWidget(self.dash_due_area)
        mid.addWidget(self.dash_events_area)
        v.addLayout(mid)
        return w

    def refresh_dashboard(self):
        try:
            s = task_manager.summary()
            self.dash_tasks_lbl.setText(
                f"Tasks: {s['pending']} pending ({s['overdue']} overdue, {s['due_today']} today)"
            )
        except Exception as e:
            self.dash_tasks_lbl.setText(f"Tasks error: {e}")
        # due today
        container = self.dash_due_area.widget()
        self._clear_layout(container.layout())
        try:
            items = task_manager.due_today()
            if not items:
                container.layout().addWidget(QLabel("Nothing due today."))
            for t in items:
                container.layout().addWidget(QLabel(f"{t.title}  ({t.due_time or 'all day'})"))
        except Exception as e:
            container.layout().addWidget(QLabel(str(e)))
        # events
        container2 = self.dash_events_area.widget()
        self._clear_layout(container2.layout())
        try:
            events = calender.upcoming_events(days=7)
            self.dash_cal_lbl.setText(f"Calendar: {len(events)} upcoming")
            if not events:
                container2.layout().addWidget(QLabel("No upcoming events."))
            for e in events[:10]:
                container2.layout().addWidget(QLabel(f"{e['start']} — {e['summary']}"))
        except Exception as e:
            self.dash_cal_lbl.setText("Calendar: not configured")
            container2.layout().addWidget(QLabel(str(e)))
        # HA
        try:
            with ha.get_client() as c:
                running = c.check_api_running()
            self.dash_ha_lbl.setText(f"Home Assistant: {'connected' if running else 'down'}")
        except Exception:
            self.dash_ha_lbl.setText("Home Assistant: not configured")

    # ---------- Tasks ----------
    def _build_tasks(self):
        w = QWidget()
        v = QVBoxLayout(w)
        form = QHBoxLayout()
        self.task_title_entry = QLineEdit()
        self.task_title_entry.setPlaceholderText("Title")
        form.addWidget(self.task_title_entry)
        self.task_date_edit = QDateEdit()
        self.task_date_edit.setCalendarPopup(True)
        self.task_date_edit.setDate(QDate.currentDate())
        self.task_date_edit.setDisplayFormat("yyyy-MM-dd")
        form.addWidget(self.task_date_edit)
        self.task_time_entry = QLineEdit()
        self.task_time_entry.setPlaceholderText("Due time (HH:MM AM/PM)")
        form.addWidget(self.task_time_entry)
        self.task_priority_combo = QComboBox()
        self.task_priority_combo.addItems(["0", "1", "2", "3"])
        self.task_priority_combo.setCurrentText("0")
        form.addWidget(self.task_priority_combo)
        add_btn = QPushButton("Add Task")
        add_btn.clicked.connect(self.add_task)
        form.addWidget(add_btn)
        v.addLayout(form)

        self.task_desc_entry = QTextEdit()
        self.task_desc_entry.setPlaceholderText("Description (optional)")
        self.task_desc_entry.setFixedHeight(60)
        v.addWidget(self.task_desc_entry)

        btnrow = QHBoxLayout()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_tasks)
        btnrow.addWidget(refresh_btn)
        clear_btn = QPushButton("Clear Completed")
        clear_btn.clicked.connect(self.clear_completed)
        btnrow.addStretch()
        btnrow.addWidget(clear_btn)
        v.addLayout(btnrow)

        self.tasks_scroll = self._scroll_area()
        v.addWidget(self.tasks_scroll)
        return w

    def add_task(self):
        title = self.task_title_entry.text().strip()
        if not title:
            QMessageBox.warning(self, "Nova", "Title is required")
            return
        desc = self.task_desc_entry.toPlainText().strip()
        due_date = self.task_date_edit.date().toString("yyyy-MM-dd")
        task_manager.add(
            title=title,
            description=desc,
            due_date=due_date,
            due_time=self.task_time_entry.text().strip(),
            priority=self.task_priority_combo.currentText(),
        )
        self.task_title_entry.clear()
        self.task_time_entry.clear()
        self.task_desc_entry.clear()
        self.refresh_tasks()
        self.refresh_dashboard()

    def refresh_tasks(self):
        container = self.tasks_scroll.widget()
        self._clear_layout(container.layout())
        try:
            tasks = task_manager.list()
        except Exception as e:
            container.layout().addWidget(QLabel(str(e)))
            return
        if not tasks:
            container.layout().addWidget(QLabel("No tasks yet."))
            return
        for t in tasks:
            row = QFrame()
            row.setFrameShape(QFrame.StyledPanel)
            rl = QHBoxLayout(row)
            status_text = "\u2705" if t.status == "done" else "\u23F3"
            status_lbl = QLabel(status_text)
            status_lbl.setStyleSheet("font-size: 18px;")
            rl.addWidget(status_lbl)
            info = f"{t.title}"
            if t.description:
                info += f"\n{t.description}"
            info += f"\nDue: {t.due_date or '-'} {t.due_time or ''}  |  Priority: {t.priority}"
            info_lbl = QLabel(info)
            info_lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            rl.addWidget(info_lbl, 1)
            if t.status != "done":
                done_btn = QPushButton("Done")
                done_btn.clicked.connect(lambda checked, tid=t.id: self._complete_task(tid))
                rl.addWidget(done_btn)
            else:
                reopen_btn = QPushButton("Reopen")
                reopen_btn.clicked.connect(lambda checked, tid=t.id: self._reopen_task(tid))
                rl.addWidget(reopen_btn)
            del_btn = QPushButton("Delete")
            del_btn.clicked.connect(lambda checked, tid=t.id: self._delete_task(tid))
            rl.addWidget(del_btn)
            container.layout().addWidget(row)

    def _complete_task(self, tid):
        task_manager.complete(tid)
        self.refresh_tasks()
        self.refresh_dashboard()

    def _reopen_task(self, tid):
        task_manager.reopen(tid)
        self.refresh_tasks()
        self.refresh_dashboard()

    def _delete_task(self, tid):
        task_manager.delete(tid)
        self.refresh_tasks()
        self.refresh_dashboard()

    def clear_completed(self):
        n = task_manager.clear_completed()
        QMessageBox.information(self, "Nova", f"Cleared {n} completed tasks")
        self.refresh_tasks()
        self.refresh_dashboard()

    # ---------- Calendar ----------
    def _build_calendar(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("Upcoming events (next 7 days)"))
        top.addStretch()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_calendar)
        top.addWidget(refresh_btn)
        v.addLayout(top)
        self.cal_status = QLabel("")
        v.addWidget(self.cal_status)
        self.cal_scroll = self._scroll_area()
        v.addWidget(self.cal_scroll)
        return w

    def refresh_calendar(self):
        container = self.cal_scroll.widget()
        self._clear_layout(container.layout())
        try:
            events = calender.upcoming_events(days=7)
            self.cal_status.setText(f"{len(events)} events")
            self.cal_status.setStyleSheet("color: #22c55e;")
            if not events:
                container.layout().addWidget(QLabel("No events (or calendar not configured)."))
                return
            for e in events:
                container.layout().addWidget(
                    QLabel(f"{e['start']}  →  {e['end']}\n{e['summary']}  {('('+e['location']+')') if e.get('location') else ''}")
                )
        except Exception as e:
            self.cal_status.setText(str(e))
            self.cal_status.setStyleSheet("color: #ef4444;")
            container.layout().addWidget(QLabel(str(e)))

    # ---------- Home Assistant ----------
    def _build_ha(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.ha_status = QLabel("Home Assistant: -")
        self.ha_status.setStyleSheet("font-size: 16px; font-weight: bold;")
        top.addWidget(self.ha_status)
        top.addStretch()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_ha)
        top.addWidget(refresh_btn)
        v.addLayout(top)
        self.ha_config_box = QTextEdit()
        self.ha_config_box.setFixedHeight(90)
        v.addWidget(self.ha_config_box)
        self.ha_scroll = self._scroll_area()
        v.addWidget(self.ha_scroll)
        return w

    def refresh_ha(self):
        container = self.ha_scroll.widget()
        self._clear_layout(container.layout())
        try:
            with ha.get_client() as c:
                running = c.check_api_running()
            self.ha_status.setText(f"Home Assistant: {'connected' if running else 'down'}")
            self.ha_status.setStyleSheet("color: #22c55e;")
        except Exception as e:
            self.ha_status.setText(f"Home Assistant: {e}")
            self.ha_status.setStyleSheet("color: #ef4444;")
        try:
            cfg = ha.load_entities()
            self.ha_config_box.setPlainText(str(cfg))
        except Exception as e:
            self.ha_config_box.setPlainText(str(e))
        try:
            entities = ha.get_flat_entities()
            if not entities:
                container.layout().addWidget(QLabel("No entities (or not connected)."))
                return
            for eid, ent in list(entities.items())[:200]:
                row = QFrame()
                rl = QHBoxLayout(row)
                rl.addWidget(QLabel(f"{eid}  =  {getattr(ent, 'state', '-')}"))
                toggle_btn = QPushButton("Toggle")
                toggle_btn.clicked.connect(lambda checked, e=eid: self._toggle_ha(e))
                rl.addWidget(toggle_btn)
                container.layout().addWidget(row)
        except Exception as e:
            container.layout().addWidget(QLabel(str(e)))

    def _toggle_ha(self, eid):
        try:
            ha.toggle(eid)
        except Exception as e:
            QMessageBox.warning(self, "Nova", str(e))
        self.refresh_ha()

    # ---------- Classroom ----------
    def _build_classroom(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.classroom_status = QLabel("Classroom: idle")
        self.classroom_status.setStyleSheet("font-size: 16px; font-weight: bold;")
        top.addWidget(self.classroom_status)
        top.addStretch()
        run_btn = QPushButton("Run Scraper")
        run_btn.clicked.connect(self.run_classroom_scraper)
        top.addWidget(run_btn)
        refresh_btn = QPushButton("Refresh Feed")
        refresh_btn.clicked.connect(self.refresh_classroom)
        top.addWidget(refresh_btn)
        v.addLayout(top)
        self.classroom_scroll = self._scroll_area()
        v.addWidget(self.classroom_scroll)
        return w

    def run_classroom_scraper(self):
        from components import classroom

        if classroom is None:
            self.classroom_status.setText("Classroom module unavailable")
            self.classroom_status.setStyleSheet("color: #ef4444;")
            return
        self.classroom_status.setText("Classroom: running...")
        self.classroom_status.setStyleSheet("color: #f59e0b;")

        def work():
            classroom.scrape_classroom()

        def done(err):
            if err is None:
                self.classroom_status.setText("Classroom: done")
                self.classroom_status.setStyleSheet("color: #22c55e;")
            else:
                self.classroom_status.setText(f"Classroom error: {err}")
                self.classroom_status.setStyleSheet("color: #ef4444;")
            self.refresh_classroom()
            self.refresh_tasks()
            self.refresh_dashboard()

        worker = Worker(work)
        worker.finished.connect(done)
        worker.start()
        self._classroom_worker = worker

    def refresh_classroom(self):
        container = self.classroom_scroll.widget()
        self._clear_layout(container.layout())
        import json, os

        candidates = [
            os.path.join(os.getcwd(), "task_manager_feed.json"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "task_manager_feed.json"),
        ]
        data = None
        for p in candidates:
            if os.path.exists(p):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    break
                except Exception:
                    pass
        if not data:
            container.layout().addWidget(QLabel("No feed yet. Run scraper."))
            return
        container.layout().addWidget(QLabel(f"Last updated: {data.get('last_updated', '?')}"))
        assignments = data.get("assignments", [])
        if not assignments:
            container.layout().addWidget(QLabel("No assignments."))
            return
        for a in assignments:
            text = (
                f"{a.get('name', '?')}  —  {a.get('class', '?')}\n"
                f"  {a.get('dateType', '?')}: {a.get('month', '?')}/{a.get('day', '?')}/{a.get('year', '?')} "
                f"{a.get('hour', '?')}:{str(a.get('minute', '?')).zfill(2)} {a.get('period', '')}"
            )
            container.layout().addWidget(QLabel(text))

    # ---------- Settings ----------
    def _build_settings(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.settings = load_settings()

        # ESP32 port
        port_group = QFrame()
        port_group.setFrameShape(QFrame.StyledPanel)
        pl = QVBoxLayout(port_group)
        pl.addWidget(QLabel("ESP32 Serial Port"))
        port_row = QHBoxLayout()
        self.port_combo = QComboBox()
        port_row.addWidget(self.port_combo, 1)
        refresh_ports_btn = QPushButton("Refresh Ports")
        refresh_ports_btn.clicked.connect(self.refresh_ports)
        port_row.addWidget(refresh_ports_btn)
        pl.addLayout(port_row)
        self.port_status = QLabel("")
        pl.addWidget(self.port_status)
        v.addWidget(port_group)

        # GUI scale
        scale_group = QFrame()
        scale_group.setFrameShape(QFrame.StyledPanel)
        sl = QVBoxLayout(scale_group)
        sl.addWidget(QLabel("GUI Scale"))
        self.scale_combo = QComboBox()
        self.scale_combo.addItems(["0.8", "1.0", "1.25", "1.5", "2.0"])
        self.scale_combo.setCurrentText(str(self.settings.get("gui_scale", 1.0)))
        sl.addWidget(self.scale_combo)
        v.addWidget(scale_group)

        # Accent color
        accent_group = QFrame()
        accent_group.setFrameShape(QFrame.StyledPanel)
        al = QVBoxLayout(accent_group)
        al.addWidget(QLabel("Accent Color"))
        self.accent_combo = QComboBox()
        self.accent_combo.addItems(list(ACCENT_COLORS.keys()))
        self.accent_combo.setCurrentText(self.settings.get("accent", "Blue"))
        al.addWidget(self.accent_combo)
        v.addWidget(accent_group)

        # Classroom credentials
        classroom_group = QFrame()
        classroom_group.setFrameShape(QFrame.StyledPanel)
        cl = QVBoxLayout(classroom_group)
        cl.addWidget(QLabel("Google Classroom Credentials"))
        self.classroom_email_entry = QLineEdit()
        self.classroom_email_entry.setPlaceholderText("Classroom email")
        self.classroom_email_entry.setText(self.settings.get("classroom_email", ""))
        cl.addWidget(self.classroom_email_entry)
        self.classroom_password_entry = QLineEdit()
        self.classroom_password_entry.setPlaceholderText("Classroom password")
        self.classroom_password_entry.setEchoMode(QLineEdit.Password)
        cl.addWidget(self.classroom_password_entry)
        v.addWidget(classroom_group)

        save_btn = QPushButton("Save Settings")
        save_btn.clicked.connect(self.save_settings_ui)
        v.addWidget(save_btn)
        self.settings_status = QLabel("")
        v.addWidget(self.settings_status)

        v.addStretch()
        self.refresh_ports()
        # set current port
        idx = self.port_combo.findText(self.settings.get("esp_port", ""))
        if idx >= 0:
            self.port_combo.setCurrentIndex(idx)
        return w

    def refresh_ports(self):
        self.port_combo.clear()
        try:
            import serial.tools.list_ports

            ports = [p.device for p in serial.tools.list_ports.comports()]
        except Exception as e:
            ports = []
            self.port_status.setText(f"pyserial unavailable: {e}")
        if not ports:
            self.port_combo.addItem("(none)")
            self.port_status.setText("No serial ports found.")
        else:
            self.port_combo.addItems(ports)
            self.port_status.setText(f"{len(ports)} port(s) found.")

    def save_settings_ui(self):
        self.settings["esp_port"] = self.port_combo.currentText()
        try:
            self.settings["gui_scale"] = float(self.scale_combo.currentText())
        except ValueError:
            self.settings["gui_scale"] = 1.0
        self.settings["accent"] = self.accent_combo.currentText()
        email = self.classroom_email_entry.text().strip()
        password = self.classroom_password_entry.text()
        if email:
            self.settings["classroom_email"] = email
            try:
                import keyring

                keyring.set_password("component.classroom", email, password)
                self.settings_status.setText("Settings saved (classroom credentials stored).")
            except Exception as e:
                self.settings_status.setText(f"Settings saved, but keyring error: {e}")
        else:
            self.settings.pop("classroom_email", None)
            self.settings_status.setText("Settings saved.")
        save_settings(self.settings)
        self.settings_status.setText("Settings saved. Restart to fully apply scale.")
        self.settings_status.setStyleSheet("color: #22c55e;")
        # Apply accent immediately
        try:
            from PySide6.QtGui import QPalette, QColor

            app = QApplication.instance()
            palette = app.palette()
            palette.setColor(QPalette.Highlight, QColor(ACCENT_COLORS.get(self.settings["accent"], "#2563eb")))
            app.setPalette(palette)
        except Exception:
            pass

    def switch_page(self, index):
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.sidebar_buttons):
            btn.setChecked(i == index)

    # ---------- common ----------
    def refresh_all(self):
        self.refresh_dashboard()
        self.refresh_tasks()
        self.refresh_calendar()
        self.refresh_ha()
        self.refresh_classroom()

    def _scroll_area(self):
        area = QScrollArea()
        area.setWidgetResizable(True)
        container = QWidget()
        container.setLayout(QVBoxLayout())
        area.setWidget(container)
        return area

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()


def apply_settings_to_app(app, settings):
    from PySide6.QtGui import QPalette, QColor, QFont

    try:
        scale = float(settings.get("gui_scale", 1.0))
    except (TypeError, ValueError):
        scale = 1.0
    font = app.font()
    font.setPointSize(max(8, int(10 * scale)))
    app.setFont(font)
    accent = ACCENT_COLORS.get(settings.get("accent", "Blue"), "#2563eb")
    palette = app.palette()
    palette.setColor(QPalette.Highlight, QColor(accent))
    palette.setColor(QPalette.Link, QColor(accent))
    app.setPalette(palette)

    qss = f"""
    QMainWindow {{ background-color: #0b0f1c; }}
    #sidebar {{ background-color: #141a2b; border-right: 1px solid #28304a; }}
    #appTitle {{ color: #edf0f7; font-size: 22px; font-weight: bold; padding: 8px 4px; }}
    QPushButton#navButton {{ background: transparent; color: #9aa3bd; border: none; border-radius: 8px; padding: 10px 12px; text-align: left; font-size: 14px; }}
    QPushButton#navButton:hover {{ background: #1e2538; color: #edf0f7; }}
    QPushButton#navButton:checked {{ background: {accent}; color: #ffffff; }}
    QWidget {{ color: #edf0f7; }}
    QFrame {{ background-color: #1e293b; border: 1px solid #334155; border-radius: 12px; }}
    QLabel {{ background: transparent; border: none; }}
    QLineEdit, QTextEdit, QComboBox, QDateEdit, QAbstractSpinBox, QScrollArea {{ background-color: #1e2538; border: 1px solid #28304a; border-radius: 6px; padding: 6px; color: #edf0f7; }}
    QPushButton {{ background-color: {accent}; color: #ffffff; border: none; border-radius: 6px; padding: 8px 14px; font-weight: 600; }}
    QPushButton:hover {{ background-color: {accent}; opacity: 0.9; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollBar:vertical {{ background: #141a2b; width: 10px; border: none; }}
    QScrollBar::handle:vertical {{ background: #28304a; border-radius: 5px; min-height: 20px; }}
    QTabWidget::pane {{ border: none; }}
    """
    app.setStyleSheet(qss)


def main():
    import dbmgr

    try:
        dbmgr.createTables()
    except Exception as e:
        print("DB init error:", e)
    settings = load_settings()
    app = QApplication(sys.argv)
    apply_settings_to_app(app, settings)
    win = NovaWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
