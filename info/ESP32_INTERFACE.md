# ESP32 interface — Nova Device Protocol v1 (NDP/1)

This document is the hand-off for the **ESP32 firmware agent**. The Nova
server (this repository) is finished on its side; nothing here asks you to
change the server. The ESP32 client lives in its own repository.

- Server code: `deviceapi.py` (payloads, framing, actions, HTTP reference API)
- BLE transport: `blelink.py` (BLE central that runs inside the Nova server)
- GUI status page: `/device` (enable the link, see the payload, copy the token)

The server does **not** contain ESP32 firmware, and it does not generate C/C++.

---

## 1. Roles and transport

| Role | Device | Responsibility |
|---|---|---|
| BLE peripheral | ESP32 | Advertises the Nova service, stores the latest snapshot, sends user actions |
| BLE central | Nova server | Scans, connects, writes sections, answers actions |

Why this direction: the server runs on Windows, where acting as a BLE
peripheral is poorly supported. Acting as a central is reliable
(`bleak`/WinRT). The display therefore exposes a GATT server and the PC
connects to it.

Recommended connection model:

1. ESP32 advertises `Nova` (configurable) with the Nova service UUID.
2. Server scans, connects, reads `INFO`, subscribes to `REQUEST`.
3. Server writes `META` first, then sections 2–6.
4. Connection stays open. Server pushes again when the payload revision
   changes or every `next_refresh_seconds` (default 900 s).
5. If the link drops, both sides retry. The ESP32 keeps the last good snapshot
   on screen and keeps its action queue.

If the display deep-sleeps, advertise for at least 30 seconds on every wake and
wake at least every 5 minutes. The server retries with exponential backoff
(2 s → 60 s). A permanently connectable (light-sleep) BLE link is the simplest
and is recommended when mains/USB powered.

---

## 2. GATT profile

Service UUID (128-bit):

```
4e4f5641-0001-4e4f-5641-4e4f56410000
```

| Characteristic | UUID | Properties | Direction | Purpose |
|---|---|---|---|---|
| `SNAPSHOT` | `4e4f5641-0002-4e4f-5641-4e4f56410000` | `WRITE` | server → ESP32 | Framed snapshot sections |
| `REQUEST` | `4e4f5641-0003-4e4f-5641-4e4f56410000` | `NOTIFY` (optionally `READ`) | ESP32 → server | One action request per notification |
| `RESPONSE` | `4e4f5641-0004-4e4f-5641-4e4f56410000` | `WRITE` | server → ESP32 | Framed action responses |
| `INFO` | `4e4f5641-0005-4e4f-5641-4e4f56410000` | `READ` | ESP32 → server | Optional capability JSON |

Advertising data must include:

