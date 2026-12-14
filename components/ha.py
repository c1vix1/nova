import json
import os
from pathlib import Path

from dotenv import load_dotenv
from homeassistant_api import Client

load_dotenv()

HA_TOKEN = os.getenv("HA_TOKEN")
HA_URL = os.getenv("HA_URL")
ENTITY_FILE = Path(__file__).resolve().parent.parent / "entityused.json"


def _api_url(url):
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    if not url.endswith("/api"):
        url = url + "/api"
    return url


def get_client():
    if not HA_TOKEN or not HA_URL:
        raise RuntimeError("HA_TOKEN or HA_URL is not set in .env")
    return Client(_api_url(HA_URL), HA_TOKEN)


def load_entities():
    try:
        with open(ENTITY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def list_entities():
    with get_client() as client:
        return client.get_entities()


def list_services():
    """Return {domain: [service, ...]} for every service Home Assistant exposes."""
    with get_client() as client:
        domains = client.get_domains()
    out = {}
    for domain_id, domain in (domains or {}).items():
        services = getattr(domain, "services", None) or {}
        out[domain_id] = sorted(services.keys())
    return out


def get_flat_entities():
    """Return a flat dict of entity_id -> Entity across all groups."""
    out = {}
    try:
        groups = list_entities()
    except Exception:
        return out
    for group in (groups or {}).values():
        ents = getattr(group, "entities", None) or {}
        for key, ent in ents.items():
            out[getattr(ent, "entity_id", None) or key] = ent
    return out


def get_entity(entity_id):
    with get_client() as client:
        return client.get_entity(entity_id=entity_id)


def get_state(entity_id):
    with get_client() as client:
        entity = client.get_entity(entity_id=entity_id)
        if entity is None:
            return None
        state = getattr(entity, "state", None)
        return getattr(state, "state", state)


def trigger(domain, service, entity_id=None, data=None):
    data = data or {}
    with get_client() as client:
        if entity_id:
            client.trigger_service(domain, service, entity_id=entity_id, **data)
        else:
            client.trigger_service(domain, service, **data)
    return True


def toggle(entity_id):
    domain = entity_id.split(".", 1)[0]
    return trigger(domain, "toggle", entity_id=entity_id)


def turn_on(entity_id):
    domain = entity_id.split(".", 1)[0]
    return trigger(domain, "turn_on", entity_id=entity_id)


def turn_off(entity_id):
    domain = entity_id.split(".", 1)[0]
    return trigger(domain, "turn_off", entity_id=entity_id)


def fan(service, entity_id=None):
    eid = entity_id or load_entities().get("fan_entity")
    if not eid:
        raise RuntimeError("fan_entity not configured")
    domain = eid.split(".", 1)[0]
    return trigger(domain, service, entity_id=eid)


def light(service, entity_id=None):
    eid = entity_id or load_entities().get("light_entity")
    if not eid:
        raise RuntimeError("light_entity not configured")
    domain = eid.split(".", 1)[0]
    return trigger(domain, service, entity_id=eid)


if __name__ == "__main__":
    print("HA entities:", load_entities())
    try:
        with get_client() as c:
            print("HA running:", c.check_api_running())
    except Exception as e:
        print("HA error:", e)
