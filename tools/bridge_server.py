import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pet.providers.base import normalize_state


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def make_handler(out_path: Path):
    class BridgeHandler(BaseHTTPRequestHandler):
        def _headers(self, code: int):
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.end_headers()

        def do_OPTIONS(self):
            self._headers(204)

        def do_GET(self):
            if self.path.startswith("/health"):
                body = b'{"ok": true}'
                self._headers(200)
                self.wfile.write(body)
            else:
                self._headers(404)

        def do_POST(self):
            if self.path.rstrip("/") not in ("", "/status"):
                self._headers(404)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > 65536:
                    self._headers(413)
                    return
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                state = normalize_state(payload.get("state", "idle"))
                record = {
                    "state": state,
                    "action": str(payload.get("action") or ""),
                    "detail": str(payload.get("detail") or ""),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                write_atomic(out_path, record)
                self._headers(200)
                self.wfile.write(b'{"ok": true}')
            except (ValueError, json.JSONDecodeError) as e:
                self._headers(400)
                self.wfile.write(json.dumps({"ok": False, "error": str(e)}).encode("utf-8"))

        def log_message(self, fmt, *args):
            sys.stdout.write("[bridge] " + (fmt % args) + "\n")

    return BridgeHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="本地状态桥接服务（仅监听 127.0.0.1，不向外发送任何数据）")
    parser.add_argument("--host", default="127.0.0.1", help="保持 127.0.0.1 不要对外暴露")
    parser.add_argument("--port", type=int, default=18923)
    parser.add_argument("--out", default="status.json", help="输出的 JSON 状态文件路径")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(out))
    print(f"本地桥接已启动: http://{args.host}:{args.port}/status -> {out}")
    print("Ctrl+C 停止。请确保 config.json 的 source.path 指向该文件。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
