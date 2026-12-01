import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dbmgr
from taskmgr.task import Task

dbmgr.createTables()


def _con():
    con, cur = dbmgr.connection()
    return con, cur


def add_task(task: Task) -> Task:
    con, cur = _con()
    cur.execute(
        """INSERT INTO tasks (title, description, due_date, due_time, priority, status, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            task.title,
            task.description,
            task.due_date,
            task.due_time,
            task.priority,
            task.status,
            task.created_at,
        ),
    )
    con.commit()
    task.id = cur.lastrowid
    return task


def get_task(task_id: int):
    con, cur = _con()
    cur.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
    row = cur.fetchone()
    return Task.from_row(row)


def get_tasks(status=None, limit=None):
    con, cur = _con()
    if status:
        cur.execute(
            "SELECT * FROM tasks WHERE status = ? ORDER BY due_date, due_time, id",
            (status,),
        )
    else:
        cur.execute("SELECT * FROM tasks ORDER BY due_date, due_time, id")
    rows = cur.fetchall()
    tasks = [Task.from_row(r) for r in rows]
    if limit is not None:
        tasks = tasks[:limit]
    return tasks


def update_task(task: Task) -> bool:
    if task.id is None:
        return False
    con, cur = _con()
    cur.execute(
        """UPDATE tasks SET title=?, description=?, due_date=?, due_time=?, priority=?, status=?
           WHERE id=?""",
        (
            task.title,
            task.description,
            task.due_date,
            task.due_time,
            task.priority,
            task.status,
            task.id,
        ),
    )
    con.commit()
    return cur.rowcount > 0


def delete_task(task_id: int) -> bool:
    con, cur = _con()
    cur.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    con.commit()
    return cur.rowcount > 0


def set_status(task_id: int, status: str) -> bool:
    con, cur = _con()
    cur.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))
    con.commit()
    return cur.rowcount > 0


def clear_done():
    con, cur = _con()
    cur.execute("DELETE FROM tasks WHERE status = 'done'")
    con.commit()
    return cur.rowcount
