"""Pure-stdlib background WebSocket client for Kimi Code's loopback /api/v1/ws stream.
Reads live agent (model, thinking effort) and context frames without blocking the UI thread.
Bearer token is only ever sent to a 127.0.0.1 / localhost socket.
"""
import base64
import json
import logging
import os
from pathlib import Path
import socket
import struct
import threading
import time
from urllib.parse import urlparse

log = logging.getLogger(__name__)

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def build_client_frame(payload: bytes, opcode: int = 0x1, mask_key: bytes | None = None) -> bytes:
    mask = mask_key if mask_key is not None else os.urandom(4)
    n = len(payload)
    head = bytearray([0x80 | (opcode & 0x0F)])
    if n < 126:
        head.append(0x80 | n)
    elif n < 65536:
        head.append(0x80 | 126)
        head += struct.pack(">H", n)
    else:
        head.append(0x80 | 127)
        head += struct.pack(">Q", n)
    head += mask
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return bytes(head) + masked


def parse_one_frame(buf: bytes) -> tuple[int, int, bytes, bytes] | None:
    """Returns (fin, opcode, payload, rest_bytes) or None when more bytes are needed."""
    if len(buf) < 2:
        return None
    b0, b1 = buf[0], buf[1]
    fin = 1 if (b0 & 0x80) else 0
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    pos = 2
    if length == 126:
        if len(buf) < pos + 2:
            return None
        length = struct.unpack(">H", buf[pos:pos + 2])[0]
        pos += 2
    elif length == 127:
        if len(buf) < pos + 8:
            return None
        length = struct.unpack(">Q", buf[pos:pos + 8])[0]
        pos += 8
    mask = None
    if masked:
        if len(buf) < pos + 4:
            return None
        mask = buf[pos:pos + 4]
        pos += 4
    if length > 64 * 1024 * 1024:
        raise ValueError("WebSocket frame too large")
    if len(buf) < pos + length:
        return None
    payload = buf[pos:pos + length]
    if mask is not None:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload, buf[pos + length:]


