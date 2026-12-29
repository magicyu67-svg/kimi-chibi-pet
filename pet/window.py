import ctypes
from ctypes import wintypes
import logging
import math
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCursor,
    QIcon,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QSystemTrayIcon, QToolTip, QWidget

from .card import compute_card_layout, draw_bubble, draw_card, smooth_ring_ratio, accept_context_target
from .config import load_window_state, save_window_state
from .particles import ParticleField

log = logging.getLogger(__name__)

WS_EX_TRANSPARENT = 0x00000020
GWL_EXSTYLE = -20

if sys.platform == "win32":
    _u32 = ctypes.windll.user32
    _u32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.GetWindowLongPtrW.restype = ctypes.c_longlong
    _u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
    _u32.SetWindowLongPtrW.restype = ctypes.c_longlong
    _u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.ShowWindow.restype = wintypes.BOOL
    _u32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    try:
        _wts = ctypes.windll.wtsapi32
        _wts.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
        _wts.WTSRegisterSessionNotification.restype = wintypes.BOOL
    except Exception:
        _wts = None
else:
    _wts = None

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_UNLOCK = 0x0008
WM_POWERBROADCAST = 0x0218
WM_DISPLAYCHANGE = 0x007E
POWER_RESUME_WPARAMS = (0x0007, 0x0012)


def _apply_win_click_through(hwnd: int, enable: bool) -> None:
    if sys.platform != "win32":
        return
    try:
        ex = _u32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        new_ex = (ex | WS_EX_TRANSPARENT) if enable else (ex & ~WS_EX_TRANSPARENT)
        if new_ex != ex:
            _u32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_ex)
            _u32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    except Exception as e:
        log.debug("切换点击穿透失败: %s", e)

BASE_W = 400.0
CHAR_BOTTOM = 430.0
CARD_RECT = QRectF(20.0, 436.0, 360.0, 124.0)
CARD_RECT_TOP = QRectF(20.0, 10.0, 360.0, 124.0)
H_WITH_CARD = 568.0
H_NO_CARD = 436.0
H_CARD_ONLY = 138.0


def apply_manual_rest(status: dict, enabled: bool) -> dict:
    disp = dict(status)
    if enabled and disp.get("state") in ("success", "idle"):
        disp["state"] = "idle"
        disp["main_text"] = "休息中"
        disp["action_changed"] = False
        disp["tooltip"] = (disp.get("tooltip") or "") + "\n（手动休息模式：新任务开始后自动恢复）"
    return disp


class PetWindow(QWidget):
    phone_status = Signal(dict)
    def __init__(self, cfg: dict, cfg_path: Path, sprites: dict, monitor, state_path: Path, icon_path: Path | None = None):
        super().__init__()
        self.cfg = cfg
        self.wcfg = cfg.get("window", {})
        self.cfg_path = cfg_path
        self.sprite_paths = dict(sprites)
        self.cutout_path = Path(sprites["success"])
        self.monitor = monitor
        self.state_path = state_path

        self.min_scale = float(self.wcfg.get("min_scale", 0.5))
        self.max_scale = float(self.wcfg.get("max_scale", 2.0))
        saved = load_window_state(state_path)

        self.scale_factor = min(self.max_scale, max(self.min_scale, float(saved.get("scale", self.wcfg.get("scale", 1.0)))))
        self.always_on_top = bool(saved.get("always_on_top", self.wcfg.get("always_on_top", True)))
        self.panel_visible = bool(saved.get("panel_visible", self.wcfg.get("show_panel", True)))
        self.char_visible = bool(saved.get("char_visible", True))
        if not self.char_visible and not self.panel_visible:
            self.panel_visible = True
        self.anim_enabled = True
        self._force_quit = False
        self._tray_hint_shown = False

        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setWindowTitle("Kimi 桌面宠物")

        self.sprites = {k: QPixmap(str(v)) for k, v in self.sprite_paths.items()}
        if any(p.isNull() for p in self.sprites.values()):
            raise RuntimeError(f"无法加载立绘图片: {self.sprite_paths}")
        self._alphas = {}
        self._fit_sizes = {}
        for k, pm in self.sprites.items():
            self._alphas[k] = np.asarray(Image.open(str(self.sprite_paths[k])).convert("RGBA"))[..., 3]
            fit = pm.size()
            fit.scale(QSize(370, int(self.wcfg.get("character_height", 380))), Qt.AspectRatioMode.KeepAspectRatio)
            self._fit_sizes[k] = (float(fit.width()), float(fit.height()))
        self.base_w, self.base_h = self._fit_sizes["success"]

        self.particles = ParticleField()
        self.manual_rest = False
        self.phone_link = None
        self.status = {
            "state": "idle",
            "main_text": "休息中",
            "updated_str": time.strftime("%H:%M:%S"),
            "tooltip": "休息中",
            "demo": bool(getattr(self.monitor, "demo_forced", False)),
            "is_stale": False,
        }
        self._raw_status = dict(self.status)
        self.t0 = time.monotonic()
        self._last_tick = self.t0
        self.jump_t0: float | None = None
        self.shake_t0: float | None = None
        self.poke_t0: float | None = None
        self._fade_t0: float | None = None
        self._prev_sprite_key: str | None = None
        self.FADE_SECONDS = 0.22
        self.bubble_text = ""
        self.bubble_error = False
        self.bubble_until = 0.0

        self._press_global: QPoint | None = None
        self._win_pos_start = QPoint()
        self._drag_moved = False

        self._ct_applied: bool | None = None
        self._tip_zone: str | None = None
        self._tip_since = 0.0
        self._tip_visible = False
        self._tip_text = ""
        self._tip_last_pos = QPoint()
        self._ring_ratio_smooth: float | None = None
        self._ring_target: float | None = None
        self._menu_open = False
        self.setToolTip(" ")
        self._wts_hwnd = 0
        self._wake_refresh_scheduled = False

        icon = QIcon(str(icon_path)) if icon_path and Path(icon_path).exists() else QIcon(self.sprites["success"])
        self.setWindowIcon(icon)
        self._icon = icon

        self._apply_window_size()
        if "x" in saved and "y" in saved:
            self.move(int(saved["x"]), int(saved["y"]))
        else:
            self._move_default_position()
        self._ensure_on_screen()

        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

        self.monitor.updated.connect(self.on_status)
        self._init_tray()

    def ensure_dwm_reveal(self) -> None:
        """Restore layered-window presentation using Qt hide/show only (raw Win32 ShowWindow freezes Qt's screen flush)."""
        if not self.isVisible():
            return
        self.hide()
        self.show()
        if self.always_on_top:
            self.raise_()
        self.update()

    def _init_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._icon, self)
        self.tray.setToolTip("Kimi 桌面宠物")
        menu = QMenu()
        self._tray_menu = menu
        self._populate_menu(menu)
        menu.aboutToShow.connect(lambda: self._populate_menu(menu))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.toggle_window_visible()

    def toggle_window_visible(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()

    def quit_app(self) -> None:
        self._force_quit = True
        self.save_state()
        self.timer.stop()
        self.monitor.stop()
        self.tray.hide()
        QApplication.instance().quit()

    def closeEvent(self, event) -> None:
        if self._force_quit:
            event.accept()
        else:
            event.ignore()
            self.hide()
            self._notify_tray_once()

    def _notify_tray_once(self) -> None:
        if not self._tray_hint_shown and QSystemTrayIcon.isSystemTrayAvailable():
            self._tray_hint_shown = True
            try:
                self.tray.showMessage("Kimi 桌面宠物", "已最小化到系统托盘，双击托盘图标可重新显示。", self._icon, 3000)
            except Exception:
                pass

    def _populate_menu(self, menu: QMenu) -> QMenu:
        menu.clear()
        menu.setStyleSheet(
            "QMenu { background-color: #1B2242; color: #ECE8FF; border: 1px solid #A896E8; border-radius: 8px; padding: 6px; }"
            "QMenu::item { padding: 6px 22px 6px 24px; border-radius: 5px; }"
            "QMenu::item:selected { background-color: #363F74; color: #FFFFFF; }"
            "QMenu::separator { height: 1px; background: #3B457A; margin: 5px 8px; }"
        )
        act_char = menu.addAction("隐藏人物" if self.char_visible else "显示人物")
        act_char.triggered.connect(lambda: self.set_char_visible(not self.char_visible))
        act_panel = menu.addAction("隐藏状态面板" if self.panel_visible else "显示状态面板")
        act_panel.triggered.connect(lambda: self.set_panel_visible(not self.panel_visible))
        act_rest = menu.addAction("切换到休息模式（新任务自动恢复）")
        act_rest.setCheckable(True)
        act_rest.setChecked(self.manual_rest)
        act_rest.setEnabled(self.manual_rest or self._raw_status.get("state") in ("success", "idle"))
        act_rest.toggled.connect(self.set_manual_rest)
        act_hide = menu.addAction("隐藏到系统托盘")
        act_hide.triggered.connect(self.hide)
        menu.addSeparator()

        act_top = menu.addAction("置顶开关（始终置顶）")
        act_top.setCheckable(True)
        act_top.setChecked(self.always_on_top)
        act_top.toggled.connect(self.set_always_on_top)

        act_anim = menu.addAction("暂停动画" if self.anim_enabled else "开始动画")
        act_anim.triggered.connect(lambda: self.set_anim_enabled(not self.anim_enabled))

        act_demo = menu.addAction("演示模式（卡片标注“演示”）")
        act_demo.setCheckable(True)
        act_demo.setChecked(bool(self.monitor.demo_forced))
        act_demo.toggled.connect(self.monitor.set_demo)

        sub = menu.addMenu("单独测试状态")
        sub.setStyleSheet(menu.styleSheet())
        sub.addAction("测试需要授权（演示：我没权限）").triggered.connect(lambda: self.monitor.jump_demo_phase("permission"))
        sub.addAction("测试 error（测试未通过）").triggered.connect(lambda: self.monitor.jump_demo_phase("error"))
        sub.addAction("测试休息中（模拟数据源未上报）").triggered.connect(lambda: self.monitor.jump_demo_phase("stale"))
        sub.addAction("恢复自动演示循环").triggered.connect(self._demo_clear_manual)

        menu.addSeparator()
        if self.phone_link is not None and self.phone_link.enabled:
            menu.addAction("配对新手机（60 秒）").triggered.connect(self.request_phone_pairing)
        menu.addSeparator()
        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self.quit_app)
        return menu

    def request_phone_pairing(self) -> None:
        if self.phone_link is None:
            return
        code, ok = QInputDialog.getText(self, "手机配对", "输入手机显示的 6 位配对码：")
        code = code.strip()
        if not ok:
            return
        if len(code) != 6 or not code.isdigit():
            self.tray.showMessage("手机配对", "配对码应为 6 位数字。", self._icon, 3000)
            return
        self.phone_link.request_pairing(code)
        try:
            self.tray.showMessage("手机配对", "正在验证配对码并连接手机。", self._icon, 3000)
        except Exception:
            pass

    def _demo_clear_manual(self) -> None:
        dp = getattr(self.monitor, "_demo_provider", None)
        if dp is not None:
            dp.clear_manual()
        self.monitor.set_demo(True)
        self.monitor.poll_once()

    def contextMenuEvent(self, event) -> None:
        self._menu_open = True
        self._hide_tip_now()
        menu = self._populate_menu(QMenu(self))
        try:
            menu.exec(event.globalPos())
        finally:
            self._menu_open = False
            menu.deleteLater()

    def set_panel_visible(self, visible: bool) -> None:
        visible = bool(visible)
        if not visible and not self.char_visible:
            return
        self.panel_visible = visible
        self._apply_window_size()
        self.save_state()
        self.update()

    def set_char_visible(self, visible: bool) -> None:
        self.poke_t0 = None
        self.char_visible = bool(visible)
        if not self.char_visible and not self.panel_visible:
            self.panel_visible = True
        if not self.char_visible:
            self.particles.clear()
            self.bubble_until = 0.0
        self._apply_window_size()
        self.save_state()
        self.update()

    def _card_rect(self) -> QRectF:
        return CARD_RECT if self.char_visible else CARD_RECT_TOP

    def set_always_on_top(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self.always_on_top == enabled:
            return
        self.always_on_top = enabled
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.show()
        self.save_state()

    def set_anim_enabled(self, enabled: bool) -> None:
        self.anim_enabled = bool(enabled)
        if not self.anim_enabled:
            self.particles.clear()

    def _current_base_h(self) -> float:
        if not self.char_visible:
            return H_CARD_ONLY if self.panel_visible else H_NO_CARD
        return H_WITH_CARD if self.panel_visible else H_NO_CARD

    def _apply_window_size(self) -> None:
        old_anchor = QPoint(self.x() + self.width() // 2, self.y() + self.height()) if self.width() > 0 else None
        w = max(80, round(BASE_W * self.scale_factor))
        h = max(80, round(self._current_base_h() * self.scale_factor))
        self.resize(w, h)
        if old_anchor is not None:
            self.move(old_anchor.x() - self.width() // 2, old_anchor.y() - self.height())

    def _move_default_position(self) -> None:
        screen = QApplication.primaryScreen()
        if screen:
            ag = screen.availableGeometry()
            self.move(ag.right() - self.width() - 36, ag.bottom() - self.height() - 18)

    def _ensure_on_screen(self) -> None:
        pt = QPoint(self.x() + self.width() // 2, self.y() + self.height() // 2)
        screen = None
        for s in QApplication.screens():
            if s.availableGeometry().contains(pt):
                screen = s
                break
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        ag = screen.availableGeometry()
        max_x = max(ag.left(), ag.right() - self.width() + 1)
        max_y = max(ag.top(), ag.bottom() - self.height() + 1)
        nx = min(max(self.x(), ag.left()), max_x)
        ny = min(max(self.y(), ag.top()), max_y)
        if (nx, ny) != (self.x(), self.y()):
            self.move(nx, ny)

    def save_state(self) -> None:
        save_window_state(self.state_path, {
            "x": self.x(),
            "y": self.y(),
            "scale": round(self.scale_factor, 3),
            "always_on_top": self.always_on_top,
            "panel_visible": self.panel_visible,
            "char_visible": self.char_visible,
        })

    def set_manual_rest(self, enabled: bool) -> None:
        self.manual_rest = bool(enabled)
        if self.manual_rest:
            self.bubble_until = 0.0
            self.jump_t0 = None
        self._apply_status_view()

    def _apply_status_view(self) -> None:
        old_key = self._sprite_key()
        disp = apply_manual_rest(self._raw_status, self.manual_rest)
        self.status = disp
        new_key = self._sprite_key()
        if new_key != old_key and self.anim_enabled:
            self._prev_sprite_key = old_key
            self._fade_t0 = time.monotonic()
        else:
            self._prev_sprite_key = None
            self._fade_t0 = None
        self.update()
        self.phone_status.emit(dict(self.status))

    def _sprite_key(self) -> str:
        s = self.status.get("state", "idle")
        return s if s in self.sprites else "success"

    def on_status(self, data: dict) -> None:
        self._raw_status = dict(data)
        if data.get("context_ratio") is not None and self._ring_ratio_smooth is None:
            self._ring_ratio_smooth = data["context_ratio"]
            self._ring_target = data["context_ratio"]
        if data.get("state") in ("running", "permission"):
            self.manual_rest = False
        self._apply_status_view()
        if data.get("action_changed"):
            if self.status.get("state") == "success":
                now = time.monotonic()
                self.jump_t0 = now
                self.bubble_text = "完成啦！"
                self.bubble_error = False
                self.bubble_until = now + 5.0
            elif self.status.get("state") == "error":
                now = time.monotonic()
                self.shake_t0 = now
                self.bubble_text = "出了一点问题"
                self.bubble_error = True
                self.bubble_until = now + 5.0

    def _motion(self, t: float) -> tuple[float, float, float]:
        if not self.anim_enabled:
            return 0.0, 0.0, 1.0
        state = self.status.get("state", "idle")
        if state == "running":
            ph = math.sin(2 * math.pi * t / 1.7)
            return 0.0, ph * 4.5, 1.0 + 0.005 * ph
        ph = math.sin(2 * math.pi * t / 3.6)
        dx, dy, bs = 0.0, ph * 2.2, 1.0 + 0.012 * ph

        now = time.monotonic()
        if self.jump_t0 is not None and 0 <= now - self.jump_t0 < 1.0:
            u = ((now - self.jump_t0) % 0.5) / 0.5
            dy -= 22.0 * 4.0 * u * (1.0 - u)
        if self.shake_t0 is not None and 0 <= now - self.shake_t0 < 0.65:
            u = (now - self.shake_t0) / 0.65
            dx += 9.0 * (1.0 - u) * math.sin(u * 4.0 * math.pi)
        return dx, dy, bs

    def _draw_rect_for_key(self, key: str, t: float) -> QRectF:
        dx, dy, bs = self._motion(t)
        sx = sy = bs
        if self.poke_t0 is not None:
            if not self.anim_enabled:
                self.poke_t0 = None
            else:
                pe = time.monotonic() - self.poke_t0
                if 0 <= pe < 0.42:
                    u = pe / 0.42
                    dy -= 12.0 * 4.0 * u * (1.0 - u)
                    wob = math.sin(u * 3.0 * math.pi) * (1.0 - u)
                    sx = bs * (1.0 - 0.04 * wob)
                    sy = bs * (1.0 + 0.06 * wob)
                else:
                    self.poke_t0 = None
        bw, bh = self._fit_sizes.get(key, (self.base_w, self.base_h))
        w = bw * sx
        h = bh * sy
        cx = BASE_W / 2.0 + dx
        bottom = CHAR_BOTTOM + dy
        return QRectF(cx - w / 2.0, bottom - h, w, h)

    def _current_draw_rect(self, t: float) -> QRectF:
        return self._draw_rect_for_key(self._sprite_key(), t)

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - self._last_tick))
        self._last_tick = now
        t = now - self.t0
        active = (
            self.anim_enabled
            and self.status.get("state") == "running"
            and not self.status.get("is_stale")
            and self._press_global is None
        )
        self.particles.update(dt, active)
        if self.status.get("state") == "permission" and self.char_visible:
            self.bubble_text = "我没权限"
            self.bubble_error = True
            self.bubble_until = now + 1.0
        self._update_click_through()
        self._update_hover_tip()
        if self.status.get("context_ratio") is not None:
            self._ring_target = accept_context_target(self._ring_target, self.status["context_ratio"])
            self._ring_ratio_smooth = smooth_ring_ratio(self._ring_ratio_smooth, self._ring_target, dt)
            self.status["context_ratio_display"] = self._ring_ratio_smooth
        self.update()

    def _point_hittable(self, global_pt: QPoint) -> bool:
        lp = self.mapFromGlobal(global_pt)
        lx = lp.x() / self.scale_factor
        ly = lp.y() / self.scale_factor
        if self.panel_visible and self._card_rect().contains(QPointF(lx, ly)):
            return True
        if not self.char_visible:
            return False
        r = self._current_draw_rect(time.monotonic() - self.t0)
        if not r.contains(QPointF(lx, ly)):
            return False
        alpha_arr = self._alphas[self._sprite_key()]
        h, w = alpha_arr.shape
        ix = int((lx - r.left()) / max(1.0, r.width()) * w)
        iy = int((ly - r.top()) / max(1.0, r.height()) * h)
        if 0 <= ix < w and 0 <= iy < h:
            return bool(alpha_arr[iy, ix] > 24)
        return False

    def _update_click_through(self) -> None:
        hwnd = int(self.winId())
        if _wts is not None and self._wts_hwnd != hwnd:
            try:
                if _wts.WTSRegisterSessionNotification(hwnd, 0):
                    self._wts_hwnd = hwnd
            except Exception as e:
                log.debug("注册会话锁屏通知失败: %s", e)
        if not self.isVisible():
            return
        cursor_over = self._point_hittable(QCursor.pos())
        want_ct = not (cursor_over or self._press_global is not None)
        self._ct_applied = want_ct
        _apply_win_click_through(hwnd, want_ct)

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_UNLOCK:
                    self.schedule_wake_refresh("unlock")
                elif msg.message == WM_POWERBROADCAST and msg.wParam in POWER_RESUME_WPARAMS:
                    self.schedule_wake_refresh("resume")
                elif msg.message == WM_DISPLAYCHANGE:
                    self.schedule_wake_refresh("display")
            except Exception as e:
                log.debug("nativeEvent 处理异常: %s", e)
        return False, 0

    def schedule_wake_refresh(self, reason: str = "unlock") -> None:
        self._ct_applied = None
        try:
            self.monitor.poll_once()
        except Exception as e:
            log.debug("唤醒立即轮询失败: %s", e)
        if not self._wake_refresh_scheduled:
            self._wake_refresh_scheduled = True
            QTimer.singleShot(300, self.ensure_dwm_reveal)
            QTimer.singleShot(1100, self._finish_wake_refresh)

    def _finish_wake_refresh(self) -> None:
        self._wake_refresh_scheduled = False
        self.ensure_dwm_reveal()
        if self.always_on_top and self.isVisible():
            self.raise_()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        s = self.scale_factor
        p.scale(s, s)

        t = time.monotonic() - self.t0
        if self.char_visible:
            cur_key = self._sprite_key()
            cur_pm = self.sprites[cur_key]
            rect = self._current_draw_rect(t)
            if self._fade_t0 is not None and self._prev_sprite_key and self._prev_sprite_key != cur_key:
                k = (time.monotonic() - self._fade_t0) / self.FADE_SECONDS
                if 0 <= k < 1.0:
                    prev_pm = self.sprites[self._prev_sprite_key]
                    prev_rect = self._draw_rect_for_key(self._prev_sprite_key, t)
                    p.setOpacity(1.0 - k)
                    p.drawPixmap(prev_rect, prev_pm, QRectF(prev_pm.rect()))
                    p.setOpacity(k)
                    p.drawPixmap(rect, cur_pm, QRectF(cur_pm.rect()))
                    p.setOpacity(1.0)
                else:
                    self._fade_t0 = None
                    self._prev_sprite_key = None
                    p.drawPixmap(rect, cur_pm, QRectF(cur_pm.rect()))
            else:
                self._fade_t0 = None
                self._prev_sprite_key = None
                p.drawPixmap(rect, cur_pm, QRectF(cur_pm.rect()))
            self.particles.draw(p)
        if self.panel_visible:
            draw_card(p, self._card_rect(), self.status, t)
        now = time.monotonic()
        if self.char_visible and self.bubble_until > now:
            remain = self.bubble_until - now
            alpha = min(1.0, remain / 0.5) if remain < 0.5 else 1.0
            draw_bubble(p, self.bubble_text, self.bubble_error, alpha)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._win_pos_start = self.pos()
            self._drag_moved = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press_global is not None:
            gp = event.globalPosition().toPoint()
            delta = gp - self._press_global
            if delta.manhattanLength() > 4:
                self._drag_moved = True
                self.move(self._win_pos_start + delta)
                self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
        super().mouseMoveEvent(event)

    def _point_on_sprite(self, global_pt: QPoint) -> bool:
        lp = self.mapFromGlobal(global_pt)
        lx = lp.x() / self.scale_factor
        ly = lp.y() / self.scale_factor
        r = self._current_draw_rect(time.monotonic() - self.t0)
        if not r.contains(QPointF(lx, ly)):
            return False
        alpha_arr = self._alphas[self._sprite_key()]
        h, w = alpha_arr.shape
        ix = int((lx - r.left()) / max(1.0, r.width()) * w)
        iy = int((ly - r.top()) / max(1.0, r.height()) * h)
        return 0 <= ix < w and 0 <= iy < h and bool(alpha_arr[iy, ix] > 24)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._press_global is not None:
            was_click = not self._drag_moved
            self._press_global = None
            self.unsetCursor()
            self.save_state()
            if was_click and self.char_visible and self.anim_enabled:
                if self._point_on_sprite(event.globalPosition().toPoint()):
                    self.poke_t0 = time.monotonic()
                    self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = None
            self.set_char_visible(not self.char_visible)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        notches = event.angleDelta().y() / 120.0
        if notches:
            new_s = round(self.scale_factor + notches * 0.08, 3)
            new_s = min(self.max_scale, max(self.min_scale, new_s))
            if new_s != self.scale_factor:
                self.scale_factor = new_s
                self._apply_window_size()
                self.save_state()
                self.update()
        event.accept()

    def _card_tip_text(self) -> str:
        tip = self.status.get("tooltip") or self.status.get("main_text", "")
        src = self.status.get("source_label")
        if src:
            tip += f"\n来源: {src}"
        return tip

    def _hover_target(self, global_pt: QPoint) -> tuple[str | None, str]:
        lp = self.mapFromGlobal(global_pt)
        if not self.rect().contains(lp):
            return None, ""
        lx = lp.x() / self.scale_factor
        ly = lp.y() / self.scale_factor
        if self.panel_visible and self._card_rect().contains(QPointF(lx, ly)):
            pt = QPointF(lx, ly)
            lay = compute_card_layout(self._card_rect(), self.status)
            if lay["ring"] is not None and lay["ring"].contains(pt) and self.status.get("context_tooltip"):
                return "ring", self.status["context_tooltip"]
            if lay["model"] is not None and lay["model"].contains(pt) and self.status.get("model_tooltip"):
                return "model", self.status["model_tooltip"]
            return "card", self._card_tip_text()
        if self.char_visible and self._point_on_sprite(global_pt):
            return "sprite", "拖动移动 · 滚轮缩放(50%~200%)\n双击显示/隐藏人物 · 右键打开菜单"
        return None, ""

    def _hide_tip_now(self) -> None:
        if self._tip_visible:
            QToolTip.hideText()
            self._tip_visible = False
        self._tip_zone = None
        self._tip_since = time.monotonic()

    def _update_hover_tip(self) -> None:
        if self._menu_open or self._press_global is not None or not self.isVisible():
            self._hide_tip_now()
            return
        now = time.monotonic()
        gp = QCursor.pos()
        zone, text = self._hover_target(gp)
        if zone is None:
            self._hide_tip_now()
            return
        if zone != self._tip_zone:
            self._tip_zone = zone
            self._tip_since = now
            if self._tip_visible:
                QToolTip.showText(gp, text, self)
                self._tip_text = text
                self._tip_last_pos = gp
            return
        threshold = 0.22 if zone != "sprite" else 0.45
        if not self._tip_visible and (now - self._tip_since) >= threshold:
            QToolTip.showText(gp, text, self)
            self._tip_visible = True
            self._tip_text = text
            self._tip_last_pos = gp
        elif self._tip_visible and (text != self._tip_text or (gp - self._tip_last_pos).manhattanLength() > 24):
            QToolTip.showText(gp, text, self)
            self._tip_text = text
            self._tip_last_pos = gp

    def hideEvent(self, event) -> None:
        self._hide_tip_now()
        super().hideEvent(event)

    def leaveEvent(self, event) -> None:
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self._hide_tip_now()
        super().leaveEvent(event)

    def event(self, ev) -> bool:
        if ev.type() == QEvent.Type.ToolTip:
            return True
        return super().event(ev)
