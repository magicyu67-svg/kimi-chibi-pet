import time

from .base import StatusProvider, make_status


TIMELINE = [
    (0, 4, "idle", "休息中", ""),
    (4, 8, "running", "正在读取项目结构", ""),
    (8, 12, "running", "正在修改 main.py", ""),
    (12, 16, "running", "正在工作测试", ""),
    (16, 22, "success", "已完成全部修改", ""),
    (22, 29, "error", "测试未通过", "tests/test_demo.py 断言失败（演示数据）"),
]
STALE_START = 29
CYCLE_SECONDS = 50


class DemoProvider(StatusProvider):
    is_demo = True
    source_label = "演示模式"

    def __init__(self, initial_phase: str | None = None):
        self.t0 = time.monotonic()
        self.epoch_anchor = time.time()
        self._manual: dict | None = None
        if initial_phase:
            self.jump_to(initial_phase)

    def jump_to(self, phase: str) -> None:
        now = time.time()
        mapping = {
            "idle": ("idle", "休息中", "", now),
            "running": ("running", "正在修改 main.py", "", now),
            "success": ("success", "已完成全部修改", "", now),
            "error": ("error", "测试未通过", "tests/test_demo.py 断言失败（演示数据）", now),
            "permission": ("permission", "等待授权: 运行测试命令", "pytest tests/（演示授权项）", now),
            "stale": ("stale", "", "演示：模拟数据源未上报", now - 60),
        }
        if phase in mapping:
            s, a, d, ts = mapping[phase]
            self._manual = {"state": s, "action": a, "detail": d, "updated_at": ts}

    def clear_manual(self) -> None:
        self._manual = None
        self.t0 = time.monotonic()
        self.epoch_anchor = time.time()

    def poll(self) -> dict:
        if self._manual is not None:
            return dict(self._manual)

        elapsed = (time.monotonic() - self.t0) % CYCLE_SECONDS
        for start, end, state, action, detail in TIMELINE:
            if start <= elapsed < end:
                return make_status(state, action, detail, time.time())

        if STALE_START <= elapsed < CYCLE_SECONDS:
            frozen_ts = self.epoch_anchor + STALE_START
            if elapsed - STALE_START < 6:
                return make_status("running", "正在工作测试", "演示：模拟长时间无新日志（Kimi 源不会误判断开）", frozen_ts)
            return make_status("stale", "正在工作测试", "演示：模拟数据源停止上报，卡片回到休息中", frozen_ts)

        return make_status("idle", "休息中", "", time.time())
