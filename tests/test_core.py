import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pet.monitor import StatusEvaluator
from pet.phone_link import PhoneLink, SERVICE_UUID, build_status_packet, encode_frames, parse_phone_advertisement
from pet.window import apply_manual_rest
from pet.providers.base import SourceUnavailableError, to_epoch_seconds
from pet.providers.json_provider import JsonFileProvider
from pet.providers.kimi_wire_provider import KimiWireProvider
from pet.providers.log_provider import LogProvider
from pet.text_clean import clean_whitespace, main_display_text, shorten_paths, strip_ansi, wrap_elide_lines


class TextCleanTests(unittest.TestCase):
    def test_ansi_and_whitespace(self):
        self.assertEqual(strip_ansi("\x1b[31mhello\x1b[0m"), "hello")
        self.assertEqual(clean_whitespace("  a\n\t b  \x1b[32mc\x1b[0m "), "a b c")

    def test_path_shorten_and_full_tooltip(self):
        s = r"正在修改 D:\proj\src\main.py 和 /home/u/app/service.py"
        short, paths = shorten_paths(s)
        self.assertIn("main.py", short)
        self.assertNotIn("D:\\proj\\src", short)
        self.assertIn("D:\\proj\\src\\main.py", paths)
        self.assertIn("/home/u/app/service.py", paths)
        main, tip = main_display_text("running", s, "")
        self.assertIn("main.py", main)
        self.assertIn("D:\\proj\\src\\main.py", tip)

    def test_generic_running_honest_fallback(self):
        for a in ("", "running", "正在运行", "正在工作", " 进行中 "):
            main, _ = main_display_text("running", a, "")
            self.assertEqual(main, "正在工作（未提供具体步骤）")

    def test_state_main_text_rules(self):
        self.assertEqual(main_display_text("idle", "custom", "")[0], "休息中")
        self.assertEqual(main_display_text("stale", "doing something", "")[0], "休息中")
        self.assertEqual(main_display_text("success", "已完成全部修改", "")[0], "已完成全部修改")
        self.assertEqual(main_display_text("success", "正在修改 main.py", "")[0], "已完成修改 main.py")
        self.assertEqual(main_display_text("error", "测试未通过", "assert 1 == 2")[0], "assert 1 == 2")

    def test_wrap_elide_two_lines(self):
        text = "这是一个非常非常长的动作描述，用来验证卡片内最多两行显示超出部分使用省略号" * 4
        lines = wrap_elide_lines(text, lambda s: len(s), max_width=30, max_lines=2)
        self.assertLessEqual(len(lines), 2)
        self.assertTrue(lines[-1].endswith("…"))

    def test_to_epoch_seconds(self):
        self.assertAlmostEqual(to_epoch_seconds(1798298266958), 1798298266.958, places=2)
        self.assertAlmostEqual(to_epoch_seconds("2026-12-26T15:17:48Z") % 86400, 15 * 3600 + 17 * 60 + 48, delta=1)


