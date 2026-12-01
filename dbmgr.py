import os
import sqlite3
import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.db")


def connection():
    global con, cur
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    return con, cur


def createTables():
    connection()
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
    con.commit()
    return True


def close():
    global con
    try:
        con.close()
    except Exception:
        pass


if __name__ == "__main__":
    createTables()
    print("Database tables created at", DB_PATH)
