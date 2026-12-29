import asyncio
import json
import logging
import os
from pathlib import Path
import queue
import secrets
import struct
import threading
import time

from PySide6.QtCore import QObject

log = logging.getLogger(__name__)

SERVICE_UUID = "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c01"
STATE_CHARACTERISTIC_UUID = "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c02"
PAIR_CHARACTERISTIC_UUID = "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c03"
FRAME_MAGIC = 0xD7
FRAME_HEADER = struct.Struct("!BBBB")
MAX_FRAME_SIZE = 20
FRAME_PAYLOAD_SIZE = MAX_FRAME_SIZE - FRAME_HEADER.size
VALID_STATES = {"idle", "running", "success", "permission", "error"}
PHONE_ADVERTISEMENT_PREFIX = "f4f8c2a1-6b3d-4e5f-"


def parse_phone_advertisement(value: str):
    parts = str(value).lower().split("-")
    value = "-".join(parts)
    if not value.startswith(PHONE_ADVERTISEMENT_PREFIX) or len(parts) != 5:
        return None
    if parts[3] not in ("e0a8", "e0a9") or len(parts[4]) != 12:
        return None
    return parts[4], parts[3] == "e0a8"


def build_status_packet(status: dict) -> bytes:
    state = str(status.get("state") or "idle").lower()
    if state not in VALID_STATES:
        state = "idle"
    packet = {
        "v": 1,
        "state": state,
        "ts": int(time.time()),
    }
    for key in ("context_used", "context_max", "context_pct"):
        value = status.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            packet[key] = int(value)
    if state not in ("running", "idle"):
        action = str(status.get("action") or "").strip()
        if action:
            packet["action"] = action[:60]
    if state == "error":
        detail = str(status.get("detail") or "").strip()
        if detail:
            packet["detail"] = detail[:100]
    return json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def encode_frames(payload: bytes, packet_id: int) -> list[bytes]:
    if not payload:
        raise ValueError("状态数据包不能为空")
    chunks = [payload[i:i + FRAME_PAYLOAD_SIZE] for i in range(0, len(payload), FRAME_PAYLOAD_SIZE)]
    if len(chunks) > 255:
        raise ValueError("状态数据包超过分包协议上限")
    return [
        FRAME_HEADER.pack(FRAME_MAGIC, packet_id & 0xFF, index, len(chunks)) + chunk
        for index, chunk in enumerate(chunks)
    ]