class JsonProviderTests(unittest.TestCase):
    def test_fields_and_state_map(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "st.json"
            p.write_text(json.dumps({
                "st": "执行中", "step": "正在修改 src/a.py", "err": "", "ts": 1700000000
            }), encoding="utf-8")
            prov = JsonFileProvider({
                "path": str(p), "state_field": "st", "action_field": "step",
                "detail_field": "err", "updated_at_field": "ts",
                "state_map": {"执行中": "running"},
            }, td)
            r = prov.poll()
            self.assertEqual(r["state"], "running")
            self.assertEqual(r["action"], "正在修改 src/a.py")
            self.assertEqual(r["updated_at"], 1700000000.0)

            p.write_text('{"st": "执行中", "step": "hal', encoding="utf-8")
            r2 = prov.poll()
            self.assertEqual(r2["action"], "正在修改 src/a.py")
            self.assertEqual(r2["updated_at"], 1700000000.0)

            p.unlink()
            with self.assertRaises(SourceUnavailableError):
                prov.poll()

    def test_model_and_context_fields_are_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "st.json"
            data = {
                "state": "running",
                "action": "正在测试",
                "updated_at": 1700000000,
                "model_id": "kimi-code/k3.2-flash",
                "model_display": "K3.2 Flash",
                "thinking_effort": "high",
                "context_used": 524288,
                "context_max": 1048576,
            }
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            prov = JsonFileProvider({"path": str(p)}, td)
            result = prov.poll()
            for key in ("model_id", "model_display", "thinking_effort", "context_used", "context_max"):
                self.assertEqual(result[key], data[key])

            evaluated = StatusEvaluator(0).evaluate(result)
            self.assertEqual(evaluated["model_label"], "K3.2 Flash · High")
            self.assertEqual(evaluated["context_ratio"], 0.5)
            self.assertEqual(evaluated["context_pct"], 50)


class LogProviderTests(unittest.TestCase):
    def test_incremental_partial_truncate_rotate(self):
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "run.log"
            lp.write_text("Reading first.txt\nboot line\n", encoding="utf-8")
            cfg = {
                "path": str(lp),
                "rules": [
                    {"pattern": r"Reading (.+)", "state": "running", "action_template": r"正在读取 \1"},
                    {"pattern": r"Editing (.+)", "state": "running", "action_template": r"正在修改 \1"},
                    {"pattern": r"DONE", "state": "success", "action_template": "已完成"},
                    {"pattern": r"ERROR: (.+)", "state": "error"},
                ],
            }
            prov = LogProvider(cfg, td)
            r0 = prov.poll()
            self.assertEqual(r0["action"], "正在读取 first.txt")
            with open(lp, "a", encoding="utf-8") as f:
                f.write("\x1b[36mReading src/app.py\x1b[0m\n")
            r = prov.poll()
            self.assertEqual(r["action"], "正在读取 src/app.py")
            self.assertEqual(r["state"], "running")

            off_before = prov.tail.offset
            with open(lp, "a", encoding="utf-8") as f:
                f.write("Editing src/part")
            r_part = prov.poll()
            self.assertEqual(r_part["action"], "正在读取 src/app.py")
            with open(lp, "a", encoding="utf-8") as f:
                f.write("ial.py\n")
            r_done = prov.poll()
            self.assertEqual(r_done["action"], "正在修改 src/partial.py")
            self.assertGreaterEqual(off_before, 0)

            lp.write_text("Editing fresh.py\nDONE\n", encoding="utf-8")
            r_trunc = prov.poll()
            self.assertEqual(r_trunc["state"], "success")
            self.assertEqual(r_trunc["action"], "已完成")

            new_lp = Path(td) / "rotated.log"
            new_lp.write_text("ERROR: boom failed\n", encoding="utf-8")
            import os
            os.replace(new_lp, lp)
            r_rot = prov.poll()
            self.assertEqual(r_rot["state"], "error")
            self.assertIn("boom failed", r_rot["action"])

    def test_no_new_data_keeps_previous_action(self):
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "run.log"
            lp.write_text("Reading a.txt\n", encoding="utf-8")
            prov = LogProvider({"path": str(lp), "rules": [{"pattern": "Reading (.+)", "state": "running", "action_template": "正在读取 \\1"}]}, td)
            r1 = prov.poll()
            r2 = prov.poll()
            self.assertEqual(r1["action"], r2["action"])


class KimiWireTests(unittest.TestCase):
    def test_wire_flow_and_autodiscover(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / ".kimi-code"
            wdir = home / "sessions" / "wm_test" / "session_abc" / "agents" / "main"
            wdir.mkdir(parents=True)
            wp = wdir / "wire.jsonl"
            lines = [
                {"type": "turn.prompt", "time": 1000},
                {"type": "context.append_loop_event", "event": {"type": "step.begin"}, "time": 1001},
                {"type": "context.append_loop_event", "event": {"type": "tool.call", "name": "Edit", "args": {"path": "D:/proj/main.py"}, "display": {"kind": "file_io", "operation": "edit", "path": "D:/proj/main.py"}}, "time": 1002},
            ]
            wp.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            prov = KimiWireProvider({"path": ""}, Path(td))
            prov.home_dir = home
            r = prov.poll()
            self.assertEqual(r["state"], "running")
            self.assertIn("正在修改 main.py", r["action"])
            self.assertEqual(r["detail"], "D:/proj/main.py")
            self.assertEqual(r["updated_at"], 1002.0)

            with open(wp, "a", encoding="utf-8") as f:
                f.write('{"type": "turn.ended", "re')
            r2 = prov.poll()
            self.assertEqual(r2["state"], "running")

            with open(wp, "a", encoding="utf-8") as f:
                f.write('ason": "completed", "time": 1005}\n')
            r3 = prov.poll()
            self.assertEqual(r3["state"], "success")
            self.assertEqual(r3["updated_at"], 1005.0)

            with open(wp, "a", encoding="utf-8") as f:
                f.write(json.dumps({"type": "turn.cancel", "time": 1010}) + "\n")
            r4 = prov.poll()
            self.assertEqual(r4["state"], "idle")
            self.assertEqual(r4["action"], "休息中")


class EvaluatorTests(unittest.TestCase):
    def test_stale_timeout_recovery_and_dedup(self):
        clock = [1000.0]
        ev = StatusEvaluator(timeout_seconds=15, timeout_states=["running"], now_func=lambda: clock[0])
        raw = {"state": "running", "action": "正在读取 main.py", "detail": "", "updated_at": 1000.0}
        r1 = ev.evaluate(raw)
        self.assertFalse(r1["is_stale"])
        self.assertFalse(r1["action_changed"])

        r_dup = ev.evaluate(raw)
        self.assertIsNone(r_dup)

        clock[0] = 1016.0
        r2 = ev.evaluate(raw)
        self.assertIsNotNone(r2)
        self.assertFalse(r2["is_stale"])
        self.assertEqual(r2["state"], "idle")
        self.assertEqual(r2["main_text"], "休息中")
        self.assertNotIn("已断开", r2["main_text"])
        self.assertIn("正在读取 main.py", r2["tooltip"])
        self.assertIn("已回到休息状态", r2["tooltip"])

        raw_new = {"state": "running", "action": "正在修改 b.py", "detail": "", "updated_at": 1017.0}
        clock[0] = 1017.5
        r3 = ev.evaluate(raw_new)
        self.assertFalse(r3["is_stale"])
        self.assertTrue(r3["action_changed"])
        self.assertEqual(r3["main_text"], "正在修改 b.py")

    def test_terminal_state_timeout_configurable(self):
        clock = [2000.0]
        ev = StatusEvaluator(timeout_seconds=15, timeout_states=["running"], now_func=lambda: clock[0])
        raw = {"state": "success", "action": "已完成全部修改", "updated_at": 1000.0}
        r = ev.evaluate(raw)
        self.assertFalse(r["is_stale"])
        self.assertEqual(r["main_text"], "已完成全部修改")

        ev_all = StatusEvaluator(timeout_seconds=15, timeout_states=["idle", "running", "success", "error"], now_func=lambda: clock[0])
        r2 = ev_all.evaluate(raw)
        self.assertEqual(r2["state"], "idle")
        self.assertEqual(r2["main_text"], "休息中")
        self.assertFalse(r2["is_stale"])

    def test_running_never_disconnected_when_timeout_disabled(self):
        clock = [1000.0]
        ev = StatusEvaluator(timeout_seconds=0, timeout_states=["running"], now_func=lambda: clock[0])
        raw = {"state": "running", "action": "正在工作: pyinstaller", "updated_at": 1000.0}
        r1 = ev.evaluate(raw)
        self.assertEqual(r1["state"], "running")
        clock[0] = 5000.0
        self.assertIsNone(ev.evaluate(raw))
        clock[0] = 6000.0
        r2 = ev.evaluate({**raw, "state": "success", "action": "已完成本轮任务", "updated_at": 5999.0})
        self.assertEqual(r2["state"], "success")
        self.assertEqual(r2["main_text"], "已完成本轮任务")
        r3 = ev.evaluate({"state": "idle", "action": "空闲中", "updated_at": 6001.0})
        self.assertEqual(r3["main_text"], "休息中")

    def test_no_disconnected_label_in_card(self):
        from pet.card import STATUS_META
        labels = {m["label"] for m in STATUS_META.values()}
        self.assertEqual(labels, {"休息中", "工作中", "已完成", "出错", "需要授权"})


class StatusMonitorTests(unittest.TestCase):
    class SlowProvider:
        is_demo = False
        source_label = "slow"

        def __init__(self, delay=0.15):
            self.delay = delay
            self.calls = 0
            self.active = 0
            self.max_active = 0
            self.closed = False

        def poll(self):
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                time.sleep(self.delay)
                return {"state": "running", "action": "慢速测试", "updated_at": time.time()}
            finally:
                self.active -= 1

        def close(self):
            self.closed = True

    def test_slow_provider_does_not_block_ui_timer(self):
        from PySide6.QtCore import QCoreApplication, QTimer
        from pet.monitor import StatusMonitor

        app = QCoreApplication.instance() or QCoreApplication([])
        provider = self.SlowProvider(0.35)
        monitor = StatusMonitor({"type": "json"}, ".")
        monitor.provider = provider
        delays = []
        results = []
        started = time.monotonic()
        monitor.updated.connect(results.append)
        monitor.updated.connect(lambda _: app.quit())
        QTimer.singleShot(0, monitor.poll_once)
        QTimer.singleShot(50, lambda: delays.append(time.monotonic() - started))
        QTimer.singleShot(2000, app.quit)
        app.exec()
        monitor.stop()

        self.assertEqual(len(results), 1)
        self.assertEqual(len(delays), 1)
        self.assertLess(delays[0], 0.20)
        self.assertTrue(provider.closed)

    def test_repeated_polls_are_coalesced_without_overlap(self):
        from PySide6.QtCore import QCoreApplication, QTimer
        from pet.monitor import StatusMonitor

        app = QCoreApplication.instance() or QCoreApplication([])
        provider = self.SlowProvider(0.10)
        monitor = StatusMonitor({"type": "json"}, ".")
        monitor.provider = provider
        for _ in range(5):
            monitor.poll_once()

        def check_done():
            if provider.calls >= 2 and not monitor._polling:
                app.quit()
            else:
                QTimer.singleShot(20, check_done)

        QTimer.singleShot(0, check_done)
        QTimer.singleShot(2000, app.quit)
        app.exec()
        monitor.stop()

        self.assertEqual(provider.calls, 2)
        self.assertEqual(provider.max_active, 1)

    def test_slow_real_result_is_discarded_after_demo_switch(self):
        from PySide6.QtCore import QCoreApplication, QTimer
        from pet.monitor import StatusMonitor

        app = QCoreApplication.instance() or QCoreApplication([])
        provider = self.SlowProvider(0.15)
        monitor = StatusMonitor({"type": "json"}, ".")
        monitor.provider = provider
        results = []
        monitor.updated.connect(results.append)
        monitor.updated.connect(lambda _: app.quit())
        QTimer.singleShot(0, monitor.poll_once)
        QTimer.singleShot(20, lambda: monitor.jump_demo_phase("success"))
        QTimer.singleShot(2000, app.quit)
        app.exec()
        monitor.stop()

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["demo"])
        self.assertEqual(results[0]["state"], "success")
        self.assertTrue(provider.closed)


class RuntimeInfoTests(unittest.TestCase):
    def test_helpers_and_thresholds(self):
        from pet.runtime_info import context_level, format_context_line, format_effort, model_tag_text
        self.assertEqual(context_level(0.49), "green")
        self.assertEqual(context_level(0.5), "yellow")
        self.assertEqual(context_level(0.8), "yellow")
        self.assertEqual(context_level(0.81), "red")
        self.assertEqual(format_effort("high"), "High")
        self.assertEqual(model_tag_text("K3.2 Flash", "high"), "K3.2 Flash · High")
        line = format_context_line(597000, 1048576)
        self.assertIn("/ 1M（", line)
        self.assertTrue(line.startswith("~597k"))
        self.assertIn("%）", line)

    def test_fetch_real_structure_and_no_fake_fallback(self):
        from pet.runtime_info import KimiRuntimeInfoReader
        class FakeReader(KimiRuntimeInfoReader):
            def _get_json(self, path):
                if path.endswith("/context/summary"):
                    return {"model": "kimi-code/k3.2-flash", "tokens": {"used": 597000, "max": 1048576}}
                if path == "/api/v1/models":
                    return {"items": [{"model": "kimi-code/k3.2-flash", "display_name": "K3.2 Flash"}]}
                return None
            def _config_toml(self):
                return {}

        r = FakeReader(Path("nonexistent")).fetch("session_test", {"thinking_effort": "high"})
        self.assertEqual(r["context_used"], 597000)
        self.assertEqual(r["context_max"], 1048576)
        self.assertEqual(r["model_display"], "K3.2 Flash")
        self.assertEqual(r["thinking_effort"], "high")

        class DownReader(FakeReader):
            def _get_json(self, path):
                return None
            def _config_toml(self):
                return {"models": {"kimi-code/k3-256k": {"max_context_size": 262144, "default_effort": "high", "model": "k3-256k"}}}

        r2 = DownReader(Path("nonexistent")).fetch("s1", {"model_id": "kimi-code/k3-256k", "context_used": None, "thinking_effort": ""})
        self.assertIsNone(r2["context_used"])
        self.assertEqual(r2["context_max"], 262144)
        self.assertEqual(r2["thinking_effort"], "high")

    def test_evaluator_passes_model_and_context(self):
        from pet.monitor import StatusEvaluator
        ev = StatusEvaluator(0)
        out = ev.evaluate({
            "state": "running", "action": "正在修改 a.py", "updated_at": 1000,
            "model_id": "kimi-code/k3.2-flash", "model_display": "K3.2 Flash",
            "thinking_effort": "high", "context_used": 524288, "context_max": 1048576,
        })
        self.assertEqual(out["model_label"], "K3.2 Flash · High")
        self.assertEqual(out["context_pct"], 50)
        self.assertAlmostEqual(out["context_ratio"], 0.5)
        self.assertIn("High", out["model_tooltip"])
        self.assertIn("token", out["context_tooltip"])




class DesktopDataTests(unittest.TestCase):
    def test_runtime_dir_and_desktop_migration(self):
        from pet.config import runtime_data_dir, migrate_desktop_runtime_files
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            desk = root / "Desktop"
            ad = root / "AppData"
            (desk / "assets").mkdir(parents=True)
            (desk / "config.json").write_text('{"poll_interval_ms": 2500}', encoding="utf-8")
            (desk / "window_state.json").write_text('{"scale": 1.2}', encoding="utf-8")
            (desk / "desktop_pet.log").write_text("old", encoding="utf-8")
            (desk / "assets" / "pet.png").write_bytes(b"x")
            (desk / "assets" / "user_note.txt").write_text("keep me", encoding="utf-8")

            rdir = runtime_data_dir(exe_dir=desk, appdata=ad, desktop_dir=desk)
            self.assertEqual(rdir, ad / "DesktopPet")
            portable = runtime_data_dir(exe_dir=root / "dist", appdata=ad, desktop_dir=desk)
            self.assertEqual(portable, (root / "dist").resolve())

            migrate_desktop_runtime_files(desk, rdir, desktop_dir=desk)
            self.assertFalse((desk / "config.json").exists())
            self.assertFalse((desk / "window_state.json").exists())
            self.assertFalse((desk / "desktop_pet.log").exists())
            self.assertFalse((desk / "assets" / "pet.png").exists())
            self.assertTrue((desk / "assets" / "user_note.txt").exists())
            self.assertEqual(json.loads((rdir / "config.json").read_text(encoding="utf-8"))["poll_interval_ms"], 2500)
            self.assertEqual(json.loads((rdir / "window_state.json").read_text(encoding="utf-8"))["scale"], 1.2)

    def test_desktop_config_resolution_not_on_desktop_root(self):
        from pet.config import resolve_config_path
        # explicit cli path always respected
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "my.json"
            self.assertEqual(resolve_config_path(str(p)), p.resolve())




class PermissionTests(unittest.TestCase):
    def test_fetch_pending_approval_real_schema(self):
        from pet.runtime_info import KimiRuntimeInfoReader
        class FakeR(KimiRuntimeInfoReader):
            payload = None
            def _get_json(self, path):
                return self.payload
        r = FakeR(Path("none"))
        r.payload = {"items": [{"kind": "approval", "interaction_id": "i1", "created_at": "2026-12-28T12:00:00Z",
                                "request": {"tool_name": "Bash", "action": "Run command: npm test",
                                            "tool_input_display": {"command": "npm test", "cwd": "D:/proj"}}}]}
        out = r.fetch_pending_approval("session_1")
        self.assertTrue(out["pending"])
        self.assertEqual(out["action"], "Run command: npm test")
        self.assertIn("npm test", out["detail"])
        self.assertEqual(r.fetch_pending_approval("session_1")["count"], 1)

        r.payload = {"items": [{"kind": "question", "request": {"questions": []}}]}
        self.assertEqual(r.fetch_pending_approval("session_1"), {"pending": False})
        r.payload = None
        self.assertIsNone(r.fetch_pending_approval("session_1"))

    def test_provider_permission_override_and_auto_restore(self):
        from pet.providers.kimi_wire_provider import KimiWireProvider
        with tempfile.TemporaryDirectory() as td:
            wp = Path(td) / "sessions" / "wm1" / "sess_1" / "agents" / "main" / "wire.jsonl"
            wp.parent.mkdir(parents=True)
            wp.write_text(
                json.dumps({"type": "turn.prompt", "time": 1000}) + "\n" +
                json.dumps({"type": "context.append_loop_event", "time": 1001, "event": {"type": "tool.call", "name": "Bash", "args": {"command": "echo hi"}}}) + "\n",
                encoding="utf-8")
            prov = KimiWireProvider({"path": str(wp), "runtime_info": True}, Path(td))

            class FakeRuntime:
                mode = True
                def fetch(self, sid, fb):
                    return {"model_display": "K3.2 Flash", "model_id": "kimi-code/k3.2-flash", "thinking_effort": "high",
                            "context_used": 100000, "context_max": 1048576}
                def fetch_pending_approval(self, sid):
                    if self.mode:
                        return {"pending": True, "action": "等待授权: 运行命令", "detail": "npm test", "created_at": "2026-12-28T12:00:00Z"}
                    return {"pending": False}

            fr = FakeRuntime()
            prov._runtime_reader = fr
            r1 = prov.poll()
            self.assertEqual(r1["state"], "permission")
            self.assertEqual(r1["action"], "等待授权: 运行命令")
            self.assertEqual(prov.state, "running")

            fr.mode = False
            r2 = prov.poll()
            self.assertEqual(r2["state"], "running")
            self.assertIn("正在工作", r2["action"])




class WsAndLiveTipTests(unittest.TestCase):
    def test_ws_frame_codec_extended_and_partial(self):
        from pet.ws_client import build_client_frame, parse_one_frame
        for size in (10, 125, 126, 300, 70000):
            payload = bytes((i % 251 for i in range(size)))
            framed = build_client_frame(payload, mask_key=b"abcd")
            parsed = parse_one_frame(framed)
            self.assertIsNotNone(parsed)
            fin, op, got, rest = parsed
            self.assertEqual(fin, 1)
            self.assertEqual(op, 1)
            self.assertEqual(got, payload)
            self.assertEqual(rest, b"")
            # partial buffers should return None until complete
            self.assertIsNone(parse_one_frame(framed[:len(framed)//2]))

    def test_provider_prefers_live_ws_model_effort_context(self):
        from pet.providers.kimi_wire_provider import KimiWireProvider
        from pet.monitor import StatusEvaluator
        with tempfile.TemporaryDirectory() as td:
            wp = Path(td) / "sessions" / "wm1" / "sess_ws" / "agents" / "main" / "wire.jsonl"
            wp.parent.mkdir(parents=True)
            lines = [
                {"type": "profile.bind", "modelAlias": "kimi-code/k3.2-flash", "thinkingEffort": "low", "time": 1000},
                {"type": "turn.prompt", "time": 1001},
            ]
            wp.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            prov = KimiWireProvider({"path": str(wp), "runtime_info": False}, Path(td))
            prov.close()  # stop real ws started in __init__
            prov._runtime_reader = None

            class FakeWs:
                def __init__(self):
                    self.thinking = "max"
                    self.model = "kimi-code/k3.1-pro"
                def set_session(self, sid):
                    pass
                def get_snapshot(self):
                    return {"connected": True, "model": self.model, "thinking": self.thinking,
                            "agent_age": 0.2, "context_tokens": 891289, "max_context_tokens": 1048576, "ctx_age": 0.3}

            fw = FakeWs()
            prov._ws = fw
            r1 = prov.poll()
            self.assertEqual(r1["thinking_effort"], "max")
            self.assertEqual(r1["model_id"], "kimi-code/k3.1-pro")
            self.assertEqual(r1["context_used"], 891289)

            ev = StatusEvaluator(0)
            o1 = ev.evaluate(r1)
            self.assertEqual(o1["context_pct"], 84)
            # context above 80% -> red level
            from pet.runtime_info import context_level
            self.assertEqual(context_level(o1["context_ratio"]), "red")

            # selector changes to high -> next poll picks it up immediately
            fw.thinking = "high"
            fw.model = "kimi-code/k3.2-flash"
            o2 = ev.evaluate(prov.poll())
            self.assertIsNotNone(o2)
            self.assertIn("High", o2["model_label"])
            self.assertNotEqual(o1["model_label"], o2["model_label"])




class ContextStabilityTests(unittest.TestCase):
    def test_smooth_ring_ratio_deadband_and_converge(self):
        from pet.card import smooth_ring_ratio, accept_context_target
        accepted = accept_context_target(0.5, 0.5010)
        self.assertEqual(accepted, 0.5)  # tiny noise <0.15% rejected on input side
        accepted = accept_context_target(accepted, 0.504)
        self.assertEqual(accepted, 0.504)  # real change >=0.15% accepted
        mid = smooth_ring_ratio(0.5, accepted, 0.025)
        self.assertTrue(0.5 < mid < 0.504)
        cur = 0.5
        for _ in range(80):
            cur = smooth_ring_ratio(cur, 0.8, 0.025)
        self.assertAlmostEqual(cur, 0.8, places=3)
        self.assertEqual(smooth_ring_ratio(None, 0.6, 0.025), 0.6)
        self.assertIsNone(smooth_ring_ratio(None, None, 0.025))

    def test_context_source_sticky_no_10s_switch_and_http_failure(self):
        from pet.providers.kimi_wire_provider import KimiWireProvider
        with tempfile.TemporaryDirectory() as td:
            wp = Path(td) / "sessions" / "wm1" / "sess_ctx" / "agents" / "main" / "wire.jsonl"
            wp.parent.mkdir(parents=True)
            wp.write_text(json.dumps({"type": "turn.prompt", "time": 1000}) + chr(10), encoding="utf-8")
            prov = KimiWireProvider({"path": str(wp), "runtime_info": False}, Path(td))
            prov.close()
            prov.last_usage_input = 650000  # different metric from wire

            class FakeHttpReader:
                def __init__(self):
                    self.http_ok = True
                def fetch(self, sid, fb, allow_input_fallback=True):
                    if self.http_ok:
                        return {"model_display": "K3.2 Flash", "model_id": "m", "thinking_effort": "high",
                                "context_used": 698000, "context_max": 1048576, "context_source": "http"}
                    return {"model_display": "K3.2 Flash", "model_id": "m", "thinking_effort": "high",
                            "context_used": None, "context_max": None, "context_source": ""}
                def display_name_for(self, m):
                    return "K3.2 Flash"

            class FakeWs:
                def set_session(self, sid):
                    pass
                def get_snapshot(self):
                    return {"connected": True, "model": "m", "thinking": "high", "agent_age": 0.1,
                            "context_tokens": 702000, "max_context_tokens": 1048576, "ctx_age": 45.0}

            hr = FakeHttpReader()
            prov._runtime_reader = hr
            prov.detect_permission = False
            prov._ws = FakeWs()

            # Even with ctx_age=45s (idle > 10s), must stick to WS context and not flip to HTTP/wire
            for _ in range(3):
                r = prov.poll()
                self.assertEqual(r["context_used"], 702000)
            # Simulate WS going quiet >30s while HTTP fails: still hold last HTTP value (not wire last_usage_input)
            import pet.providers.kimi_wire_provider as kwp
            orig_time = kwp.time.monotonic
            try:
                base_t = orig_time()
                kwp.time.monotonic = lambda: base_t + 40.0
                hr.http_ok = False
                prov._ws = None
                r2 = prov.poll()
                self.assertEqual(r2["context_used"], 698000)
            finally:
                kwp.time.monotonic = orig_time


class PhoneLinkTests(unittest.TestCase):
    def test_phone_advertisement_identity_and_pairing_flag(self):
        self.assertEqual(
            parse_phone_advertisement("f4f8c2a1-6b3d-4e5f-e0a9-0123456789ab"),
            ("0123456789ab", False),
        )
        self.assertEqual(
            parse_phone_advertisement("f4f8c2a1-6b3d-4e5f-e0a8-0123456789ab"),
            ("0123456789ab", True),
        )
        self.assertIsNone(parse_phone_advertisement(SERVICE_UUID))

    def test_manual_rest_transforms_phone_status_without_mutating_source(self):
        original = {"state": "success", "action": "已完成", "context_used": 1234, "context_pct": 8}
        result = apply_manual_rest(original, True)
        self.assertEqual(result["state"], "idle")
        self.assertEqual(result["context_used"], 1234)
        self.assertEqual(original["state"], "success")
        packet = json.loads(build_status_packet(result))
        self.assertEqual(packet["state"], "idle")
        self.assertNotIn("action", packet)
        running = apply_manual_rest({"state": "running"}, True)
        self.assertEqual(running["state"], "running")

    def test_running_packet_excludes_operation_steps(self):
        payload = build_status_packet({
            "state": "running",
            "action": "正在修改 secret_file.py",
            "detail": "D:/private/secret_file.py",
            "context_used": 1234,
            "context_max": 10000,
            "context_pct": 12,
        })
        packet = json.loads(payload)
        self.assertEqual(packet["state"], "running")
        self.assertNotIn("action", packet)
        self.assertNotIn("detail", packet)
        self.assertNotIn(b"secret_file", payload)
        self.assertEqual(packet["context_pct"], 12)

    def test_other_states_keep_short_message(self):
        packet = json.loads(build_status_packet({
            "state": "error", "action": "测试失败", "detail": "assert 1 == 2",
        }))
        self.assertEqual(packet["action"], "测试失败")
        self.assertEqual(packet["detail"], "assert 1 == 2")

    def test_ble_frames_round_trip_within_20_bytes(self):
        payload = build_status_packet({"state": "permission", "action": "需要授权" * 20})
        frames = encode_frames(payload, 37)
        self.assertGreater(len(frames), 1)
        self.assertTrue(all(len(frame) <= 20 for frame in frames))
        self.assertTrue(all(frame[1] == 37 for frame in frames))
        rebuilt = b"".join(frame[4:] for frame in frames)
        self.assertEqual(rebuilt, payload)

    def test_running_action_change_is_not_queued(self):
        import queue
        link = PhoneLink({"enabled": True})
        link.submit({"state": "running", "action": "第一步"})
        first = link._queue.get_nowait()
        link.submit({"state": "running", "action": "第二步"})
        with self.assertRaises(queue.Empty):
            link._queue.get_nowait()
        self.assertNotIn(b"\xe7\xac\xac", first)

    def test_evaluator_exposes_exact_context_tokens_to_phone(self):
        evaluator = StatusEvaluator()
        result = evaluator.evaluate({
            "state": "running", "action": "private step", "context_used": 45231, "context_max": 262144,
        })
        packet = json.loads(build_status_packet(result))
        self.assertEqual(packet["context_used"], 45231)
        self.assertEqual(packet["context_max"], 262144)
        self.assertEqual(packet["context_pct"], 17)
        self.assertNotIn("action", packet)

    def test_same_percentage_token_change_follows_state_immediately(self):
        import queue
        from unittest import mock
        link = PhoneLink({"enabled": True})
        first = {"state": "running", "context_used": 1000, "context_max": 10000, "context_pct": 10}
        changed = {"state": "running", "context_used": 1100, "context_max": 10000, "context_pct": 10}
        with mock.patch("pet.phone_link.time.monotonic", side_effect=[100.0, 100.1, 108.0]):
            link.submit(first)
            link._queue.get_nowait()
            link.submit(changed)
            packet = json.loads(link._queue.get_nowait())
            self.assertEqual(packet["context_used"], 1100)
            link.submit(changed)
            with self.assertRaises(queue.Empty):
                link._queue.get_nowait()

    def test_credentials_are_added_to_wire_packet(self):
        import asyncio

        class FakeClient:
            def __init__(self):
                self.writes = []

            async def write_gatt_char(self, uuid, data, response=True):
                self.writes.append(data)

        link = PhoneLink({"enabled": True, "client_id": "pc-test", "access_token": "token-1234567890"})
        client = FakeClient()
        asyncio.run(link._write_payload(client, build_status_packet({"state": "running", "action": "private"})))
        packet = json.loads(b"".join(frame[4:] for frame in client.writes))
        self.assertEqual(packet["client_id"], "pc-test")
        self.assertEqual(packet["access_token"], "token-1234567890")
        self.assertNotIn("action", packet)

    def test_fake_client_receives_complete_frame_sequence(self):
        import asyncio

        class FakeClient:
            def __init__(self):
                self.writes = []

            async def write_gatt_char(self, uuid, data, response=True):
                self.writes.append((uuid, data, response))

        link = PhoneLink({"enabled": True})
        client = FakeClient()
        payload = build_status_packet({"state": "idle", "context_pct": 7})
        asyncio.run(link._write_payload(client, payload))
        self.assertEqual(b"".join(item[1][4:] for item in client.writes), payload)
        self.assertTrue(all(item[2] for item in client.writes))


if __name__ == "__main__":
    unittest.main(verbosity=2)
