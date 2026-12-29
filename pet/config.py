import copy
import ctypes
import json
import os
from pathlib import Path
import shutil
import sys

DEFAULT_CONFIG = {
    "window": {
        "scale": 1.0,
        "min_scale": 0.5,
        "max_scale": 2.0,
        "always_on_top": True,
        "show_panel": True,
        "base_width": 400,
        "character_height": 380,
    },
    "poll_interval_ms": 2000,
    "stale_timeout_seconds": 15,
    "stale_timeout_states": ["running"],
    "source": {
        "type": "kimi_wire",
        "path": "",
        "state_field": "state",
        "action_field": "action",
        "detail_field": "detail",
        "updated_at_field": "updated_at",
        "state_map": {},
        "rules": [],
    },
    "image": {
        "source_path": "",
        "method": "auto",
        "padding": 8,
        "bg_threshold": 32,
    },
    "phone": {
        "enabled": False,
        "require_paired": True,
        "client_id": "",
        "access_token": "",
        "phone_instance_id": "",
        "resync_seconds": 30,
        "device_name": "",
        "service_uuid": "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c01",
        "state_char_uuid": "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c02",
        "context_interval_ms": 0,
        "context_min_delta_pct": 1,
        "idle_context_interval_ms": 0,
        "idle_context_min_delta_pct": 1,
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def bundle_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _in_meipass(d: Path) -> bool:
    if not (getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")):
        return False
    mp = Path(sys._MEIPASS)
    return d == mp or mp in d.parents


def writable_dir(preferred: Path | None = None) -> Path:
    candidates = []
    if preferred is not None:
        candidates.append(preferred)
    candidates.append(app_dir())
    for d in candidates:
        if _in_meipass(d):
            continue
        try:
            d.mkdir(parents=True, exist_ok=True)
            test = d / ".write_test"
            test.write_text("ok", encoding="utf-8")
            test.unlink()
            return d
        except OSError:
            continue
    fallback = Path(os.environ.get("APPDATA", str(Path.home()))) / "DesktopPet"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def real_desktop_dir() -> Path:
    if sys.platform == "win32":
        try:
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
                return Path(buf.value).resolve()
        except Exception:
            pass
    return (Path.home() / "Desktop").resolve()


def runtime_data_dir(exe_dir: Path | None = None, appdata: str | Path | None = None, desktop_dir: Path | None = None) -> Path:
    """exe 放在桌面根目录时，把配置/日志/立绘收纳到 %APPDATA%\\DesktopPet；其他目录保持便携在 exe 同级。"""
    exe = Path(exe_dir or app_dir()).resolve()
    desk = Path(desktop_dir or real_desktop_dir()).resolve()
    if exe == desk:
        ad = Path(appdata) if appdata else Path(os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"))
        return ad / "DesktopPet"
    return exe


def migrate_desktop_runtime_files(exe_dir: Path, data_dir: Path, desktop_dir: Path | None = None) -> None:
    """把桌面上残留的 config.json / window_state.json 搬到 data_dir，清掉旧日志和生成过的立绘缓存。"""
    exe_d = Path(exe_dir).resolve()
    desk = Path(desktop_dir).resolve() if desktop_dir else real_desktop_dir()
    if exe_d != desk:
        return
    data = Path(data_dir)
    try:
        data.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    for name in ("config.json", "window_state.json"):
        old_f = exe_d / name
        new_f = data / name
        try:
            if old_f.exists():
                if not new_f.exists():
                    shutil.copy2(old_f, new_f)
                old_f.unlink()
        except OSError:
            pass
    old_log = exe_d / "desktop_pet.log"
    if old_log.exists():
        try:
            old_log.unlink()
        except OSError:
            pass
    assets_dir = exe_d / "assets"
    if assets_dir.is_dir():
        known = {"pet.png", "pet_work.png", "pet_rest.png", "app.ico", ".write_probe"}
        try:
            for item in list(assets_dir.iterdir()):
                if item.is_file() and item.name in known:
                    try:
                        item.unlink()
                    except OSError:
                        pass
            if not any(assets_dir.iterdir()):
                assets_dir.rmdir()
        except OSError:
            pass


def resolve_config_path(cli_path: str | None) -> Path:
    if cli_path:
        return Path(cli_path).expanduser().resolve()
    rdir = runtime_data_dir()
    candidate = rdir / "config.json"
    if candidate.exists() and not _in_meipass(candidate):
        return candidate
    if not getattr(sys, "frozen", False):
        for base in (app_dir(), Path.cwd()):
            c = base / "config.json"
            if c.exists() and not _in_meipass(c):
                return c
    return candidate


def load_config(cli_path: str | None = None) -> tuple[dict, Path]:
    cfg_path = resolve_config_path(cli_path)
    data = {}
    bundled_cfg = bundle_dir() / "config.json"
    if bundled_cfg.exists():
        try:
            data = json.loads(bundled_cfg.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            data = {}
    if cfg_path.exists():
        data = deep_merge(data, json.loads(cfg_path.read_text(encoding="utf-8-sig")))
    else:
        try:
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            if not _in_meipass(cfg_path.parent):
                cfg_path.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    cfg = deep_merge(DEFAULT_CONFIG, data)
    cfg["_config_path"] = str(cfg_path)
    return cfg, cfg_path


def window_state_path(cfg: dict, cfg_path: Path) -> Path:
    wdir = writable_dir(runtime_data_dir())
    return wdir / "window_state.json"


def load_window_state(path: Path) -> dict:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    return {}


def save_window_state(path: Path, state: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass
