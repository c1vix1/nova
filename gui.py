import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import customtkinter as ctk

from taskmgr.manager import manager as task_manager
from components import ha, calender, components_status

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class NovaApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Nova Server")
        self.geometry("1180x760")
        self.minsize(900, 600)

        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(fill="both", expand=True, padx=12, pady=12)

        self.tabview.add("Dashboard")
        self.tabview.add("Tasks")
        self.tabview.add("Calendar")
        self.tabview.add("Home Assistant")
        self.tabview.add("Classroom")

        self._build_dashboard(self.tabview.tab("Dashboard"))
        self._build_tasks(self.tabview.tab("Tasks"))
        self._build_calendar(self.tabview.tab("Calendar"))
        self._build_ha(self.tabview.tab("Home Assistant"))
        self._build_classroom(self.tabview.tab("Classroom"))

        self.refresh_all()

    # ---------- helpers ----------
    def _label(self, parent, text, size=14, bold=False, color=None):
        font = ctk.CTkFont(size=size, weight="bold" if bold else "normal")
        lbl = ctk.CTkLabel(parent, text=text, font=font, text_color=color)
        return lbl

    # ---------- Dashboard ----------
    def _build_dashboard(self, tab):
        frame = ctk.CTkFrame(tab)
        frame.pack(fill="both", expand=True, padx=8, pady=8)

        top = ctk.CTkFrame(frame)
        top.pack(fill="x", pady=(0, 10))
        self.dash_tasks_lbl = self._label(top, "Tasks: -", size=18, bold=True)
        self.dash_tasks_lbl.pack(side="left", padx=10)
        self.dash_cal_lbl = self._label(top, "Calendar: -", size=18, bold=True)
        self.dash_cal_lbl.pack(side="left", padx=10)
        self.dash_ha_lbl = self._label(top, "Home Assistant: -", size=18, bold=True)
        self.dash_ha_lbl.pack(side="left", padx=10)
        ctk.CTkButton(top, text="Refresh", command=self.refresh_all).pack(side="right", padx=10)

        self.dash_due_frame = ctk.CTkScrollableFrame(frame, label_text="Due Today")
        self.dash_due_frame.pack(fill="both", expand=True, side="left", padx=(0, 5))
        self.dash_events_frame = ctk.CTkScrollableFrame(frame, label_text="Upcoming Events")
        self.dash_events_frame.pack(fill="both", expand=True, side="right", padx=(5, 0))

    def refresh_dashboard(self):
        try:
            s = task_manager.summary()
            self.dash_tasks_lbl.configure(
                text=f"Tasks: {s['pending']} pending ({s['overdue']} overdue, {s['due_today']} today)"
            )
        except Exception as e:
            self.dash_tasks_lbl.configure(text=f"Tasks error: {e}")
        # due today
        for w in self.dash_due_frame.winfo_children():
            w.destroy()
        try:
            for t in task_manager.due_today():
                ctk.CTkLabel(self.dash_due_frame, text=f"{t.title}  ({t.due_time or 'all day'})").pack(anchor="w", pady=2)
            if not task_manager.due_today():
                ctk.CTkLabel(self.dash_due_frame, text="Nothing due today.").pack(anchor="w", pady=2)
        except Exception as e:
            ctk.CTkLabel(self.dash_due_frame, text=str(e)).pack(anchor="w", pady=2)
        # events
        for w in self.dash_events_frame.winfo_children():
            w.destroy()
        try:
            events = calender.upcoming_events(days=7)
            self.dash_cal_lbl.configure(text=f"Calendar: {len(events)} upcoming")
            for e in events[:10]:
                ctk.CTkLabel(self.dash_events_frame, text=f"{e['start']} — {e['summary']}").pack(anchor="w", pady=2)
            if not events:
                ctk.CTkLabel(self.dash_events_frame, text="No upcoming events.").pack(anchor="w", pady=2)
        except Exception as e:
            self.dash_cal_lbl.configure(text="Calendar: not configured")
            ctk.CTkLabel(self.dash_events_frame, text=str(e)).pack(anchor="w", pady=2)
        # HA
        try:
            with ha.get_client() as c:
                running = c.check_api_running()
            self.dash_ha_lbl.configure(text=f"Home Assistant: {'connected' if running else 'down'}")
        except Exception:
            self.dash_ha_lbl.configure(text="Home Assistant: not configured")

    # ---------- Tasks ----------
    def _build_tasks(self, tab):
        frame = ctk.CTkFrame(tab)
        frame.pack(fill="both", expand=True, padx=8, pady=8)

        form = ctk.CTkFrame(frame)
        form.pack(fill="x", pady=(0, 10))

        self.task_title_entry = ctk.CTkEntry(form, placeholder_text="Title", width=260)
        self.task_title_entry.grid(row=0, column=0, padx=5, pady=5)
        self.task_date_entry = ctk.CTkEntry(form, placeholder_text="Due date (YYYY-MM-DD)", width=170)
        self.task_date_entry.grid(row=0, column=1, padx=5, pady=5)
        self.task_time_entry = ctk.CTkEntry(form, placeholder_text="Due time (HH:MM)", width=150)
        self.task_time_entry.grid(row=0, column=2, padx=5, pady=5)
        self.task_priority_combo = ctk.CTkComboBox(form, values=["0", "1", "2"], width=90)
        self.task_priority_combo.set("0")
        self.task_priority_combo.grid(row=0, column=3, padx=5, pady=5)
        ctk.CTkButton(form, text="Add Task", command=self.add_task).grid(row=0, column=4, padx=5, pady=5)

        self.task_desc_entry = ctk.CTkTextbox(form, height=50, width=900)
        self.task_desc_entry.grid(row=1, column=0, columnspan=5, padx=5, pady=5, sticky="ew")

        btnrow = ctk.CTkFrame(frame)
        btnrow.pack(fill="x", pady=(0, 5))
        ctk.CTkButton(btnrow, text="Refresh", command=self.refresh_tasks).pack(side="left", padx=5)
        ctk.CTkButton(btnrow, text="Clear Completed", command=self.clear_completed, fg_color="#dc2626").pack(side="right", padx=5)

        self.tasks_scroll = ctk.CTkScrollableFrame(frame, label_text="Task List")
        self.tasks_scroll.pack(fill="both", expand=True)

    def add_task(self):
        title = self.task_title_entry.get().strip()
        if not title:
            self._popup("Title is required")
            return
        desc = self.task_desc_entry.get("1.0", "end").strip()
        task_manager.add(
            title=title,
            description=desc,
            due_date=self.task_date_entry.get().strip(),
            due_time=self.task_time_entry.get().strip(),
            priority=self.task_priority_combo.get(),
        )
        self.task_title_entry.delete(0, "end")
        self.task_date_entry.delete(0, "end")
        self.task_time_entry.delete(0, "end")
        self.task_desc_entry.delete("1.0", "end")
        self.refresh_tasks()
        self.refresh_dashboard()

    def refresh_tasks(self):
        for w in self.tasks_scroll.winfo_children():
            w.destroy()
        try:
            tasks = task_manager.list()
        except Exception as e:
            ctk.CTkLabel(self.tasks_scroll, text=str(e)).pack(anchor="w")
            return
        if not tasks:
            ctk.CTkLabel(self.tasks_scroll, text="No tasks yet.").pack(anchor="w", pady=5)
            return
        for t in tasks:
            row = ctk.CTkFrame(self.tasks_scroll)
            row.pack(fill="x", pady=4, padx=4)
            status_text = "DONE" if t.status == "done" else "PENDING"
            status_color = "#22c55e" if t.status == "done" else "#f59e0b"
            ctk.CTkLabel(row, text=status_text, text_color=status_color, width=90).pack(side="left", padx=5)
            info = f"{t.title}"
            if t.description:
                info += f"\n{t.description}"
            info += f"\nDue: {t.due_date or '-'} {t.due_time or ''}  |  Priority: {t.priority}"
            ctk.CTkLabel(row, text=info, justify="left").pack(side="left", padx=5, fill="x", expand=True)
            if t.status != "done":
                ctk.CTkButton(row, text="Done", width=70, command=lambda tid=t.id: self._complete_task(tid)).pack(side="right", padx=3)
            else:
                ctk.CTkButton(row, text="Reopen", width=70, command=lambda tid=t.id: self._reopen_task(tid)).pack(side="right", padx=3)
            ctk.CTkButton(row, text="Delete", width=70, fg_color="#dc2626", command=lambda tid=t.id: self._delete_task(tid)).pack(side="right", padx=3)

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
        self._popup(f"Cleared {n} completed tasks")
        self.refresh_tasks()
        self.refresh_dashboard()

    # ---------- Calendar ----------
    def _build_calendar(self, tab):
        frame = ctk.CTkFrame(tab)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        top = ctk.CTkFrame(frame)
        top.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(top, text="Upcoming events (next 7 days)", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left", padx=5)
        ctk.CTkButton(top, text="Refresh", command=self.refresh_calendar).pack(side="right", padx=5)
        self.cal_status = ctk.CTkLabel(frame, text="")
        self.cal_status.pack(anchor="w", padx=5)
        self.cal_scroll = ctk.CTkScrollableFrame(frame, label_text="Events")
        self.cal_scroll.pack(fill="both", expand=True)

    def refresh_calendar(self):
        for w in self.cal_scroll.winfo_children():
            w.destroy()
        try:
            events = calender.upcoming_events(days=7)
            self.cal_status.configure(text=f"{len(events)} events", text_color="#22c55e")
            if not events:
                ctk.CTkLabel(self.cal_scroll, text="No events (or calendar not configured).").pack(anchor="w", pady=5)
                return
            for e in events:
                ctk.CTkLabel(self.cal_scroll, text=f"{e['start']}  →  {e['end']}\n{e['summary']}  {('('+e['location']+')') if e.get('location') else ''}", justify="left").pack(anchor="w", pady=6)
        except Exception as e:
            self.cal_status.configure(text=str(e), text_color="#ef4444")
            ctk.CTkLabel(self.cal_scroll, text=str(e)).pack(anchor="w", pady=5)

    # ---------- Home Assistant ----------
    def _build_ha(self, tab):
        frame = ctk.CTkFrame(tab)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        top = ctk.CTkFrame(frame)
        top.pack(fill="x", pady=(0, 8))
        self.ha_status = ctk.CTkLabel(top, text="Home Assistant: -", font=ctk.CTkFont(size=16, weight="bold"))
        self.ha_status.pack(side="left", padx=5)
        ctk.CTkButton(top, text="Refresh", command=self.refresh_ha).pack(side="right", padx=5)
        self.ha_config_box = ctk.CTkTextbox(frame, height=80)
        self.ha_config_box.pack(fill="x", pady=(0, 8))
        self.ha_scroll = ctk.CTkScrollableFrame(frame, label_text="Entities")
        self.ha_scroll.pack(fill="both", expand=True)

    def refresh_ha(self):
        for w in self.ha_scroll.winfo_children():
            w.destroy()
        try:
            with ha.get_client() as c:
                running = c.check_api_running()
            self.ha_status.configure(text=f"Home Assistant: {'connected' if running else 'down'}", text_color="#22c55e")
        except Exception as e:
            self.ha_status.configure(text=f"Home Assistant: {e}", text_color="#ef4444")
        try:
            cfg = ha.load_entities()
            self.ha_config_box.delete("1.0", "end")
            self.ha_config_box.insert("1.0", str(cfg))
        except Exception as e:
            self.ha_config_box.delete("1.0", "end")
            self.ha_config_box.insert("1.0", str(e))
        try:
            entities = ha.get_flat_entities()
            if not entities:
                ctk.CTkLabel(self.ha_scroll, text="No entities (or not connected).").pack(anchor="w", pady=5)
                return
            for eid, ent in list(entities.items())[:200]:
                row = ctk.CTkFrame(self.ha_scroll)
                row.pack(fill="x", pady=2, padx=2)
                ctk.CTkLabel(row, text=f"{eid}  =  {getattr(ent, 'state', '-')}", justify="left").pack(side="left", padx=5, fill="x", expand=True)
                ctk.CTkButton(row, text="Toggle", width=80, command=lambda e=eid: self._toggle_ha(e)).pack(side="right", padx=3)
        except Exception as e:
            ctk.CTkLabel(self.ha_scroll, text=str(e)).pack(anchor="w", pady=5)

    def _toggle_ha(self, eid):
        try:
            ha.toggle(eid)
        except Exception as e:
            self._popup(str(e))
        self.refresh_ha()

    # ---------- Classroom ----------
    def _build_classroom(self, tab):
        frame = ctk.CTkFrame(tab)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        top = ctk.CTkFrame(frame)
        top.pack(fill="x", pady=(0, 8))
        self.classroom_status = ctk.CTkLabel(top, text="Classroom: idle", font=ctk.CTkFont(size=16, weight="bold"))
        self.classroom_status.pack(side="left", padx=5)
        ctk.CTkButton(top, text="Run Scraper", command=self.run_classroom_scraper).pack(side="right", padx=5)
        ctk.CTkButton(top, text="Refresh Feed", command=self.refresh_classroom).pack(side="right", padx=5)
        self.classroom_scroll = ctk.CTkScrollableFrame(frame, label_text="Assignments Feed")
        self.classroom_scroll.pack(fill="both", expand=True)

    def run_classroom_scraper(self):
        from components import classroom

        if classroom is None:
            self.classroom_status.configure(text="Classroom module unavailable", text_color="#ef4444")
            return
        self.classroom_status.configure(text="Classroom: running...", text_color="#f59e0b")

        def worker():
            try:
                classroom.scrape_classroom()
                self.after(0, lambda: self.classroom_status.configure(text="Classroom: done", text_color="#22c55e"))
            except Exception as e:
                self.after(0, lambda: self.classroom_status.configure(text=f"Classroom error: {e}", text_color="#ef4444"))
            self.after(0, self.refresh_classroom)

        threading.Thread(target=worker, daemon=True).start()

    def refresh_classroom(self):
        for w in self.classroom_scroll.winfo_children():
            w.destroy()
        import json, os

        feed_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "task_manager_feed.json")
        # Actually feed is in cwd; components writes relative. Try a few locations.
        candidates = [
            os.path.join(os.getcwd(), "task_manager_feed.json"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "task_manager_feed.json"),
            feed_path,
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
            ctk.CTkLabel(self.classroom_scroll, text="No feed yet. Run scraper.").pack(anchor="w", pady=5)
            return
        ctk.CTkLabel(self.classroom_scroll, text=f"Last updated: {data.get('last_updated','?')}").pack(anchor="w", pady=5)
        assignments = data.get("assignments", [])
        if not assignments:
            ctk.CTkLabel(self.classroom_scroll, text="No assignments.").pack(anchor="w", pady=5)
            return
        for a in assignments:
            text = f"[{a.get('type','?')}] {a.get('name','?')}  —  {a.get('class','?')}\n  {a.get('dateType','?')}: {a.get('month','?')}/{a.get('day','?')}/{a.get('year','?')} {a.get('hour','?')}:{str(a.get('minute','?')).zfill(2)} {a.get('period','')}"
            ctk.CTkLabel(self.classroom_scroll, text=text, justify="left").pack(anchor="w", pady=6)

    # ---------- common ----------
    def refresh_all(self):
        self.refresh_dashboard()
        self.refresh_tasks()
        self.refresh_calendar()
        self.refresh_ha()
        self.refresh_classroom()

    def _popup(self, msg):
        try:
            from tkinter import messagebox
            messagebox.showinfo("Nova", msg)
        except Exception:
            print(msg)


def main():
    dbmgr_import = None
    try:
        import dbmgr
        dbmgr.createTables()
    except Exception as e:
        print("DB init error:", e)
    app = NovaApp()
    app.mainloop()


if __name__ == "__main__":
    import dbmgr
    try:
        dbmgr.createTables()
    except Exception as e:
        print("DB init error:", e)
    NovaApp().mainloop()