class KimiWsClient:
    def __init__(self, kimi_home: str | Path | None = None):
        self.kimi_home = Path(kimi_home) if kimi_home else (Path.home() / ".kimi-code")
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self._wanted_session = ""
        self._subscribed_session = ""

        self._connected = False
        self._model = ""
        self._thinking = ""
        self._agent_ts: float | None = None
        self._context_tokens: int | None = None
        self._max_context: int | None = None
        self._ctx_ts: float | None = None

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="KimiWsClient", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        s = self._sock
        if s is not None:
            try:
                s.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.5)

    def set_session(self, session_id: str) -> None:
        with self._lock:
            self._wanted_session = session_id

    def get_snapshot(self) -> dict:
        now = time.monotonic()
        with self._lock:
            return {
                "connected": self._connected,
                "model": self._model,
                "thinking": self._thinking,
                "agent_age": (now - self._agent_ts) if self._agent_ts is not None else None,
                "context_tokens": self._context_tokens,
                "max_context_tokens": self._max_context,
                "ctx_age": (now - self._ctx_ts) if self._ctx_ts is not None else None,
            }

    def _read_token(self) -> str:
        try:
            return (self.kimi_home / "server.token").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _candidate_hosts(self) -> list[tuple[str, int]]:
        out: list[tuple[str, int]] = []
        inst_dir = self.kimi_home / "server" / "instances"
        files = sorted(inst_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if inst_dir.exists() else []
        for f in files[:5]:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                h = str(d.get("host") or "127.0.0.1")
                if h in LOOPBACK_HOSTS and d.get("port"):
                    pair = (h, int(d["port"]))
                    if pair not in out:
                        out.append(pair)
            except (OSError, ValueError, TypeError):
                continue
        try:
            rc = json.loads((self.kimi_home / "server" / "rc.json").read_text(encoding="utf-8"))
            u = urlparse(str(rc.get("local_origin") or ""))
            if u.hostname in LOOPBACK_HOSTS and u.port and (u.hostname, u.port) not in out:
                out.append((u.hostname, u.port))
        except (OSError, ValueError):
            pass
        return out

    def _connect_one(self, host: str, port: int) -> tuple[socket.socket, bytes]:
        token = self._read_token()
        sock = socket.create_connection((host, port), timeout=3.0)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET /api/v1/ws HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            + (f"Authorization: Bearer {token}\r\n" if token else "")
            + "\r\n"
        )
        sock.sendall(req.encode("utf-8"))

        buf = b""
        while b"\r\n\r\n" not in buf:
            if self._stop.is_set():
                sock.close()
                raise ConnectionError("stopped")
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise ConnectionError("handshake closed")
            buf += chunk
            if len(buf) > 65536:
                sock.close()
                raise ConnectionError("handshake header too large")
        head, rest = buf.split(b"\r\n\r\n", 1)
        status_line = head.split(b"\r\n", 1)[0]
        if b"101" not in status_line:
            sock.close()
            raise ConnectionError(f"handshake rejected: {status_line.decode('latin1', errors='replace')}")
        sock.settimeout(0.5)
        self._subscribed_session = ""
        return sock, rest

    def _run(self) -> None:
        backoff = 1.0
        buf = b""
        frag_op = 0
        frag_data = bytearray()

        while not self._stop.is_set():
            sock = None
            try:
                hosts = self._candidate_hosts()
                if not hosts:
                    raise ConnectionError("no local server instance found")
                last_err = None
                for host, port in hosts:
                    if host not in LOOPBACK_HOSTS:
                        continue
                    try:
                        sock, buf = self._connect_one(host, port)
                        break
                    except Exception as e:
                        last_err = e
                        sock = None
                if sock is None:
                    raise (last_err or ConnectionError("connect failed"))

                self._sock = sock
                with self._lock:
                    self._connected = True
                backoff = 1.0
                self._subscribed_session = ""

                while not self._stop.is_set():
                    with self._lock:
                        wanted = self._wanted_session
                    if wanted and wanted != self._subscribed_session:
                        req_id = f"sub-{int(time.time() * 1000)}"
                        sock.sendall(build_client_frame(json.dumps({
                            "type": "subscribe", "request_id": req_id,
                            "session_id": wanted, "agent_ids": ["main"],
                        }).encode("utf-8")))
                        self._subscribed_session = wanted
                        frag_data.clear()

                    try:
                        chunk = sock.recv(65536)
                        if not chunk:
                            raise ConnectionError("eof")
                        buf += chunk
                    except socket.timeout:
                        continue

                    while True:
                        parsed = parse_one_frame(buf)
                        if parsed is None:
                            break
                        fin, opcode, payload, buf = parsed
                        if opcode == 0x8:
                            raise ConnectionError("server close frame")
                        if opcode == 0x9:
                            sock.sendall(build_client_frame(payload, opcode=0xA))
                            continue
                        if opcode == 0xA:
                            continue

                        if opcode in (0x1, 0x2) and not fin:
                            frag_op = opcode
                            frag_data = bytearray(payload)
                            continue
                        if opcode == 0x0:
                            frag_data.extend(payload)
                            if fin:
                                full_payload = bytes(frag_data)
                                full_op = frag_op or opcode
                                frag_data = bytearray()
                            else:
                                continue
                        else:
                            full_payload = payload
                            full_op = opcode

                        if full_op != 0x1:
                            continue
                        try:
                            obj = json.loads(full_payload.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            continue
                        if not isinstance(obj, dict):
                            continue
                        t = obj.get("type")
                        if t == "ping":
                            sock.sendall(build_client_frame(b'{"type":"pong"}', opcode=0x1))
                        elif t == "agent":
                            with self._lock:
                                if obj.get("model") is not None:
                                    self._model = str(obj["model"])
                                if obj.get("thinking") is not None:
                                    self._thinking = str(obj["thinking"])
                                self._agent_ts = time.monotonic()
                        elif t == "context":
                            cu, cm = obj.get("context_tokens"), obj.get("max_context_tokens")
                            if isinstance(cu, (int, float)) and isinstance(cm, (int, float)) and cm > 0:
                                with self._lock:
                                    self._context_tokens = int(cu)
                                    self._max_context = int(cm)
                                    self._ctx_ts = time.monotonic()
            except Exception as e:
                log.debug("WebSocket 连接断开/重连: %s", e)
            finally:
                with self._lock:
                    self._connected = False
                s = self._sock or sock
                self._sock = None
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            if not self._stop.is_set():
                self._stop.wait(backoff)
                backoff = min(backoff * 1.6, 6.0)
