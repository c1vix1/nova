"""BLE transport for the Nova Device Protocol (NDP/1).

The ESP32 e-ink display is the BLE **peripheral**; this module is the BLE
**central**.  It scans for the display, connects, writes the snapshot sections
built by :mod:`deviceapi`, and listens for action requests on the request
characteristic.

``bleak`` is imported lazily so Nova still starts (and the HTTP reference API
still works) on machines without Bluetooth support installed.  Install it with::

    pip install bleak

The worker runs in a daemon thread with its own asyncio loop.  All status
updates are written to ``guiapi.state.device`` so the NiceGUI front-end can
show them without touching the BLE thread.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import datetime

import deviceapi
import guiapi

WRITE_YIELD_EVERY = 8


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class BleLink:
    """Background BLE central that pushes NDP snapshots to the display."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._push = threading.Event()
        self._reconnect = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._client = None
        self._write_lock: asyncio.Lock | None = None
        self._request_tasks: set = set()
        self._chunk = 20
        self._last_revision = None
        self._frames_sent = 0
        self._pushes = 0

    # -- public API ---------------------------------------------------------
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> "BleLink":
        if self.running:
            return self
        self._stop.clear()
        guiapi.update_device_status(
            state="starting", connected=False, pushing=False, error=None
        )
        self._thread = threading.Thread(
            target=self._thread_main, name="nova-ble", daemon=True
        )
        self._thread.start()
        return self

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        self._push.set()
        self._reconnect.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        self._thread = None
        guiapi.update_device_status(state="stopped", connected=False, pushing=False)

    def request_push(self) -> bool:
        """Ask for a snapshot push at the next opportunity."""
        self._push.set()
        return True

    def request_reconnect(self) -> bool:
        """Drop the current session so the worker scans again."""
        self._reconnect.set()
        self._push.set()
        return True

    # -- worker -------------------------------------------------------------
    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception as exc:  # pragma: no cover - hardware dependent
            guiapi.update_device_status(
                state="error",
                connected=False,
                pushing=False,
                error=f"BLE worker stopped: {exc}",
            )

    @staticmethod
    def _enabled() -> bool:
        return bool(guiapi.state.settings.get("device_ble_enabled"))

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._write_lock = asyncio.Lock()
        delay = 2.0

        while not self._stop.is_set():
            if not self._enabled():
                await self._disconnect()
                guiapi.update_device_status(
                    state="disabled", connected=False, pushing=False, error=None
                )
                delay = 2.0
                await asyncio.sleep(1.0)
                continue

            try:
                await self._session()
                delay = 2.0
                await asyncio.sleep(2.0)
            except LookupError as exc:
                guiapi.update_device_status(
                    state="waiting",
                    connected=False,
                    pushing=False,
                    error=str(exc),
                    last_error_at=_now(),
                )
                await asyncio.sleep(delay)
                delay = min(60.0, delay * 2)
            except ImportError as exc:
                guiapi.update_device_status(
                    state="unavailable", connected=False, pushing=False, error=str(exc)
                )
                return
            except Exception as exc:  # Bluetooth errors, disconnects, ...
                guiapi.update_device_status(
                    state="waiting",
                    connected=False,
                    pushing=False,
                    error=str(exc),
                    last_error_at=_now(),
                )
                await asyncio.sleep(delay)
                delay = min(60.0, delay * 2)

    async def _session(self) -> None:
        """One scan/connect/push/listen cycle.  Raises LookupError if absent."""
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ImportError(
                "bleak is not installed; run: pip install bleak"
            ) from exc

        name = str(guiapi.state.settings.get("device_name") or "Nova")
        self._reconnect.clear()
        guiapi.update_device_status(
            state="scanning", connected=False, pushing=False, error=None, device_name=name
        )

        def _matches(device, advertisement) -> bool:
            try:
                uuids = {str(uuid).lower() for uuid in (advertisement.service_uuids or [])}
                if deviceapi.SERVICE_UUID.lower() in uuids:
                    return True
            except Exception:
                pass
            return bool(device.name and device.name == name)

        device = await BleakScanner.find_device_by_filter(_matches, timeout=10.0)
        if device is None:
            raise LookupError(f"BLE device {name!r} not found (is it advertising?)")

        guiapi.update_device_status(
            state="connecting", address=str(getattr(device, "address", ""))
        )
        client = BleakClient(
            device, disconnected_callback=self._on_disconnect, timeout=20.0
        )
        await client.connect()
        self._client = client
        self._last_revision = None

        try:
            mtu = self._mtu(client)
            info = await self._read_info(client)
            self._chunk = self._pick_chunk(mtu, info)

            self._write_lock = self._write_lock or asyncio.Lock()
            try:
                await client.start_notify(deviceapi.CHAR_REQUEST, self._on_notify)
            except Exception as exc:
                guiapi.update_device_status(error=f"Request notifications failed: {exc}")

            guiapi.update_device_status(
                state="connected",
                connected=True,
                pushing=False,
                error=None,
                mtu=mtu,
                chunk_bytes=self._chunk,
                address=str(getattr(device, "address", "")),
                firmware=(info or {}).get("firmware"),
                connected_at=_now(),
                frames_sent=self._frames_sent,
                pushes=self._pushes,
            )

            await self._push_snapshot(client)
            last_push = time.monotonic()
            try:
                interval = int(
                    guiapi.state.settings.get("device_refresh_seconds") or 900
                )
            except (TypeError, ValueError):
                interval = 900
            interval = max(60, interval)

            while not self._stop.is_set():
                if not self._enabled():
                    break
                if self._reconnect.is_set():
                    break
                if not client.is_connected:
                    break

                await asyncio.sleep(0.5)
                revision = guiapi.state.device_revision
                if (
                    self._push.is_set()
                    or revision != self._last_revision
                    or (time.monotonic() - last_push) >= interval
                ):
                    self._push.clear()
                    await self._push_snapshot(client)
                    last_push = time.monotonic()
        finally:
            try:
                await client.stop_notify(deviceapi.CHAR_REQUEST)
            except Exception:
                pass
            self._client = None
            try:
                await client.disconnect()
            except Exception:
                pass
            guiapi.update_device_status(
                state="disconnected", connected=False, pushing=False
            )

    # -- snapshot transfer --------------------------------------------------
    async def _push_snapshot(self, client) -> None:
        snapshot = await asyncio.to_thread(deviceapi.build_snapshot)
        guiapi.update_device_status(pushing=True)
        try:
            for section_id in snapshot["order"]:
                entry = snapshot["sections"][section_id]
                await self._write_section(client, section_id, entry["raw"])
        finally:
            guiapi.update_device_status(pushing=False)

        self._last_revision = snapshot["revision"]
        self._pushes += 1
        guiapi.update_device_status(
            state="connected",
            connected=True,
            last_push=_now(),
            revision=snapshot["revision"],
            pushes=self._pushes,
            frames_sent=self._frames_sent,
            last_bytes=snapshot["total_bytes"],
            chunk_bytes=self._chunk,
        )

    async def _write_section(self, client, section_id: int, raw: bytes) -> None:
        """Write one section, halving the chunk size if ATT writes are rejected."""
        while True:
            frames = deviceapi.encode_frames(section_id, raw, self._chunk)
            try:
                for index, frame in enumerate(frames):
                    async with self._write_lock:
                        await client.write_gatt_char(
                            deviceapi.CHAR_SNAPSHOT, frame, response=True
                        )
                    self._frames_sent += 1
                    if index % WRITE_YIELD_EVERY == WRITE_YIELD_EVERY - 1:
                        await asyncio.sleep(0)
                return
            except Exception:
                if self._chunk <= 40:
                    raise
                self._chunk = max(20, self._chunk // 2)
                guiapi.update_device_status(chunk_bytes=self._chunk)

    @staticmethod
    def _mtu(client) -> int:
        try:
            value = getattr(client, "mtu_size", None)
            if value:
                value = int(value)
                if value >= 23:
                    return value
        except Exception:
            pass
        return 23

    def _pick_chunk(self, mtu: int, info: dict | None) -> int:
        try:
            configured = int(guiapi.state.settings.get("device_chunk_bytes") or 0)
        except (TypeError, ValueError):
            configured = 0
        if configured > 0:
            return max(20, min(512, configured))

        chunk = max(20, min(244, mtu - 3))
        if isinstance(info, dict):
            try:
                preferred = int(info.get("chunk_size") or 0)
            except (TypeError, ValueError):
                preferred = 0
            if preferred > 0:
                chunk = max(20, min(244, preferred))
                if mtu > 23:
                    chunk = min(chunk, mtu - 3)
        return chunk

    async def _read_info(self, client) -> dict | None:
        try:
            raw = await client.read_gatt_char(deviceapi.CHAR_INFO)
            data = json.loads(bytes(raw).decode("utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    # -- actions ------------------------------------------------------------
    def _on_notify(self, _sender, data: bytearray) -> None:
        payload = bytes(data)
        lines = payload.splitlines() or [payload]
        for line in lines:
            if not line.strip():
                continue
            task = asyncio.create_task(self._handle_request(line))
            self._request_tasks.add(task)
            task.add_done_callback(self._request_tasks.discard)

    async def _handle_request(self, payload: bytes) -> None:
        try:
            if len(payload) > deviceapi.MAX_REQUEST_BYTES:
                result = {
                    "id": None,
                    "ok": False,
                    "error": {
                        "code": "request_too_large",
                        "message": f"Requests must be <= {deviceapi.MAX_REQUEST_BYTES} bytes",
                    },
                }
            else:
                result = await asyncio.to_thread(deviceapi.dispatch_action, payload)
            if result.get("action") == "device.sync":
                self._push.set()
            await self._write_response(deviceapi.json_bytes(result))
        except Exception as exc:
            guiapi.update_device_status(
                error=f"Action handling failed: {exc}", last_error_at=_now()
            )

    async def _write_response(self, raw: bytes) -> None:
        client = self._client
        if client is None or not client.is_connected:
            return
        frames = deviceapi.encode_frames(
            0, raw, self._chunk, message_type=deviceapi.FRAME_RESPONSE
        )
        for frame in frames:
            async with self._write_lock:
                await client.write_gatt_char(
                    deviceapi.CHAR_RESPONSE, frame, response=True
                )

    # -- misc ---------------------------------------------------------------
    async def _disconnect(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass

    def _on_disconnect(self, _client) -> None:
        guiapi.update_device_status(state="disconnected", connected=False)
