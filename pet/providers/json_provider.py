import json
import time
from pathlib import Path

from .base import (
    SourceUnavailableError,
    StatusProvider,
    get_dotted,
    make_status,
    normalize_state,
    to_epoch_seconds,
)


class JsonFileProvider(StatusProvider):
    def __init__(self, cfg: dict, base_dir: str | Path):
        self.cfg = cfg
        p = Path(cfg.get("path", "status.json")).expanduser()
        self.path = p if p.is_absolute() else (Path(base_dir) / p)
        self.source_label = str(self.path)
        self.state_field = cfg.get("state_field", "state")
        self.action_field = cfg.get("action_field", "action")
        self.detail_field = cfg.get("detail_field", "detail")
        self.updated_at_field = cfg.get("updated_at_field", "updated_at")
        self.state_map = cfg.get("state_map") or {}
        self.default_state = cfg.get("default_state", "idle")
        self._last_good: dict | None = None
        self._last_mtime = None

    def poll(self) -> dict:
        if not self.path.exists():
            raise SourceUnavailableError(f"状态 JSON 不存在: {self.path}")
        try:
            mtime = self.path.stat().st_mtime
            raw = self.path.read_text(encoding="utf-8-sig")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("JSON 根节点不是对象")
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as e:
            if self._last_good is not None:
                return dict(self._last_good)
            raise SourceUnavailableError(f"状态 JSON 暂不可解析（可能正在写入）: {e}") from e
        except OSError as e:
            raise SourceUnavailableError(f"读取状态 JSON 失败: {e}") from e

        self._last_mtime = mtime
        state = normalize_state(get_dotted(data, self.state_field), self.state_map, self.default_state)
        action = get_dotted(data, self.action_field)
        detail = get_dotted(data, self.detail_field)
        ts_raw = get_dotted(data, self.updated_at_field)
        ts = to_epoch_seconds(ts_raw)
        if ts is None:
            ts = mtime
        out = make_status(
            state,
            "" if action is None else str(action),
            "" if detail is None else str(detail),
            ts,
        )
        for key in ("model_id", "model_display", "thinking_effort", "context_used", "context_max"):
            if key in data:
                out[key] = data[key]
        self._last_good = out
        return dict(out)