- Complete local name: `Nova` (or the name saved in the server's Device page)
- Complete list of 128-bit service UUIDs containing the service UUID above

The server filters by service UUID first and falls back to the advertised name.

### `INFO` payload (optional but recommended)

```json
{
  "protocol": 1,
  "firmware": "1.0.0",
  "chunk_size": 180,
  "max_request_bytes": 200,
  "screen": {"width": 800, "height": 480, "colors": 2}
}
```

`chunk_size` is the largest ATT payload **including** the 5-byte frame header
that the firmware accepts. The server uses `min(chunk_size, MTU - 3)`; a good
value is `180`–`244`. Omit `INFO` to let the server derive the size from the
negotiated MTU.

### MTU

- Firmware should request a preferred MTU of **247** (or 517).
- Windows usually negotiates 247. The server falls back to 20-byte ATT payloads
  when it cannot read the MTU, so transfers still work but are slower.
- The firmware must accept writes in any size split, not just its preferred
  `chunk_size`.

---

## 3. Snapshot transfer

A snapshot is six UTF-8 (ASCII-only) JSON documents called **sections**:

| ID | Name | Contents |
|---:|---|---|
| 1 | `meta` | protocol, revision, time, section hashes, refresh interval |
| 2 | `tasks` | pending tasks and summary counts |
| 3 | `calendar` | next calendar events |
| 4 | `classroom` | upcoming Classroom assignments |
| 5 | `home_assistant` | small curated entity list |
| 6 | `status` | component health and errors |

The server writes sections in ascending ID order (`1, 2, 3, 4, 5, 6`). `meta`
is sent **first** and lists the byte size, item count, and SHA-256 prefix of
sections 2–6.

### 3.1 Frame format

Every write to `SNAPSHOT` and `RESPONSE` is one frame:

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 1 | protocol version | `0x01` |
| 1 | 1 | message type | `0x01` section, `0x02` action response |
| 2 | 1 | section id | `1..6`; `0` for action responses |
| 3 | 1 | chunk index | 0-based |
| 4 | 1 | chunk count | total frames for this transfer, `1..255` |
| 5 | n | payload | UTF-8 JSON fragment |

There is no length field: the payload runs to the end of the ATT write. The
firmware must use the received write length.

### 3.2 Reassembly rules

1. A frame with `chunk index == 0` **resets** the buffer for
   `(message type, section id)` and records `chunk count`.
2. Reject frames whose protocol version is not `1`, or whose index is outside
   the recorded count.
3. Store fragments by index. Ignore duplicates of an index already buffered.
4. The transfer is complete when all `count` fragments are present.
5. Append fragments in index order, then parse the JSON.
6. Verify the resulting bytes against `meta.sections[].sha256` (first 16 hex
   characters of SHA-256). If a section fails, request `device.sync` and wait
   for the next push.
7. A newer `revision` supersedes older data. A duplicate or older revision may
   be ignored.

If memory is tight, keep only one section buffer (a section is < 4 KB in
practice; tasks are the largest at ~2.5 KB).

### 3.3 Frame examples

Task section (2484 bytes), chunk size 239 → 11 frames:
`01 01 02 00 0B …`, `01 01 02 01 0B …`, … `01 01 02 0A 0B …`.

Ping response (about 150 bytes) → one or two `0x02` frames with section `0`.

### 3.4 Revision semantics

- `meta.session` is a random 8-character id generated when the **server
  process** starts. `meta.revision` is a counter that starts at 1 for each
  session and increments only when section content changes. Formatting changes
  such as `generated_at` do not bump it.
- Accept a snapshot when `session` differs from the last one, or when
  `revision` differs. Do not compare revisions numerically across different
  sessions (the server may have restarted).
- Redraw only sections whose `sha256` changed since the last accepted snapshot.
  This is what makes partial e-ink refresh cheap.
- `meta.generated_at` includes a UTC offset. Use it to correct the RTC:
  `clock_offset = generated_at - millis_at_receive`.
- An action response's `revision` is the counter at dispatch time and may be one
  behind the mutation it just performed; always trust the next pushed `meta`.

---

## 4. Section schemas

All strings are clipped server-side; a trailing `...` means truncated. `null`
means absent. Times such as `due_time` are local wall-clock strings.

### 4.1 `meta` (id 1)

```json
{
  "protocol": 1,
  "server": "Nova",
  "device_name": "Nova",
  "revision": 7,
  "session": "9f3a1c7d",
  "generated_at": "2026-12-12T20:28:55-06:00",
  "next_refresh_seconds": 900,
  "actions": ["device.ping", "device.sync", "task.complete",
              "task.reopen", "ha.toggle"],
  "sections": [
    {"id": 2, "name": "tasks", "bytes": 2484,
     "sha256": "053edee11f6145a4", "items": 12},
    {"id": 3, "name": "calendar", "bytes": 35,
     "sha256": "fa2ba2f3a0421f9e", "items": 0},
    {"id": 4, "name": "classroom", "bytes": 1136,
     "sha256": "3c872f69236226d7", "items": 4},
    {"id": 5, "name": "home_assistant", "bytes": 63,
     "sha256": "9e94ef2e2d22a359", "items": 0},
    {"id": 6, "name": "status", "bytes": 108,
     "sha256": "5c3a7f8beef55acc", "items": 0}
  ],
  "limits": {"tasks": 12, "calendar": 8, "classroom": 6, "home_assistant": 12}
}
```

`meta` has no hash entry of its own.

### 4.2 `tasks` (id 2)

```json
{
  "summary": {"total": 12, "pending": 12, "done": 0,
              "overdue": 9, "due_today": 0},
  "items": [
    {
      "id": 4,
      "title": "Argumentative Essay Draft (ELA MAG B7)",
      "due_date": "2026-10-05",
      "due_time": "23:59",
      "due_at": "2026-10-05T23:59",
      "priority": 3,
      "overdue": true,
      "today": false
    }
  ],
  "hidden": 0
}
```

- Only pending tasks are included, sorted overdue → today → future.
- `hidden` counts pending tasks beyond the 12-item limit.
- `priority`: `0` low, `1` normal, `2` high, `3` urgent.
- `due_at` is `null` when the task has no due date; format it locally.
- Complete a task with `task.complete`; undo with `task.reopen`.

### 4.3 `calendar` (id 3)

```json
{
  "items": [
    {
      "title": "Robotics Club",
      "when": "Mon Dec 14, 4:30 PM",
      "start": "2026-12-14T16:30:00-06:00",
      "end": "2026-12-14T17:30:00-06:00",
      "all_day": false,
      "location": "Room 214"
    }
  ],
  "error": null,
  "total": 5
}
```

`when` is display-ready. `start` is the raw Google value: a full timestamp, or
`YYYY-MM-DD` for all-day events. `total` may exceed the returned items.

### 4.4 `classroom` (id 4)

```json
{
  "items": [
    {
      "title": "Triangle Congruency",
      "class_name": "ADVANCED GEOMETRY - Hill",
      "due_date": "2026-12-11",
      "due_time": "23:59",
      "due_at": "2026-12-11T23:59",
      "overdue": true
    }
  ],
  "hidden": 2,
  "last_updated": "2026-11-30 19:50:06",
  "status": "done",
  "error": null
}
```

Assignments with `type == "none"` are filtered out. `class_name` may be `null`.

### 4.5 `home_assistant` (id 5)

```json
{
  "connected": true,
  "error": null,
  "items": [
    {
      "entity_id": "light.kitchen",
      "name": "Kitchen",
      "state": "on",
      "domain": "light",
      "unit": null,
      "controllable": true
    },
    {
      "entity_id": "sensor.outdoor_temperature",
      "name": "Outdoor temperature",
      "state": "41",
      "domain": "sensor",
      "unit": "°F",
      "controllable": false
    }
  ],
  "total_available": 214
}
```

- Default curation: up to 8 active controllable entities plus 4 sensors.
- To pin exact entities, set `device_ha_entities` in `settings.json` (or leave
  the Device page defaults). Pinned entities appear in that order.
- Only `controllable: true` entities accept `ha.toggle`.
- The section is intentionally small; the full HA view (1000+ entities) stays
  in the web GUI.

### 4.6 `status` (id 6)

```json
{
  "calendar_ok": true,
  "ha_ok": true,
  "classroom_ok": true,
  "classroom_status": "done",
  "components": {"home_assistant": true, "calendar": true, "classroom": true},
  "errors": {}
}
```

Use this for the status bar only. Error strings are already clipped to 120
characters.

---

## 5. Actions

Actions travel on `REQUEST` as one UTF-8 JSON object per BLE notification,
maximum **512 bytes** (200 bytes recommended). Newline-separated objects in one
notification are also accepted. Response(s) arrive as `0x02` frames on
`RESPONSE`, using the same framing rules with section id `0`.

Request:

```json
{"id": "a1", "action": "task.complete", "params": {"task_id": 4}}
```

`id` is chosen by the firmware (string or number) and echoed back.

| Action | Params | Result | Notes |
|---|---|---|---|
| `device.ping` | — | `{"pong": true}` | Liveness check |
| `device.sync` | — | `{"queued": true}` | Asks the server to push a fresh snapshot |
| `task.complete` | `{"task_id": 4}` | `{"task_id": 4, "status": "done"}` | Bumps revision on success |
| `task.reopen` | `{"task_id": 4}` | `{"task_id": 4, "status": "pending"}` | Bumps revision on success |
| `ha.toggle` | `{"entity_id": "light.kitchen"}` | `{"entity_id": "...", "state": "off"}` | Only cached, controllable domains |

Success:

```json
{
  "id": "a1", "ok": true, "action": "task.complete", "revision": 8,
  "result": {"task_id": 4, "status": "done"},
  "server_time": "2026-12-12T20:31:02-06:00"
}
```

Failure:

```json
{
  "id": "a1", "ok": false, "action": "task.complete",
  "error": {"code": "not_found", "message": "Task 999 was not found"},
  "server_time": "2026-12-12T20:31:02-06:00"
}
```

Error codes: `bad_json`, `bad_params`, `bad_param`, `unknown_action`,
`not_found`, `unsupported`, `internal`, `request_too_large`, `unauthorized`.

### Action rules

- Send at most **one outstanding request** and wait for its response before
  sending the next. This keeps the response stream unambiguous.
- Response timeout: 5 seconds. Retry the same `id` up to 3 times. The server is
  idempotent for `complete`/`reopen`/`toggle` (a repeat toggle will flip again,
  so prefer retrying only when no response arrived).
- If disconnected, keep a small FIFO queue in RAM/NVS (8 items is plenty) and
  replay it after the next connection completes. Requests are not persisted by
  the server.
- `device.sync` is the correct way to force a redraw after a failed section
  hash check or after waking from deep sleep.
- After a successful mutation the server increments `revision`; the firmware
  will receive a fresh snapshot automatically while connected.

---

## 6. HTTP reference API (testing and Wi-Fi fallback)

The same sections and actions are exposed over HTTP on the Nova server. Use it
to validate JSON parsing on a PC before writing BLE code, or as a fallback
transport for a Wi-Fi board.

Base URL: `http://<server-lan-ip>:8080/api/device/v1`

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/health` | no | Liveness, protocol, revision |
| `GET` | `/snapshot` | yes | All six sections |
| `GET` | `/sections/{id}` | yes | One section |
| `POST` | `/action` | yes | Dispatch an action |

Auth: send `X-Nova-Token: <token>` or `Authorization: Bearer <token>`. The
token is generated on first run and shown on the `/device` page.
`/health` is intentionally open.

```bash
curl "http://192.168.1.50:8080/api/device/v1/health"

curl -H "X-Nova-Token: TOKEN" \
     "http://192.168.1.50:8080/api/device/v1/snapshot"

curl -X POST -H "X-Nova-Token: TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"id":"1","action":"ha.toggle","params":{"entity_id":"light.kitchen"}}' \
     "http://192.168.1.50:8080/api/device/v1/action"
```

```powershell
Invoke-RestMethod -Headers @{ 'X-Nova-Token' = 'TOKEN' } `
  'http://192.168.1.50:8080/api/device/v1/snapshot'
```

The `/snapshot` response is:

```json
{
  "protocol": 1, "device": "Nova", "revision": 7,
  "generated_at": "2026-12-12T20:28:55-06:00",
  "next_refresh_seconds": 900, "total_bytes": 4512,
  "sections": [
    {"id": 1, "name": "meta", "bytes": 686, "sha256": "...", "items": 5,
     "data": { ... }},
    {"id": 2, "name": "tasks", "bytes": 2484, "sha256": "...", "items": 12,
     "data": { ... }}
  ]
}
```

BLE clients should use the section `data` objects; the framing layer only wraps
the exact JSON bytes of those objects.

To generate a live sample (and validate framing) on the server machine:

```powershell
& .\.conda\python.exe deviceapi.py --dump > snapshot.json
& .\.conda\python.exe deviceapi.py --selftest
```

### HTTP action errors

- `401` for a missing/bad token
- `400` for invalid JSON
- `200` with `"ok": false` for unsupported actions or missing entities

---

## 7. E-ink rendering guidance

The display is 1-bit; the server deliberately sends text, not pixels. A layout
that fits a 800×480 panel (scale proportionally for other sizes):

```
┌──────────────────────────────────────────────────────────────┐
│ 20:28  Sat Dec 12                                            │  status bar
├───────────────────────────┬──────────────────────────────────┤
│ Tasks                     │ NEXT UP                          │
│ ☐ Argumentative Essay    │ 16:30  Robotics Club             │
│   Oct 5 · URGENT          │ 18:00  Practice                  │
│ ☐ Triangle Congruency    │                                  │
│   Dec 11 · HIGH           │                                  │
│ ☐ ...                     │                                 |
│                           │                                  │
├───────────────────────────┴──────────────────────────────────┤
│ HOME:  [Kitchen  ON]  [Desk lamp OFF]  [Fan ON]              │
└──────────────────────────────────────────────────────────────┘
```

Suggestions:

- **Top bar:** local time from `meta.generated_at` + uptime, `status.ha_ok`,
  `status.classroom_ok`, `meta.revision`. Time should be settable with AM/PM / 24hr format.
- **Tasks:** show 5–6 rows on the main page, `[ ]` for pending, `[x]` briefly
  after a successful complete. Title 1 line; due date and priority 1 line.
  Tapping a row sends `task.complete`; a long-press or a detail page sends
  `task.reopen`.
- **Calendar:** next 3–4 events using the preformatted `when` string.
- **Classroom:** 2–3 items; prefix with the class name only if space allows.
- **Home Assistant:** 4–6 `controllable` entities as toggles; sensors on a
  secondary page.
- **Overflow:** `hidden` tells you how many rows did not fit. Add a second page
  only if you need it; do not shrink text below 12 px equivalent.
- **Partial refresh:** compare per-section `sha256`; repaint only the changed
  rectangle. Do a full refresh every 6 partial updates or every 60 minutes to
  clear ghosting. Repaint the status bar every push (clock).
- **Fonts:** one 24 px title face, one 16 px body face, one 12 px caption face.
  Do not rely on emoji or colour.
- **Sleep:** keep the framebuffer and last accepted sections in RTC memory or
  NVS; draw immediately on wake, then connect and refresh.

---

## 8. Configuration on the server

Everything is stored in `settings.json` and editable from the `/device` page:

| Key | Default | Meaning |
|---|---|---|
| `device_name` | `"Nova"` | Advertised BLE name |
| `device_ble_enabled` | `false` | Start scanning/pushing |
| `device_refresh_seconds` | `900` | Periodic full push interval (60–86400) |
| `device_chunk_bytes` | `0` | ATT write size override; `0` = MTU-derived |
| `device_token` | auto | HTTP bearer token |
| `device_ha_entities` | `[]` | Exact HA entity ids to include (max 24) |

To bring the link up:

1. Run `python main.py` (or `run_nicegui.py`).
2. Open `http://localhost:8080/device`.
3. Set the advertised name to match the firmware.
4. Enable **BLE link**. The status badge moves through
   `scanning → connecting → connected`.
5. Use **Push now** to force a snapshot and **Reconnect** after flashing.

`bleak` is required on the server: `pip install bleak`. If it is missing, the
Device page shows `bleak missing` and only the HTTP API is available.

### Security notes

- BLE actions are protected by the Bluetooth link, not by an application-level
  secret. Enable LE Secure Connections pairing/bonding on the ESP32 if the
  display is used outside a trusted home. The server does not initiate pairing
  (`BleakClient(pair=False)`): if the firmware requires bonding, pair the
  display once through Windows Bluetooth settings first.
- The HTTP reference API requires `X-Nova-Token`; `/health` is open. The token
  is stored in plain text in `settings.json` and shown on the Device page.
- The NiceGUI web app itself has no login (unchanged from before this
  interface). Keep port 8080 on the LAN/VPN, not the public internet.
- The action surface is deliberately small: complete/reopen tasks, toggle a
  cached Home Assistant entity, ping, and request a sync. There is no arbitrary
  service call, shell command, or file access.

---

## 9. Acceptance checklist

Server-side (already implemented — use these to verify your client):

- [ ] `/api/device/v1/health` returns `protocol: 1`
- [ ] `/snapshot` returns six sections and the same revision twice in a row
- [ ] `meta.session` changes after a server restart and is stable otherwise
- [ ] Completing a task changes the revision and the tasks section hash
- [ ] Invalid tokens get `401`; invalid actions get `ok: false`
- [ ] BLE writes fit the negotiated MTU and frames reassemble byte-for-byte

Firmware-side:

- [ ] Advertises `Nova` + the 128-bit service UUID
- [ ] Accepts `INFO` reads (optional) and returns valid JSON
- [ ] Reassembles `meta` first and validates section hashes
- [ ] Renders all six sections without crashing on `null`/missing fields
- [ ] Sends `task.complete` and matches the response by `id`
- [ ] Sends `device.sync` after a hash failure and recovers
- [ ] Keeps the last good frame on screen across disconnects
- [ ] Reconnects without a power cycle after the server restarts
- [ ] Does a full refresh periodically to clear e-ink ghosting

---

## 10. Versioning

`protocol` is `1`. Future changes will be additive where possible:

- new section ids > 6 must be ignored by older firmware;
- new JSON fields must be ignored, and missing optional fields tolerated;
- unknown actions return `unknown_action`;
- a breaking layout change bumps `protocol` to 2 and the server keeps serving
  v1 until the firmware is updated.

When in doubt, log the raw section bytes on the ESP32 and compare them with
`/api/device/v1/snapshot`; the bytes are identical by design.
