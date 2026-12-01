import datetime

from taskmgr.storage import (
    add_task,
    get_task,
    get_tasks,
    update_task,
    delete_task,
    set_status,
    clear_done,
)
from taskmgr.task import Task


class TaskManager:
    def __init__(self):
        pass

    def add(self, title, description="", due_date="", due_time="", priority=0) -> Task:
        task = Task(
            title=title,
            description=description,
            due_date=due_date,
            due_time=due_time,
            priority=int(priority or 0),
        )
        return add_task(task)

    def list(self, status=None):
        return get_tasks(status=status)

    def get(self, task_id):
        return get_task(task_id)

    def update(self, task):
        return update_task(task)

    def delete(self, task_id):
        return delete_task(task_id)

    def complete(self, task_id):
        return set_status(task_id, "done")

    def reopen(self, task_id):
        return set_status(task_id, "pending")

    def clear_completed(self):
        return clear_done()

    def due_today(self):
        today = datetime.date.today().isoformat()
        return [t for t in get_tasks(status="pending") if t.due_date == today]

    def overdue(self):
        today = datetime.date.today().isoformat()
        out = []
        for t in get_tasks(status="pending"):
            if t.due_date and t.due_date < today:
                out.append(t)
        return out

    def summary(self):
        all_tasks = get_tasks()
        pending = [t for t in all_tasks if t.status != "done"]
        done = [t for t in all_tasks if t.status == "done"]
        return {
            "total": len(all_tasks),
            "pending": len(pending),
            "done": len(done),
            "overdue": len(self.overdue()),
            "due_today": len(self.due_today()),
        }


# Convenience singleton
manager = TaskManager()
