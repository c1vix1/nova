import json
import os
import re
import sys
import threading
import time
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright
import keyring
import re
import datetime as dt

load_dotenv()

# Configuration constants
FEED_FILE = "task_manager_feed.json"
USER_DATA_DIR = "./.playwright_profile" 

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_classroom_credentials():
    email = None
    password = None
    # settings.json (preferred)
    try:
        with open(os.path.join(BASE_DIR, "settings.json"), "r", encoding="utf-8") as f:
            s = json.load(f)
        email = s.get("classroom_email")
    except Exception:
        pass
    # .env fallback
    if not email:
        email = os.getenv("CLASSROOM_EMAIL")
    # keyring: try username=email, then legacy "email"
    try:
        if email:
            password = keyring.get_password("component.classroom", email)
        if not password:
            password = keyring.get_password("component.classroom", "email")
    except Exception:
        password = None
    return email, password


STUDENT_EMAIL, STUDENT_PASSWORD = _load_classroom_credentials()

# Load json files
with open("./components/classes.json", "r", encoding="utf-8") as file:
    classList = json.load(file)
classes = classList["classes"]


file_lock = threading.Lock()

def write(data_dict):
  with file_lock:
    try:
      with open(FEED_FILE, "w", encoding="utf-8") as f:
        json.dump(data_dict, f, indent=4)
      print(f"[Nova Classroom] Successfully updated {FEED_FILE}")
    except Exception as e:
      print(f"[Nova Classroom] Error writing to JSON feed: {e}")


def parse(raw):
  tasks = []
  print("Check 1")
  print(raw)
  print("Check 1 Finsh")
  # Checkers/ Keywords
  months = ["jan","feb","mar","may","apr","jun","july","aug","sep","oct","nov","dec"]
  exclusionKeywords=["Due","Posted"]
  dayKeywords = ["today","tomorrow"]
  weekDays = ["sunday","monday","tuesday","wednesday","thursday","friday","saturday"]
  dateall = ["sunday","monday","tuesday","wednesday","thursday","friday","saturday","today","tomorrow"]
  # Get today's date
  today=dt.date.today()
  today=str(today)
  todayYear,todayMonth,todayDay = today.split("-")
  todayYear = int(todayYear)
  todayMonth = int(todayMonth)
  todayDay = int(todayDay)
  # Start loop for each item
  for i in range(len(raw)):
    taskRaw=raw[i]
    type = taskRaw["type"]
    infobar = taskRaw["raw_text"]
    task = {"name":"NONPROCESS","class":"ERROR","dateType":"ERROR","year":1101,"month":10,"day":1,"hour":11,"minute":59,"period":"pm"}
    infobar = re.sub(r"\\(?:[nrtbfv\\'\"0]|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4})","",infobar)
    infobar = re.sub(r"\n", "", infobar)
    if not taskRaw:
      tasks = [{"name":"Nothing Today","class":"SYSTEM","dateType":"posted","year":todayYear,"month":todayMonth,"day":todayDay,"hour":11,"minute":59,"period":"pm"}]
      return tasks
    infobar = infobar.lstrip(type)
    for e in classes:
      match = re.findall(e,infobar)
      if match:
        classAssigned = match[0]
        infobar = re.sub(classAssigned,"",infobar)
        break
    print(f"Class Assigned: {classAssigned}")
    for t in exclusionKeywords:
      match = re.search(t,infobar)
      if match:
        # print(f"Found Keyword: {match}")
        break
    print(infobar)
    if match:
      datetype = infobar[match.span()[0]:match.span()[1]].lower()
      dates=infobar[match.span()[1]+1:].lower()
      dateStrip = infobar[match.span()[0]:]
      infobar = re.sub(dateStrip,"",infobar)
      # print("Seperation: "+dates)
    else:
      # print(f"No keyword Found {match}")
      for t in dateall:
        match = list(re.finditer(t,infobar.lower()))
        if len(match) > 0:
          break
      try:
        datetype = infobar[match[0].span()[0]:match[0].span()[1]].lower()
        dates=infobar[match[0].span()[0]:match[1].span()[0]].lower()
        infobar = infobar[:match[0].span()[0]]
      except IndexError:
        datetype = infobar[match[0].span()[0]:match[0].span()[1]].lower()
        dates=infobar[match[0].span()[0]:].lower()
        infobar = infobar[:match[0].span()[0]]
      print("Seperation: "+dates)
    for l in dateall:
      match = re.findall(l,dates)
      if match:
        key = match[0]
        dates = re.sub(key,"",dates)
        break
    # print("keydates "+key)
    if key == "today":
      # print("Key: "+key)
      dateVar = dt.date(todayYear, todayMonth, todayDay)
      day = todayDay
      month = todayMonth
      year = todayYear
      weekday = dateVar.strftime("%A")
      dates = re.sub(r",","",dates)
      dates = re.sub(r" ","",dates)
      times = re.search(r"\b(1[0-2]|0?[1-9]):([0-5]\d)\s?([aApP][mM])\b",dates)
      hour, minute, period = times.groups()
    elif key == "tomorrow":
      # print("Key: "+key)
      dateVar = dt.date(todayYear, todayMonth, todayDay)
      dateVarTo = dateVar + dt.timedelta(days=1)
      day = dateVarTo.day
      month = dateVarTo.month
      year = dateVarTo.year
      weekday = dateVar.strftime("%A")
      dates = re.sub(r",","",dates)
      dates = re.sub(r" ","",dates)
      times = re.search(r"\b(1[0-2]|0?[1-9]):([0-5]\d)\s?([aApP][mM])\b",dates)
      hour, minute, period = times.groups()
      hour = int(hour)
      minute = int(minute)
    else:
      print("Key: "+key)
      # Set Weekday
      weekday = key
      # print("Weekday: "+weekday)
      # Set Month
      for e in range(len(months)):
        matcher = months[e]
        match = re.findall(matcher,dates)
        if match:
          month = int(e+1)
          monthStr = str(match[0])
          dates = re.sub(monthStr,"",dates)
          break 
      # print(f"month: {month}")
      # Set day
      dates = re.sub(r" ","",dates)
      match = re.findall(r",\s*(\d+)",dates)
      day = match[0]
      # print("day: "+day)
      # Clean up leftovers
      dates = re.sub(day,"",dates)
      dates = re.sub(r",","",dates)
      dates = re.sub(r" ","",dates)
      print("Cleaned "+dates)
      # Set year
      if dates == "":
        year = todayYear
      else:
        year = dates
      # print(f"year {year}")
    if datetype.lower() != "posted":
      datetype = "due"
    hour = 11
    minute = 59
    period = "pm"

    task["type"] = type
    task["class"] = classAssigned
    task["name"] = infobar
    task["dateType"] = datetype
    task["day"] = day
    task["month"] = month
    task["year"] = year
    task["hour"] = hour
    task["minute"] = minute
    task["period"] = period
    tasks.append(task)
  print("-----------------Check 2 ---------------------")
  print(tasks)
  print("------------- Check 2 Finsh ------------------")
  return tasks


