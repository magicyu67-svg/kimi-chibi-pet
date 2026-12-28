from pathlib import Path

from .base import StatusProvider, SourceUnavailableError, normalize_state, to_epoch_seconds
from .demo_provider import DemoProvider
from .json_provider import JsonFileProvider
from .kimi_wire_provider import KimiWireProvider
from .log_provider import LogProvider


def create_provider(source_cfg: dict, base_dir: str | Path) -> StatusProvider:
    stype = str(source_cfg.get("type", "json")).lower()
    if stype == "json":
        return JsonFileProvider(source_cfg, base_dir)
    if stype == "log":
        return LogProvider(source_cfg, base_dir)
    if stype in ("kimi_wire", "kimi", "kimi_log"):
        return KimiWireProvider(source_cfg, base_dir)
    if stype == "demo":
        return DemoProvider(source_cfg.get("initial_phase"))
    raise ValueError(f"不支持的数据源类型: {stype!r}（可选 json / log / kimi_wire / demo）")


__all__ = [
    "StatusProvider",
    "SourceUnavailableError",
    "normalize_state",
    "to_epoch_seconds",
    "create_provider",
    "DemoProvider",
    "JsonFileProvider",
    "LogProvider",
    "KimiWireProvider",
]
