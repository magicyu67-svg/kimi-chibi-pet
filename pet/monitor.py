import logging
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from .providers import SourceUnavailableError, create_provider
from .providers.base import normalize_state, to_epoch_seconds
from .text_clean import main_display_text
from .runtime_info import format_context_line, format_effort, model_tag_text

log = logging.getLogger(__name__)


class StatusEvaluator:
    def __init__(self, timeout_seconds: float = 15, timeout_states=("running",), now_func=time.time):
        self.timeout_seconds = float(timeout_seconds)
        self.timeout_states = set(timeout_states or [])
        self.now_func = now_func
        self._prev_main: str | None = None
        self._prev_emit_key = None

    def evaluate(self, raw: dict | None, demo: bool = False, source_label: str = "", error: str | None = None) -> dict | None:
        now = self.now_func()
        note = ""
        if error is not None or raw is None:
            state = "idle"
            action = ""
            detail = ""
            ts = None
            note = f"状态源暂时不可用，已回到休息状态（{error or '无数据'}）"
        else:
            raw_state = normalize_state(raw.get("state"), default="idle")
            action = str(raw.get("action") or "")
            detail = str(raw.get("detail") or "")
            ts = to_epoch_seconds(raw.get("updated_at"))
            if raw_state == "stale":
                state = "idle"
                note = "数据源标记为离线/未上报，已显示为休息中"
            else:
                state = raw_state
                if state in self.timeout_states and ts is not None and self.timeout_seconds > 0:
                    age = max(0.0, now - ts)
                    if age > self.timeout_seconds:
                        state = "idle"
                        note = f"超过 {int(self.timeout_seconds)} 秒未收到新数据，已回到休息状态"

        eff_state = state
        main_text, tooltip = main_display_text(eff_state, action, detail)
        action_changed = self._prev_main is not None and main_text != self._prev_main
        first = self._prev_main is None

        if ts is not None:
            time_str = time.strftime("%H:%M:%S", time.localtime(ts))
            full_ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
        else:
            time_str = time.strftime("%H:%M:%S", time.localtime(now))
            full_ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + "（本次检测）"

        full_tip = tooltip
        if note:
            full_tip += f"\n提示: {note}"
        full_tip += f"\n最后更新: {full_ts}"

        src = raw if isinstance(raw, dict) else {}
        model_id = str(src.get("model_id") or "")
        model_display = str(src.get("model_display") or model_id)
        effort = str(src.get("thinking_effort") or "")
        tag_text = model_tag_text(model_display, effort)
        m_tips = []
        if model_display:
            m_tips.append(f"模型名称: {model_display}")
        if model_id and model_id != model_display:
            m_tips.append(f"模型 ID: {model_id}")
        if effort:
            m_tips.append(f"思考强度: {format_effort(effort)}（原始值: {effort}）")
        model_tooltip = "\n".join(m_tips)

        cu, cm = src.get("context_used"), src.get("context_max")
        ctx_ratio, ctx_pct, ctx_text, ctx_tooltip = None, None, "", ""
        if isinstance(cu, (int, float)) and isinstance(cm, (int, float)) and cm > 0:
            ctx_ratio = max(0.0, min(1.0, cu / cm))
            ctx_pct = int(cu / cm * 100)
            ctx_text = format_context_line(cu, cm)
            ctx_tooltip = f"上下文占用: {ctx_text}\n精确 token: {int(cu):,} / {int(cm):,}"
            if src.get("context_source"):
                ctx_tooltip += f"\n数据来源: {src['context_source']}"

        out = {
            "state": eff_state,
            "raw_state": src.get("state", "idle"),
            "action": action,
            "detail": detail,
            "updated_at": ts,
            "updated_str": time_str,
            "full_updated_str": full_ts,
            "is_stale": False,
            "stale_reason": "",
            "main_text": main_text,
            "tooltip": full_tip,
            "demo": bool(demo),
            "source_label": source_label,
            "action_changed": action_changed and not first,
            "first": first,
            "model_label": tag_text,
            "model_name_text": model_display,
            "model_effort_text": format_effort(effort),
            "model_tooltip": model_tooltip,
            "context_ratio": ctx_ratio,
            "context_used": int(cu) if isinstance(cu, (int, float)) else None,
            "context_max": int(cm) if isinstance(cm, (int, float)) else None,
            "context_pct": ctx_pct,
            "context_text": ctx_text,
            "context_tooltip": ctx_tooltip,
        }
        self._prev_main = main_text
        emit_key = (eff_state, main_text, time_str, demo, note, tag_text, ctx_text)
        if emit_key == self._prev_emit_key and not action_changed:
            return None
        self._prev_emit_key = emit_key
        return out


class StatusMonitor(QObject):
    updated = Signal(dict)
    _poll_finished = Signal(object, object, object, bool, str, int)

    def __init__(self, source_cfg: dict, base_dir, poll_interval_ms: int = 2000,
                 timeout_seconds: float = 0, timeout_states=("running",), parent=None):
        super().__init__(parent)
        self.source_cfg = dict(source_cfg or {})
        self.base_dir = base_dir
        self.poll_interval_ms = max(500, int(poll_interval_ms))
        self.evaluator = StatusEvaluator(timeout_seconds, timeout_states)
        self.provider = None
        self.demo_forced = False
        self._demo_provider = None
        self._polling = False
        self._pending_poll = False
        self._poll_thread = None
        self._stopped = False
        self._generation = 0
        self.timer = QTimer(self)
        self.timer.setInterval(self.poll_interval_ms)
        self.timer.timeout.connect(self.poll_once)
        self._poll_finished.connect(self._finish_poll, Qt.ConnectionType.QueuedConnection)

    def start(self) -> None:
        self._stopped = False
        self._ensure_provider()
        self.timer.start()
        self.poll_once()

    def stop(self) -> None:
        self.timer.stop()
        self._stopped = True
        self._generation += 1
        self._pending_poll = False
        if not self._polling:
            self._close_provider()

    def _close_provider(self) -> None:
        provider = self.provider
        self.provider = None
        if provider is not None:
            provider.close()

    def _ensure_provider(self) -> None:
        if self.demo_forced:
            if self._demo_provider is None:
                from .providers.demo_provider import DemoProvider
                self._demo_provider = DemoProvider()
            if self.provider is not self._demo_provider:
                self._close_provider()
                self.provider = self._demo_provider
        else:
            if self.provider is self._demo_provider:
                self._close_provider()
            if self.provider is None:
                self.provider = create_provider(self.source_cfg, self.base_dir)

    def set_demo(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self.demo_forced == enabled:
            return
        self.demo_forced = enabled
        self._generation += 1
        self.evaluator._prev_main = None
        self.evaluator._prev_emit_key = None
        if enabled and self._demo_provider is None:
            from .providers.demo_provider import DemoProvider
            self._demo_provider = DemoProvider()
        if self._polling:
            self._pending_poll = True
            return
        self._ensure_provider()
        self.poll_once()

    def jump_demo_phase(self, phase: str) -> None:
        self.set_demo(True)
        from .providers.demo_provider import DemoProvider
        if isinstance(self._demo_provider, DemoProvider):
            self._demo_provider.jump_to(phase)
            self.poll_once()

    def poll_once(self) -> None:
        if self._stopped:
            return
        if self._polling:
            self._pending_poll = True
            return
        self._ensure_provider()
        provider = self.provider
        self._polling = True
        thread = threading.Thread(
            target=self._poll_worker,
            args=(provider, self._generation),
            name="StatusMonitorPoll",
            daemon=True,
        )
        self._poll_thread = thread
        try:
            thread.start()
        except Exception:
            self._polling = False
            self._poll_thread = None
            raise

    def _poll_worker(self, provider, generation: int) -> None:
        raw = None
        err = None
        try:
            raw = provider.poll()
        except SourceUnavailableError as e:
            err = str(e)
        except Exception as e:
            log.exception("状态轮询异常")
            err = f"{type(e).__name__}: {e}"
        is_demo = bool(getattr(provider, "is_demo", False))
        src_label = getattr(provider, "source_label", "")
        self._poll_finished.emit(raw, err, provider, is_demo, src_label, generation)

    def _finish_poll(self, raw, err, provider, is_demo: bool, source_label: str, generation: int) -> None:
        self._polling = False
        self._poll_thread = None
        if self._stopped:
            if self.provider is provider:
                self._close_provider()
            return
        if generation == self._generation:
            result = self.evaluator.evaluate(raw, demo=is_demo, source_label=source_label, error=err)
            if result is not None:
                self.updated.emit(result)
        if self._pending_poll:
            self._pending_poll = False
            self.poll_once()