class PhoneLink(QObject):
    def __init__(self, cfg: dict | None = None, parent=None):
        super().__init__(parent)
        self.cfg = dict(cfg or {})
        self.enabled = bool(self.cfg.get("enabled", False))
        self.require_paired = bool(self.cfg.get("require_paired", True))
        self._pairing_deadline = 0.0
        self._pairing_code = ""
        self.client_id = str(self.cfg.get("client_id") or "")
        self.access_token = str(self.cfg.get("access_token") or "")
        self.phone_instance_id = str(self.cfg.get("phone_instance_id") or "")
        self.device_name = str(self.cfg.get("device_name") or "")
        self.service_uuid = str(self.cfg.get("service_uuid") or SERVICE_UUID).lower()
        self.characteristic_uuid = str(self.cfg.get("state_char_uuid") or STATE_CHARACTERISTIC_UUID).lower()
        self.reconnect_seconds = max(1.0, float(self.cfg.get("reconnect_seconds", 3)))
        self.resync_seconds = max(5.0, float(self.cfg.get("resync_seconds", 30)))
        self.scan_timeout = max(5.0, float(self.cfg.get("scan_timeout_seconds", 20)))
        self.connect_timeout = max(5.0, float(self.cfg.get("connect_timeout_seconds", 30)))
        self.context_interval = max(0.0, float(self.cfg.get("context_interval_ms", 0)) / 1000)
        self.context_min_delta = max(0, int(self.cfg.get("context_min_delta_pct", 1)))
        self.idle_context_interval = max(0.0, float(self.cfg.get("idle_context_interval_ms", 0)) / 1000)
        self.idle_context_min_delta = max(0, int(self.cfg.get("idle_context_min_delta_pct", 1)))
        self._queue = queue.Queue(maxsize=1)
        self._stop_event = threading.Event()
        self._thread = None
        self._packet_id = 0
        self._latest_payload = None
        self._last_key = None
        self._last_context_key = None
        self._last_context_pct = None
        self._last_submit_mono = 0.0

    def request_pairing(self, code: str) -> None:
        self._pairing_code = str(code).strip()
        self._pairing_deadline = time.monotonic() + 60.0
        log.info("已接收配对码，正在连接手机")

    def _pairing_requested(self) -> bool:
        return time.monotonic() < self._pairing_deadline and len(self._pairing_code) == 6

    def _save_credentials(self) -> None:
        raw_path = self.cfg.get("_config_path")
        if not raw_path:
            return
        path = Path(raw_path)
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        phone = data.setdefault("phone", {})
        phone["client_id"] = self.client_id
        phone["access_token"] = self.access_token
        phone["phone_instance_id"] = self.phone_instance_id
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    async def _pair_with_phone(self, client, instance_id: str) -> None:
        self.phone_instance_id = instance_id
        self.client_id = self.client_id or secrets.token_hex(8)
        self.access_token = secrets.token_hex(24)
        request = json.dumps({
            "v": 1,
            "code": self._pairing_code,
            "client_id": self.client_id,
            "access_token": self.access_token,
            "client_name": os.environ.get("COMPUTERNAME", "Windows"),
        }, separators=(",", ":")).encode("utf-8")
        self._packet_id = (self._packet_id + 1) & 0xFF
        for frame in encode_frames(request, self._packet_id):
            await client.write_gatt_char(PAIR_CHARACTERISTIC_UUID, frame, response=True)
        self._save_credentials()
        self._pairing_code = ""
        self._pairing_deadline = 0.0
        log.info("手机应用配对成功")

    def start(self) -> None:
        if not self.enabled or (self._thread is not None and self._thread.is_alive()):
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._thread_main, name="PhoneBleLink", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=4)

    def submit(self, status: dict) -> None:
        if not self.enabled:
            return
        try:
            payload = build_status_packet(status)
        except Exception:
            log.exception("构建手机状态包失败")
            return
        packet = json.loads(payload.decode("utf-8"))
        key = (packet.get("state"), packet.get("action"), packet.get("detail"))
        context_key = (packet.get("context_used"), packet.get("context_max"), packet.get("context_pct"))
        pct = packet.get("context_pct")
        now = time.monotonic()
        if key == self._last_key:
            if not any(value is not None for value in context_key) or context_key == self._last_context_key:
                return
            idle = packet.get("state") == "idle"
            interval = self.idle_context_interval if idle else self.context_interval
            min_delta = self.idle_context_min_delta if idle else self.context_min_delta
            if now - self._last_submit_mono < interval:
                return
            if packet.get("context_used") is None and (pct is None or (self._last_context_pct is not None and abs(pct - self._last_context_pct) < min_delta)):
                return
        self._last_key = key
        self._last_context_key = context_key
        self._last_context_pct = pct
        self._last_submit_mono = now
        self._latest_payload = payload
        try:
            self._queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            pass

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception:
            log.exception("手机蓝牙连接线程已退出")

    async def _connect(self):
        from bleak import BleakClient, BleakScanner

        discovered = {"instance_id": ""}

        def matches(device, advertisement):
            names = {str(device.name or ""), str(advertisement.local_name or "")}
            if self.device_name and self.device_name not in names:
                return False
            uuids = [str(value).lower() for value in (advertisement.service_uuids or [])]
            phones = [parsed for value in uuids if (parsed := parse_phone_advertisement(value)) is not None]
            if self._pairing_requested():
                matched = next((item for item in phones if item[1]), None)
            elif self.phone_instance_id:
                matched = next((item for item in phones if item[0] == self.phone_instance_id), None)
            else:
                matched = phones[0] if phones else None
                if matched is None and self.service_uuid in uuids:
                    matched = ("", False)
            if matched is None:
                return False
            discovered["instance_id"] = matched[0]
            return True

        log.info("正在扫描手机 BLE 广播%s", f"（{self.device_name}）" if self.device_name else "")
        device = await BleakScanner.find_device_by_filter(matches, timeout=self.scan_timeout)
        if device is None:
            return None
        client = BleakClient(device, timeout=self.connect_timeout, use_cached_services=False)
        try:
            await client.connect()
            if self._pairing_requested():
                await self._pair_with_phone(client, discovered["instance_id"])
                await client.disconnect()
                client = BleakClient(device, timeout=self.connect_timeout, use_cached_services=False)
                await client.connect()
            elif self.require_paired and not (self.client_id and self.access_token):
                log.warning("手机尚未应用配对，请在手机端生成配对码后使用桌宠菜单“配对新手机”")
                await client.disconnect()
                return None
        except Exception:
            try:
                await client.disconnect()
            except Exception:
                pass
            raise
        log.info("手机蓝牙已连接: %s", device.name or device.address)
        return client

    async def _write_payload(self, client, payload: bytes) -> None:
        if self.client_id and self.access_token:
            packet = json.loads(payload.decode("utf-8"))
            packet["client_id"] = self.client_id
            packet["access_token"] = self.access_token
            payload = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._packet_id = (self._packet_id + 1) & 0xFF
        for frame in encode_frames(payload, self._packet_id):
            if self._stop_event.is_set():
                return
            await client.write_gatt_char(self.characteristic_uuid, frame, response=True)

    async def _run(self) -> None:
        client = None
        last_write_mono = 0.0
        last_written_payload = None
        try:
            while not self._stop_event.is_set():
                if self._pairing_requested() and client is not None:
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
                    client = None
                try:
                    if client is None or not client.is_connected:
                        if client is not None:
                            await client.disconnect()
                        last_written_payload = None
                        client = await self._connect()
                        if client is None:
                            await asyncio.sleep(self.reconnect_seconds)
                            continue
                        if self._latest_payload is not None:
                            await self._write_payload(client, self._latest_payload)
                            last_written_payload = self._latest_payload
                        last_write_mono = time.monotonic()
                    try:
                        payload = self._queue.get_nowait()
                    except queue.Empty:
                        if self._latest_payload is not None and time.monotonic() - last_write_mono >= self.resync_seconds:
                            await self._write_payload(client, self._latest_payload)
                            last_written_payload = self._latest_payload
                            last_write_mono = time.monotonic()
                        else:
                            await asyncio.sleep(0.2)
                        continue
                    if payload != last_written_payload:
                        await self._write_payload(client, payload)
                        last_written_payload = payload
                        last_write_mono = time.monotonic()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    log.warning("手机蓝牙连接中断，将自动重连: %s", e)
                    if client is not None:
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
                        client = None
                    await asyncio.sleep(self.reconnect_seconds)
        finally:
            if client is not None:
                try:
                    await client.disconnect()
                except Exception:
                    pass
