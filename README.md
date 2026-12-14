# Nova

A dumb agent with tools to help you every day (really me).

**Install the ESP32 side:** see [ESP32_INTERFACE.md](ESP32_INTERFACE.md). The
firmware lives in its own repository; this repo only provides the server and
the Nova Device Protocol.

Built on a ESP32 with an e-ink screen

Nova currently lets you fetch event from google calender, fetch google classroom assignment via a classroom scraper bot, control your [Home Assistant](home-assistant.io), track a your PiHole Instance, and control your computer's volume.

- [ ] Timer Control
- [x] Google calender
- [x] Google Classroom
- [x] Classroom class aliases
- [x] Home assistant
- [x] Home Assistant entity actions / service calls
- [ ] PiHole
- [ ] Computer volume
- [x] Task Manager
- [x] Server-side GUI (NiceGUI)
- [x] ESP32 BLE display protocol

Your passwords are stored in the operating system keyring, never in git.

## Configuration

Copy the environment template and fill in your own values:

```bash
cp .env.example .env
```

The following local files are ignored by git and are never committed:
`.env`, `settings.json`, `entityused.json`, `credentials.json`, `token.json`,
and `set-password.py`.

Store the Google Classroom password in the keyring:

```bash
cp set-password.py.example set-password.py
python set-password.py
```

Create your local course list from the template (used by the Classroom
scraper and the alias editor):

```bash
cp components/classes.json.example components/classes.json
```

`entityused.json` is also local: copy `entityused.json.example` to
`entityused.json` and point it at your Home Assistant entities.