def scrape_classroom():
  global STUDENT_EMAIL, STUDENT_PASSWORD
  STUDENT_EMAIL, STUDENT_PASSWORD = _load_classroom_credentials()
  if not STUDENT_EMAIL or not STUDENT_PASSWORD:
    raise ValueError(
        "[Classroom Component] CRITICAL ERROR: Classroom email/password not configured. "
        "Set them in the Settings tab."
    )
  print("[Nova Classroom] Starting browser for Austin ISD Classroom...")
  p = sync_playwright().start()
  try:
    context = p.chromium.launch_persistent_context(
        user_data_dir=USER_DATA_DIR,
        headless=True,  # Keep False so you can monitor the login flow
        args=["--disable-blink-features=AutomationControlled"],
    )
  except Exception as e:
    print(
        "[Nova Classroom] Error launching browser. Make sure all other Chrome"
        f" instances using profile {USER_DATA_DIR} are closed: {e}"
    )
    p.stop()
    return

  page = context.new_page()

  try:
    # Navigate directly to the Google Classroom assignments page
    page.goto("https://classroom.google.com/a/not-turned-in/all", timeout=60000)
    print(
        "[Nova Classroom] Navigated to Classroom. Checking authentication"
        " status..."
    )

    # Intelligent loop to handle Google, RapidIdentity, and verification speedbump steps dynamically
    for _ in range(15):
      page.wait_for_timeout(3000)
      currentUrl = page.url
      print(f"[Nova Classroom] Current URL: {currentUrl}")

      # Confirm we have successfully reached Google Classroom and task rows are ready
      if "classroom.google.com" in currentUrl:
        try:
          if page.evaluate(
              "() => document.baseURI.includes('classroom.google.com')"
          ):
            print(
                "[Nova Classroom] Successfully inside Google Classroom"
                " dashboard!"
            )
            break
        except Exception:
          pass

      # 0. Handle Google "Verify it's you" Speedbump / Saml Confirmation Screen
      if "speedbump" in currentUrl or "samlconfirmaccount" in currentUrl:
        print("[Nova Classroom] Google account verification speedbump detected.")
        continueSpeedbump = page.locator(
            'button:has-text("Continue"), button#submitButton,'
            ' button[type="submit"]'
        )
        if continueSpeedbump.count() > 0 and continueSpeedbump.first.is_visible():
          print("[Nova Classroom] Clicking Continue on verification page...")
          continueSpeedbump.first.click()
          page.wait_for_timeout(4000)
        continue

      # 1. Handle Google Email / Identifier Screen
      email = page.locator('input[type="email"], input#identifierId')
      if email.count() > 0 and email.first.is_visible():
        print(f"[Nova Classroom] Entering Google email: {STUDENT_EMAIL}")
        email.first.fill(STUDENT_EMAIL)

        next = page.locator('button#identifierNext, button:has-text("Next")')
        if next.count() > 0 and next.first.is_visible():
          next.first.click()
        else:
          page.keyboard.press("Enter")
        page.wait_for_timeout(4000)
        continue

      # 2. Handle RapidIdentity Username/Identification Screen
      username = page.locator('input#identification')
      if username.count() > 0 and username.first.is_visible():
        print(f"[Nova Classroom] Entering RapidIdentity ID: {STUDENT_EMAIL}")
        username.first.fill(STUDENT_EMAIL)

        continueButton = page.locator(
            'button#authn-go-button, button:has-text("Continue")'
        )
        if continueButton.count() > 0 and continueButton.first.is_visible():
          continueButton.first.click()
        else:
          page.keyboard.press("Enter")
        page.wait_for_timeout(4000)
        continue

      # 3. Handle Password Screen (Google or RapidIdentity)
      password = page.locator(
          'input[type="password"], input#password, input[name="password"]'
      )
      if password.count() > 0 and password.first.is_visible():
        print("[Nova Classroom] Entering password...")
        password.first.fill(STUDENT_PASSWORD)

        submitButton = page.locator(
            'button#passwordNext, button#authn-go-button,'
            ' button:has-text("Sign In"), button#submitButton,'
            ' button[type="submit"], input[type="submit"]'
        )
        if submitButton.count() > 0 and submitButton.first.is_visible():
          submitButton.first.click()
        else:
          page.keyboard.press("Enter")

        print("[Nova Classroom] Credentials submitted. Waiting for redirect...")
        page.wait_for_timeout(6000)
        continue

    # Wait briefly for dynamic items to fully settle
    print("[Nova Classroom] Loading assignments feed...")
    page.wait_for_timeout(3000)

    # Safely expand each section accordion one-by-one with proper timing delays
    section_selectors = [
        'div[data-id*="NO_DUE_DATE"] [aria-expanded="false"]',
        'div[data-id*="THIS_WEEK"] [aria-expanded="false"]',
        'div[data-id*="NEXT_WEEK"] [aria-expanded="false"]',
        'div[data-id*="LATER"] [aria-expanded="false"]',
    ]

    for sel in section_selectors:
      try:
        toggle = page.locator(sel)
        if toggle.count() > 0 and toggle.first.is_visible():
          toggle.first.click()
          page.wait_for_timeout(1000)
      except Exception:
        pass

    page.wait_for_timeout(2000)  # Final settle time for all task rows to populate DOM

    raw = page.evaluate("""() => {
      let rawData = [];
      const taskRows = document.querySelectorAll('li[data-role="task-row"]');
      
      taskRows.forEach(row => {
          let assignmentType = 'assignment';
          const iconDiv = row.querySelector('[role="img"], div[aria-label]');
          if (iconDiv) {
              const label = iconDiv.getAttribute('aria-label');
              if (label) assignmentType = label.toLowerCase();
          }

          rawData.push({
              type: assignmentType,
              raw_text: row.innerText ? row.innerText.trim() : ''
          });
      });
      return rawData;
    }""")

    # Parse Data 
    assignments = parse(raw)

    # Sync classroom assignments into the task manager (priority 3)
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from taskmgr.manager import manager as _task_manager

        def _to_int(v, default=1):
            try:
                return int(v)
            except (TypeError, ValueError):
                return default

        for a in assignments or []:
            if not isinstance(a, dict):
                continue
            if a.get("type") == "none":
                continue
            name = (a.get("name") or "Classroom assignment").strip()
            class_name = a.get("class", "") or ""
            title = name if not class_name else f"{name} ({class_name})"
            desc = f"Class: {class_name}"
            year = _to_int(a.get("year"), dt.date.today().year)
            month = _to_int(a.get("month"), 1)
            day = _to_int(a.get("day"), 1)
            due_date = f"{year:04d}-{month:02d}-{day:02d}"
            hour = _to_int(a.get("hour"), 11)
            minute = _to_int(a.get("minute"), 59)
            period = (a.get("period") or "pm").upper()
            due_time = f"{hour}:{minute:02d} {period}"
            # Skip duplicates
            existing = [
                t for t in _task_manager.list()
                if t.title == title and t.due_date == due_date
            ]
            if existing:
                continue
            _task_manager.add(
                title=title,
                description=desc,
                due_date=due_date,
                due_time=due_time,
                priority=3,
            )
    except Exception as e:
        print(f"[Nova Classroom] Task sync error: {e}")

    if not assignments:
      assignments = [{
          "type": "none",
          "title": "No pending assignments found",
          "due": "None",
      }]

    data = {
        "last_updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "assignments": assignments,
    }

    write(data)
    print(f"[Nova Classroom] Successfully scraped {len(assignments)} tasks.")

  except Exception as e:
    print(f"[Nova Classroom] Error during scraping or login: {e}")
    try:
      page.screenshot(path="error_screenshot.png")
      print("[Nova Classroom] Saved debug screenshot to 'error_screenshot.png'.")
    except Exception:
      pass
  finally:
    try:
      context.close()
      p.stop()
    except Exception:
      pass


if __name__ == "__main__":
  scrape_classroom()

