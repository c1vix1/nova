import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.db")


def connection():
    global con, cur
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    return con, cur


def createTables():
    con, cur = connection()
    try:
        cur.execute(
            """CREATE TABLE IF NOT EXISTS calendar (
                id TEXT PRIMARY KEY,
                summary TEXT,
                start TEXT,
                end TEXT,
                location TEXT,
                description TEXT
            )"""
        )
        cur.execute(
            """CREATE TABLE IF NOT EXISTS assignments (
                id TEXT PRIMARY KEY,
                title TEXT,
                class_name TEXT,
                due_date TEXT,
                due_time TEXT,
                type TEXT,
                raw TEXT
            )"""
        )
        cur.execute(
            """CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT,
                due_date TEXT,
                due_time TEXT,
                priority INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',
                created_at TEXT
            )"""
        )
        cur.execute(
            """CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            )"""
        )
        con.commit()
        return True
    finally:
        con.close()


def replace_assignments(assignments, updated_at=None):
    """Replace the stored Classroom assignments in one transaction.

    ``assignments`` is a list of dicts with ``id``, ``title``, ``class_name``,
    ``due_date``, ``due_time``, ``type`` and ``raw`` keys.
    """
    createTables()
    con, cur = connection()
    try:
        cur.execute("DELETE FROM assignments")
        for item in assignments or []:
            cur.execute(
                """INSERT OR REPLACE INTO assignments
                   (id, title, class_name, due_date, due_time, type, raw)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    item.get("id"),
                    item.get("title"),
                    item.get("class_name"),
                    item.get("due_date"),
                    item.get("due_time"),
                    item.get("type"),
                    item.get("raw"),
                ),
            )
        if updated_at is not None:
            cur.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                ("classroom_last_updated", str(updated_at)),
            )
        con.commit()
        return len(assignments or [])
    finally:
        con.close()


def get_assignments():
    """Return the stored Classroom assignments as a list of dicts."""
    con, cur = connection()
    try:
        cur.execute(
            """SELECT id, title, class_name, due_date, due_time, type, raw
               FROM assignments
               ORDER BY due_date, due_time, title"""
        )
        return [dict(row) for row in cur.fetchall()]
    except sqlite3.OperationalError:
        # Database not initialised yet.
        return []
    finally:
        con.close()


def get_meta(key, default=None):
    con, cur = connection()
    try:
        cur.execute("SELECT value FROM meta WHERE key = ?", (key,))
        row = cur.fetchone()
        return row["value"] if row else default
    except sqlite3.OperationalError:
        return default
    finally:
        con.close()


def set_meta(key, value):
    createTables()
    con, cur = connection()
    try:
        cur.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (str(key), str(value)),
        )
        con.commit()
        return True
    finally:
        con.close()


def close():
    global con
    try:
        con.close()
    except Exception:
        pass


if __name__ == "__main__":
    createTables()
    print("Database tables created at", DB_PATH)
