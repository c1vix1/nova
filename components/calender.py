import json
import os
import sys
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CREDENTIALS_FILE = os.path.join(BASE_DIR, "credentials.json")
TOKEN_FILE = os.path.join(BASE_DIR, "token.json")
API_KEY = os.getenv("CALENDER_API_KEY")
CALENDAR_ID = os.getenv("CALENDER_ID", "primary")
SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]


def _has_credentials_file():
    return os.path.exists(CREDENTIALS_FILE) and os.path.getsize(CREDENTIALS_FILE) > 0


def _load_oauth_credentials():
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
    except Exception:
        return None

    creds = None
    if os.path.exists(TOKEN_FILE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        except Exception:
            creds = None

    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            with open(TOKEN_FILE, "w", encoding="utf-8") as f:
                f.write(creds.to_json())
            return creds
        except Exception:
            creds = None

    if not _has_credentials_file():
        return None

    try:
        with open(CREDENTIALS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None

    # Service account
    if isinstance(data, dict) and data.get("type") == "service_account":
        try:
            from google.oauth2 import service_account

            return service_account.Credentials.from_service_account_file(
                CREDENTIALS_FILE, scopes=SCOPES
            )
        except Exception:
            return None

    # OAuth client secrets
    try:
        flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
        creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        return creds
    except Exception:
        return None


def _get_service():
    creds = _load_oauth_credentials()
    if creds is not None:
        try:
            from googleapiclient.discovery import build

            return build("calendar", "v3", credentials=creds)
        except Exception:
            pass
    return None


def fetch_events(calendar_id=None, time_min=None, time_max=None, max_results=25, query=None):
    cid = calendar_id or CALENDAR_ID
    service = _get_service()
    if service is not None:
        if time_min is None:
            time_min = datetime.now(timezone.utc).isoformat()
        kwargs = {
            "calendarId": cid,
            "timeMin": time_min,
            "maxResults": max_results,
            "singleEvents": True,
            "orderBy": "startTime",
        }
        if time_max:
            kwargs["timeMax"] = time_max
        if query:
            kwargs["q"] = query
        result = service.events().list(**kwargs).execute()
        events = []
        for item in result.get("items", []):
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

    # Fallback: API key via REST
    if API_KEY:
        import niquests
        from urllib.parse import quote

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
        url = f"https://www.googleapis.com/calendar/v3/calendars/{quote(str(cid), safe='')}/events"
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

    raise RuntimeError(
        "Google Calendar not configured: add credentials.json (OAuth) or set CALENDER_API_KEY in .env"
    )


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
