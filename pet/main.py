import argparse
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import time

from .config import (
    bundle_dir,
    load_config,
    window_state_path,
    writable_dir,
)
from .image_prep import ensure_all_sprites
from .monitor import StatusMonitor

log = logging.getLogger(__name__)


def _setup_logging(cfg_dir: Path, verbose: bool = False) -> Path:
    log_dir = writable_dir(cfg_dir)
    log_file = log_dir / "desktop_pet.log"
    handlers = [
        RotatingFileHandler(log_file, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8"),
    ]
    if verbose:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO if not verbose else logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    return log_file


def _activate_existing_pet_window() -> None:
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, lp):
        n = u32.GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value == "Kimi 桌面宠物":
                u32.ShowWindow(hwnd, 9)
                u32.SetForegroundWindow(hwnd)
                return False
        return True

    u32.EnumWindows(CB(cb), 0)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="Q 版角色桌面宠物（Kimi Code / JSON / 日志状态联动）")
    parser.add_argument("--config", default=None, help="config.json 路径（默认读取 exe 同级或项目根目录的 config.json）")
    parser.add_argument("--demo", action="store_true", help="启动即进入演示模式（卡片标注“演示”）")
    parser.add_argument("--demo-phase", choices=["idle", "running", "success", "error", "stale", "permission"], default=None,
                        help="在演示模式下直接跳到指定状态")
    parser.add_argument("--reprep", action="store_true", help="强制重新抠图并裁边")
    parser.add_argument("--self-test", action="store_true", help="离屏自检模式：验证初始化与图片后自动退出（返回码 0）")
    parser.add_argument("--screenshot-dir", default=None, help="配合 --self-test 导出各状态预览截图到目录")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtCore import QEventLoop, QLockFile, QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])

    lock = None
    if not args.self_test:
        lock_dir = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / "DesktopPet"
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(lock_dir / "desktop_pet.lock"))
        lock.setStaleLockTime(10000)
        if not lock.tryLock(120):
            _activate_existing_pet_window()
            lock = None
            return 0

    try:
        from .config import app_dir, runtime_data_dir, migrate_desktop_runtime_files, _in_meipass
        rdir = runtime_data_dir()
        if not args.self_test:
            migrate_desktop_runtime_files(app_dir(), rdir)
        cfg, cfg_path = load_config(args.config)
    except Exception as e:
        if lock is not None:
            lock.unlock()
        print(f"读取配置文件失败: {e}", file=sys.stderr)
        return 2

    if lock is not None:
        app._instance_lock = lock
        app.aboutToQuit.connect(lock.unlock)

    base_dir = cfg_path.parent if (cfg_path.exists() and not _in_meipass(cfg_path.parent)) else rdir
    log_file = _setup_logging(rdir, args.verbose)
    def _log_excepthook(exc_type, exc_value, exc_tb):
        log.error("未捕获异常 (Qt slot/paint 等): ", exc_info=(exc_type, exc_value, exc_tb))
        if args.verbose:
            sys.__excepthook__(exc_type, exc_value, exc_tb)
    sys.excepthook = _log_excepthook
    try:
        import threading
        threading.excepthook = lambda a: _log_excepthook(a.exc_type, a.exc_value, a.exc_traceback)
    except Exception:
        pass
    log.info("启动参数: %s", args)

    try:
        sprites = ensure_all_sprites(cfg.get("image", {}), base_dir, force=args.reprep)
        cutout = sprites["success"]
    except Exception as e:
        if lock is not None:
            lock.unlock()
        log.exception("图片预处理失败")
        print(f"图片抠图/预处理失败: {e}\n可尝试运行 python tools/prepare_image.py --method floodfill 或检查 --reprep 日志: {log_file}", file=sys.stderr)
        return 3

    app.setApplicationName("DesktopPet")
    app.setQuitOnLastWindowClosed(False)

    icon_candidates = [cutout.parent / "app.ico", bundle_dir() / "assets" / "app.ico"]
    icon_path = next((p for p in icon_candidates if p.exists()), None)

    src_cfg = cfg.get("source", {})
    stype = str(src_cfg.get("type", "json")).lower()
    default_timeout = 0.0 if stype in ("kimi_wire", "kimi", "kimi_log") else float(cfg.get("stale_timeout_seconds", 15))
    timeout_s = float(src_cfg.get("stale_timeout_seconds", default_timeout))
    timeout_states = src_cfg.get("stale_timeout_states", cfg.get("stale_timeout_states", ["running"]))
    monitor = StatusMonitor(
        src_cfg,
        base_dir=base_dir,
        poll_interval_ms=int(cfg.get("poll_interval_ms", 2000)),
        timeout_seconds=timeout_s,
        timeout_states=timeout_states,
    )

    from .window import PetWindow
    state_file = window_state_path(cfg, cfg_path)
    if args.self_test:
        import tempfile
        state_file = Path(tempfile.gettempdir()) / f"desktop_pet_selftest_ws_{os.getpid()}.json"
    try:
        window = PetWindow(
            cfg=cfg,
            cfg_path=cfg_path,
            sprites=sprites,
            monitor=monitor,
            state_path=state_file,
            icon_path=icon_path,
        )
    except Exception as e:
        if lock is not None:
            lock.unlock()
        log.exception("窗口初始化失败")
        print(f"窗口初始化失败: {e}", file=sys.stderr)
        return 4

    if args.demo or args.demo_phase:
        monitor.set_demo(True)
        if args.demo_phase:
            monitor.jump_demo_phase(args.demo_phase)

    window.show()
    if not args.self_test:
        QTimer.singleShot(450, window.ensure_dwm_reveal)
    phone_link = None
    if not args.self_test:
        from .phone_link import PhoneLink
        phone_cfg = dict(cfg.get("phone", {}))
        phone_cfg["_config_path"] = str(cfg_path)
        phone_link = PhoneLink(phone_cfg)
        window.phone_link = phone_link
        window.phone_status.connect(phone_link.submit)
        phone_link.start()
        app.aboutToQuit.connect(phone_link.stop)

    if args.self_test and args.screenshot_dir:
        monitor.set_demo(True)
    monitor.start()
    app.aboutToQuit.connect(monitor.stop)

    if args.self_test:
        shot_dir = Path(args.screenshot_dir) if args.screenshot_dir else None
        if shot_dir:
            shot_dir.mkdir(parents=True, exist_ok=True)

        def pump(ms: int) -> None:
            loop = QEventLoop()
            QTimer.singleShot(ms, loop.quit)
            loop.exec()

        pump(300)
        if any(p.isNull() for p in window.sprites.values()):
            print("SELF_TEST_FAIL: null pixmap", file=sys.stderr)
            window.quit_app()
            return 5

        if shot_dir:
            window.set_always_on_top(False)
            phases = ["idle", "running", "success", "error", "stale"]
            for ph in phases:
                monitor.jump_demo_phase(ph)
                pump(900 if ph == "running" else 350)
                shot = window.grab()
                ok = shot.save(str(shot_dir / f"state_{ph}.png"))
                log.info("截图 %s -> %s", ph, ok)

        print(f"SELF_TEST_OK cutout={cutout} size={cutout.stat().st_size} log={log_file}")
        window.quit_app()
        try:
            state_file.unlink(missing_ok=True)
        except OSError:
            pass
        return 0

    return app.exec()
