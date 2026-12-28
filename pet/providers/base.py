from abc import ABC, abstractmethod
from datetime import datetime
import time


class SourceUnavailableError(RuntimeError):
    pass


STATE_MAP_DEFAULT = {
    "idle": "idle", "wait": "idle", "waiting": "idle", "ready": "idle",
    "pending": "idle", "空闲": "idle", "等待": "idle", "等待中": "idle", "空闲中": "idle",
    "running": "running", "run": "running", "in_progress": "running", "processing": "running",
    "busy": "running", "working": "running", "active": "running",
    "运行中": "running", "进行中": "running", "正在运行": "running", "正在工作": "running", "处理中": "running",
    "success": "success", "succeeded": "success", "done": "success", "completed": "success",
    "complete": "success", "finished": "success", "ok": "success",
    "已完成": "success", "完成": "success", "成功": "success", "已结束": "success",
    "error": "error", "failed": "error", "fail": "error", "failure": "error", "exception": "error",
    "出错": "error", "失败": "error", "错误": "error", "异常": "error",
    "stale": "stale", "offline": "stale", "disconnected": "stale", "timeout": "stale",
    "已断开": "stale", "断开": "stale", "离线": "stale", "超时": "stale",
    "permission": "permission", "approval": "permission", "pending_approval": "permission",
    "需要授权": "permission", "待授权": "permission", "授权中": "permission",
}


def normalize_state(value, state_map: dict | None = None, default: str = "idle") -> str:
    if value is None:
        return default
    s = str(value).strip()
    if state_map:
        for k, v in state_map.items():
            if str(k).lower() == s.lower():
                s2 = str(v).strip().lower()
                return STATE_MAP_DEFAULT.get(s2, s2 if s2 in ("idle", "running", "success", "error", "stale", "permission") else default)
    return STATE_MAP_DEFAULT.get(s.lower(), default)


def to_epoch_seconds(ts) -> float | None:
    if ts is None or ts == "":
        return None
    if isinstance(ts, bool):
        return None
    if isinstance(ts, (int, float)):
        val = float(ts)
        if val > 1e11:
            val /= 1000.0
        return val if val > 0 else None
    s = str(ts).strip()
    if not s:
        return None
    try:
        val = float(s)
        if val > 1e11:
            val /= 1000.0
        return val if val > 0 else None
    except ValueError:
        pass
    iso = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            return dt.astimezone().timestamp()
        return dt.timestamp()
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S,%f", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(s, fmt).astimezone().timestamp()
            except ValueError:
                continue
    return None


def get_dotted(data: dict, key_path: str):
    if not key_path:
        return None
    cur = data
    for part in str(key_path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


class StatusProvider(ABC):
    is_demo = False
    source_label = "status"

    @abstractmethod
    def poll(self) -> dict:
        """返回 {"state": ..., "action": ..., "detail": ..., "updated_at": ...}"""

    def close(self) -> None:
        pass


def make_status(state: str, action: str = "", detail: str = "", updated_at=None) -> dict:
    return {
        "state": state,
        "action": action or "",
        "detail": detail or "",
        "updated_at": updated_at if updated_at is not None else time.time(),
    }
