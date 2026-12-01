import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, render_template, request, redirect, url_for, flash

from taskmgr.manager import manager as task_manager
from components import ha, calender, components_status

app = Flask(__name__, template_folder=os.path.join(os.path.dirname(__file__), "templates"))
app.secret_key = os.getenv("FLASK_SECRET", "nova-dev-secret")


@app.route("/")
def index():
    summary = task_manager.summary()
    due_today = task_manager.due_today()
    events = []
    ha_ok = "unknown"
    try:
        events = calender.upcoming_events(days=7)
    except Exception:
        events = []
    try:
        with ha.get_client() as c:
            ha_ok = "connected" if c.check_api_running() else "down"
    except Exception:
        ha_ok = "not configured"
    return render_template("index.html", summary=summary, due_today=due_today, events=events, ha_ok=ha_ok)


@app.route("/tasks")
def tasks():
    all_tasks = task_manager.list()
    return render_template("tasks.html", tasks=all_tasks)


@app.route("/tasks/add", methods=["POST"])
def tasks_add():
    title = request.form.get("title", "").strip()
    if not title:
        flash("Title is required", "danger")
        return redirect(url_for("tasks"))
    task_manager.add(
        title=title,
        description=request.form.get("description", "").strip(),
        due_date=request.form.get("due_date", "").strip(),
        due_time=request.form.get("due_time", "").strip(),
        priority=request.form.get("priority", "0"),
    )
    flash("Task added", "success")
    return redirect(url_for("tasks"))


@app.route("/tasks/<int:task_id>/done", methods=["POST"])
def task_done(task_id):
    task_manager.complete(task_id)
    return redirect(url_for("tasks"))


@app.route("/tasks/<int:task_id>/reopen", methods=["POST"])
def task_reopen(task_id):
    task_manager.reopen(task_id)
    return redirect(url_for("tasks"))


@app.route("/tasks/<int:task_id>/delete", methods=["POST"])
def task_delete(task_id):
    task_manager.delete(task_id)
    flash("Task deleted", "info")
    return redirect(url_for("tasks"))


@app.route("/tasks/clear", methods=["POST"])
def tasks_clear():
    n = task_manager.clear_completed()
    flash(f"Cleared {n} completed tasks", "info")
    return redirect(url_for("tasks"))


@app.route("/calendar")
def calendar():
    events = []
    error = None
    try:
        events = calender.upcoming_events(days=7)
    except Exception as e:
        error = str(e)
    return render_template("calendar.html", events=events, error=error)


@app.route("/homeassistant")
def homeassistant():
    entities = {}
    error = None
    try:
        entities = ha.get_flat_entities()
    except Exception as e:
        error = str(e)
    return render_template(
        "ha.html",
        entities=entities,
        entities_config=ha.load_entities(),
        error=error,
    )


@app.route("/homeassistant/toggle", methods=["POST"])
def ha_toggle():
    eid = request.form.get("entity_id")
    if eid:
        try:
            ha.toggle(eid)
            flash(f"Toggled {eid}", "success")
        except Exception as e:
            flash(str(e), "danger")
    return redirect(url_for("homeassistant"))


@app.route("/status")
def status():
    return components_status()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=True)
