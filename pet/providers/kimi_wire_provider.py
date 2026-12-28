import glob
import json
import logging
import os
from pathlib import Path
import time

from .base import SourceUnavailableError, StatusProvider, make_status, to_epoch_seconds
from .tail_reader import IncrementalTail
from ..text_clean import clean_whitespace
from ..runtime_info import KimiRuntimeInfoReader
from ..ws_client import KimiWsClient

log = logging.getLogger(__name__)

TOOL_VERBS = {
    "read": "正在读取",
    "write": "正在写入",
    "edit": "正在修改",
    "grep": "正在搜索内容",
    "glob": "正在查找文件",
    "readmediafile": "正在查看图片",
}


def describe_tool_call(name: str, args: dict | None, display: dict | None) -> tuple[str, str]:
    args = args if isinstance(args, dict) else {}
    display = display if isinstance(display, dict) else {}
    kind = display.get("kind")

    if kind == "file_io" and display.get("path"):
        path = str(display["path"])
        base = os.path.basename(path.replace("/", "\\")) or path
        op = str(display.get("operation") or "").lower()
        verb = {"read": "正在读取", "write": "正在写入", "edit": "正在修改"}.get(op, f"正在处理({op})")
        return f"{verb} {base}", path

    if name in ("Read", "Write", "Edit", "ReadMediaFile"):
        p = str(args.get("path") or "")
        base = os.path.basename(p.replace("/", "\\")) or p
        verb = {"Read": "正在读取", "Write": "正在写入", "Edit": "正在修改", "ReadMediaFile": "正在查看图片"}[name]
        if base:
            return f"{verb} {base}", p
        return f"{verb}文件", p

    if name in ("Grep", "Glob"):
        pat = clean_whitespace(str(args.get("pattern") or ""))
        p = str(args.get("path") or "")
        verb = "正在搜索内容" if name == "Grep" else "正在查找文件"
        label = f"{verb} {pat}".strip()
        return label, (f"目录: {p}" if p else "")

    if name == "Bash":
        cmd = clean_whitespace(str(args.get("command") or ""))
        if not cmd:
            return "", ""
        return f"正在工作: {cmd}", str(args.get("cwd") or "")

    if name == "WebSearch":
        q = clean_whitespace(str(args.get("query") or ""))
        return (f"正在网页搜索: {q}" if q else "正在网页搜索"), ""

    if name == "FetchURL":
        u = clean_whitespace(str(args.get("url") or ""))
        return (f"正在获取网页: {u}" if u else "正在获取网页"), u

    if name == "Skill":
        s = clean_whitespace(str(args.get("skill") or ""))
        return (f"正在加载技能 {s}" if s else "正在加载技能"), ""

    if name == "TodoList":
        return "正在更新任务清单", ""

    label = clean_whitespace(str(name or "未知工具"))
    return f"正在调用工具 {label}", ""


class KimiWireProvider(StatusProvider):
    def __init__(self, cfg: dict, base_dir: str | Path):
        self.cfg = cfg
        self.base_dir = Path(base_dir)
        self.home_dir = Path(cfg.get("kimi_home") or (Path.home() / ".kimi-code"))
        self.explicit_path = (cfg.get("path") or "").strip()
        self.path: Path | None = None
        self.tail: IncrementalTail | None = None
        self._last_resolve = 0.0
        self.source_label = "Kimi Code"
        self.state = "idle"
        self.action = ""
        self.detail = ""
        self.last_ts = None
        self._active_turn = False
        self.thinking_effort = ""
        self.fallback_model_id = ""
        self.last_usage_input: int | None = None
        self._ws_ctx_value: tuple[int, int] | None = None
        self._ws_ctx_last_seen: float = 0.0
        self._http_ctx_value: tuple[int, int] | None = None
        self._runtime_reader = KimiRuntimeInfoReader(self.home_dir) if cfg.get("runtime_info", True) else None
        self.detect_permission = bool(cfg.get("detect_permission", True))
        self._ws = None
        if cfg.get("ws_live", True):
            try:
                self._ws = KimiWsClient(self.home_dir)
                self._ws.start()
            except Exception as e:
                log.debug("启动 WebSocket 实时监听失败: %s", e)
                self._ws = None

    def close(self) -> None:
        if self._ws is not None:
            self._ws.close()
            self._ws = None

    def _resolve_wire(self, force: bool = False) -> Path:
        now = time.monotonic()
        if self.path is not None and self.path.exists() and not force and (now - self._last_resolve) < 4.0:
            return self.path
        self._last_resolve = now
        if self.explicit_path:
            p = Path(os.path.expandvars(self.explicit_path)).expanduser()
            if not p.is_absolute():
                p = self.base_dir / p
            if p.is_dir():
                candidate = p / "agents" / "main" / "wire.jsonl"
                if candidate.exists() or p.name != "main":
                    p = candidate if (p / "agents").exists() else p / "wire.jsonl"
            if not p.exists():
                raise SourceUnavailableError(f"Kimi wire.jsonl 不存在: {p}")
            if self.tail is None or self.tail.path != p:
                self.tail = IncrementalTail(p)
            self.path = p
            return p

        pattern = str(self.home_dir / "sessions" / "*" / "*" / "agents" / "main" / "wire.jsonl")
        files = [Path(x) for x in glob.glob(pattern)]
        if not files:
            pattern2 = str(self.home_dir / "sessions" / "*" / "*" / "agents" / "*" / "wire.jsonl")
            files = [Path(x) for x in glob.glob(pattern2)]
        if not files:
            raise SourceUnavailableError(f"未在 {self.home_dir / 'sessions'} 找到 Kimi Code wire.jsonl")

        best = max(files, key=lambda f: self._safe_mtime(f))
        switch = False
        if self.path is None:
            switch = True
        elif self.path != best:
            switch = (not self.path.exists()) or (not self._active_turn and self._safe_mtime(best) - self._safe_mtime(self.path) > 3.0)
        if switch:
            self.path = best
            self.tail = IncrementalTail(best)
            self.state = "idle"
            self.action = ""
            self.detail = ""
            self.last_ts = None
            self._active_turn = False
            self.thinking_effort = ""
            self.fallback_model_id = ""
            self.last_usage_input = None
            self._ws_ctx_value = None
            self._http_ctx_value = None
            self._ws_ctx_last_seen = 0.0
        return best

    @staticmethod
    def _safe_mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    def _handle_wire_obj(self, obj: dict) -> None:
        t = obj.get("type")
        ts = to_epoch_seconds(obj.get("time"))
        if ts is not None:
            self.last_ts = ts if self.last_ts is None else max(self.last_ts, ts)

        if t == "profile.bind":
            if obj.get("thinkingEffort"):
                self.thinking_effort = str(obj["thinkingEffort"])
            if obj.get("modelAlias"):
                self.fallback_model_id = str(obj["modelAlias"])
            return

        if t == "config.update":
            eff = obj.get("thinkingEffort") or obj.get("thinkingLevel")
            if eff:
                self.thinking_effort = str(eff)
            if obj.get("modelAlias") or obj.get("model"):
                self.fallback_model_id = str(obj.get("modelAlias") or obj.get("model"))
            return

        if t == "usage.record":
            if obj.get("model"):
                self.fallback_model_id = str(obj.get("model")) or self.fallback_model_id
            u = obj.get("usage") or {}
            if obj.get("usageScope") == "turn" and isinstance(u, dict):
                vals = [u.get(k) or 0 for k in ("inputOther", "inputCacheRead", "inputCacheCreation")]
                if all(isinstance(v, (int, float)) for v in vals):
                    self.last_usage_input = int(sum(vals))
            return

        if t == "turn.prompt":
            self._active_turn = True
            self.state = "running"
            self.action = ""
            self.detail = ""
            return

        if t in ("turn.cancel", "prompt.aborted"):
            self._active_turn = False
            self.state = "idle"
            self.action = "休息中"
            self.detail = ""
            return

        if t == "turn.ended":
            self._active_turn = False
            reason = str(obj.get("reason") or "").lower()
            if reason == "completed":
                self.state = "success"
                self.detail = clean_whitespace(str(obj.get("reason") or ""))
                if not self.action:
                    self.action = "已完成本轮任务"
            elif reason in ("error", "failed", "failure"):
                self.state = "error"
                self.detail = clean_whitespace(str(obj.get("error") or obj.get("message") or "turn failed"))
                if not self.action:
                    self.action = self.detail
            else:
                self.state = "idle"
                self.action = "休息中"
            return

        if t == "context.append_loop_event":
            ev = obj.get("event") or {}
            if not isinstance(ev, dict):
                return
            et = ev.get("type")
            if et == "step.begin":
                self._active_turn = True
                self.state = "running"
                self.action = ""
                self.detail = ""
            elif et == "tool.call":
                self._active_turn = True
                self.state = "running"
                action, detail = describe_tool_call(ev.get("name") or "", ev.get("args"), ev.get("display"))
                self.action = action
                self.detail = detail

    def poll(self) -> dict:
        path = self._resolve_wire()
        self.source_label = path.parent.parent.parent.parent.name[:12] or "Kimi Code"
        try:
            lines = self.tail.read_new_lines() if self.tail else []
        except OSError as e:
            raise SourceUnavailableError(f"读取 Kimi wire.jsonl 失败: {e}") from e

        for line in lines:
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                self._handle_wire_obj(obj)

        if self.last_ts is None:
            self.last_ts = self._safe_mtime(path)

        if self.state == "idle" and not self.action:
            self.action = "休息中"
        out = make_status(self.state, self.action, self.detail, self.last_ts)
        fallback = {
            "model_id": self.fallback_model_id,
            "thinking_effort": self.thinking_effort,
            "context_used": self.last_usage_input,
        }
        http_cu, http_cm = None, None
        if self._runtime_reader is not None:
            try:
                info = self._runtime_reader.fetch(path.parents[2].name, fallback, allow_input_fallback=False)
                model_fields = {k: v for k, v in info.items() if k not in ("context_used", "context_max")}
                out.update(model_fields)
                if info.get("context_used") is not None and info.get("context_max"):
                    http_cu, http_cm = int(info["context_used"]), int(info["context_max"])
                    self._http_ctx_value = (http_cu, http_cm)
            except Exception:
                out.update({
                    "model_id": fallback["model_id"],
                    "model_display": fallback["model_id"],
                    "thinking_effort": fallback["thinking_effort"],
                })
            if self.detect_permission:
                perm = self._runtime_reader.fetch_pending_approval(path.parents[2].name)
                if perm is not None and perm.get("pending"):
                    out["state"] = "permission"
                    out["action"] = perm["action"]
                    out["detail"] = perm["detail"]
                    if perm.get("created_at"):
                        out["updated_at"] = perm["created_at"]
        else:
            out["model_id"] = fallback["model_id"]
            out["thinking_effort"] = fallback["thinking_effort"]

        if self._ws is not None:
            sid = path.parents[2].name
            self._ws.set_session(sid)
            snap = self._ws.get_snapshot()
            if snap.get("connected"):
                age_a = snap.get("agent_age")
                if age_a is not None and age_a < 180:
                    wm, wt = snap.get("model"), snap.get("thinking")
                    if wm:
                        out["model_id"] = wm
                        disp = self._runtime_reader.display_name_for(wm) if self._runtime_reader is not None else ""
                        if disp:
                            out["model_display"] = disp
                    if wt:
                        out["thinking_effort"] = wt
            cu, cm = snap.get("context_tokens"), snap.get("max_context_tokens")
            if cu is not None and cm:
                # Keep last WS value sticky while session idle (context frames only arrive on change).
                self._ws_ctx_value = (int(cu), int(cm))
                self._ws_ctx_last_seen = time.monotonic()

        ws_recent = (time.monotonic() - self._ws_ctx_last_seen) < 30.0
        if self._ws_ctx_value is not None and ws_recent:
            out["context_used"], out["context_max"] = self._ws_ctx_value
            out["context_source"] = "Kimi 实时推送（WebSocket）"
        elif self._http_ctx_value is not None:
            out["context_used"], out["context_max"] = self._http_ctx_value
            out["context_source"] = "本地 context/summary"
        else:
            out["context_used"] = self.last_usage_input
            out["context_max"] = out.get("context_max") or fallback.get("context_max")
        return out
