import os
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from dotenv import load_dotenv
import niquests

load_dotenv()

API_KEY = os.getenv("CALENDER_API_KEY")
CALENDAR_ID = os.getenv("CALENDER_ID", "primary")
BASE_URL = "https://www.googleapis.com/calendar/v3"


def _require_key():
    if not API_KEY:
        raise RuntimeError("CALENDER_API_KEY is not set in .env")


def fetch_events(calendar_id=None, time_min=None, time_max=None, max_results=25, query=None):
    _require_key()
    cid = calendar_id or CALENDAR_ID
    if time_min is None:
        time_min = datetime.now(timezone.utc).isoformat()

    params = {
        "key": API_KEY,
        "maxResults": max_results,
        "singleEvents": "true",
        "orderBy": "startTime",
        "timeMin": time_min,
    }
    if time_max:
        params["timeMax"] = time_max
    if query:
        params["q"] = query

    url = f"{BASE_URL}/calendars/{quote(str(cid), safe='')}/events"
    resp = niquests.get(url, params=params, timeout=20)
    resp.raise_for_status()
    data = resp.json()

    events = []
    for item in data.get("items", []):
        start = item.get("start", {}) or {}
        end = item.get("end", {}) or {}
        events.append(
            {
                "id": item.get("id"),
                "summary": item.get("summary", "(No title)"),
                "description": item.get("description", ""),
                "location": item.get("location", ""),
                "start": start.get("dateTime") or start.get("date"),
                "end": end.get("dateTime") or end.get("date"),
                "html_link": item.get("htmlLink"),
            }
        )
    return events


def today_events(calendar_id=None, max_results=25):
    now = datetime.now().astimezone()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return fetch_events(
        calendar_id=calendar_id,
        time_min=start.astimezone(timezone.utc).isoformat(),
        time_max=end.astimezone(timezone.utc).isoformat(),
        max_results=max_results,
    )


def upcoming_events(days=7, calendar_id=None, max_results=50):
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days)
    return fetch_events(
        calendar_id=calendar_id,
        time_min=now.isoformat(),
        time_max=end.isoformat(),
        max_results=max_results,
    )


def save_events(events):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import dbmgr

    dbmgr.createTables()
    con, cur = dbmgr.connection()
    for e in events:
        cur.execute(
            """INSERT OR REPLACE INTO calendar (id, summary, start, end, location, description)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                e.get("id"),
                e.get("summary"),
                e.get("start"),
                e.get("end"),
                e.get("location"),
                e.get("description"),
            ),
        )
    con.commit()
    return len(events)


if __name__ == "__main__":
    try:
        evs = upcoming_events(days=7)
        print(f"Fetched {len(evs)} events")
        for e in evs[:5]:
            print(e["start"], e["summary"])
    except Exception as e:
        print("Calendar error:", e)
