"""Aggregator for the components package.

``components/`` contains the individual API modules. This module re-exports
their public helpers so the rest of the application (GUI, server, task manager)
can import a single, stable interface.
"""

import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import importlib.util

_BASE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "components")


def _load_component(name):
    path = os.path.join(_BASE_DIR, name + ".py")
    spec = importlib.util.spec_from_file_location(f"nova_component_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


try:
    classroom = _load_component("classroom")
except Exception as e:
    classroom = None
    _classroom_error = e

ha = _load_component("ha")
calender = _load_component("calender")

__all__ = ["classroom", "ha", "calender", "components_status"]


def _safe(callable_, *args, **kwargs):
    try:
        return {"ok": True, "data": callable_(*args, **kwargs)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def components_status():
    status = {}
    # Home Assistant
    try:
        with ha.get_client() as c:
            status["home_assistant"] = {"ok": True, "running": c.check_api_running()}
    except Exception as e:
        status["home_assistant"] = {"ok": False, "error": str(e)}
    # Google Calendar
    try:
        creds_ok = os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "credentials.json")) and os.path.getsize(os.path.join(os.path.dirname(os.path.abspath(__file__)), "credentials.json")) > 0
        if creds_ok or os.getenv("CALENDER_API_KEY"):
            status["calendar"] = {"ok": True}
        else:
            status["calendar"] = {"ok": False, "error": "credentials.json or CALENDER_API_KEY not set"}
    except Exception as e:
        status["calendar"] = {"ok": False, "error": str(e)}
    # Classroom feed
    feed_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "task_manager_feed.json")
    status["classroom"] = {"ok": os.path.exists(feed_path), "feed": feed_path}
    return status


def get_calendar_events(days=7):
    return calender.upcoming_events(days=days)


def get_ha_entities():
    try:
        return ha.list_entities()
    except Exception:
        return {}


def toggle_ha_entity(entity_id):
    return ha.toggle(entity_id)


if __name__ == "__main__":
    import pprint

    pprint.pprint(components_status())
