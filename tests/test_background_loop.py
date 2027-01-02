"""后台循环公共件：一轮出错不影响下一轮；额度采集都用它。"""
import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.core import background  # noqa: E402

LOOPS = ("mirror_usage", "mirror_codex_pool", "mirror_agy_quota", "mirror_daily_usage", "mirror_line_cost", "mirror_session_days", "mirror_workbuddy_quota")


class Stop(BaseException):
    """结束测试里的循环；不是普通异常，循环兜底不该吞它。"""


class BackgroundTest(unittest.TestCase):
    def rounds(self, step, gap, first=0, stop=4):
        """不真起线程、不真等：直接跑循环体，返回每次等了多久。"""
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) >= stop:
                raise Stop
        with mock.patch.object(background.time, "sleep", sleep), mock.patch.object(background.threading, "Thread") as thread:
            background.every(step, gap, first=first, name="试")
            with self.assertRaises(Stop):
                thread.call_args.kwargs["target"]()
        self.assertTrue(thread.call_args.kwargs["daemon"])
        thread.return_value.start.assert_called_once_with()
        return waits

    def test_any_error_is_noted_and_the_next_round_still_runs(self):
        step = mock.Mock(side_effect=[RuntimeError("没料到"), None, ZeroDivisionError(), None])
        with mock.patch.object(background.fail_log, "note") as note:
            self.assertEqual(self.rounds(step, 30, first=5), [5, 30, 30, 30])
        self.assertEqual((step.call_count, note.call_count), (3, 2))

    def test_gap_may_change_every_round_and_its_own_error_does_not_end_the_loop(self):
        gap = mock.Mock(side_effect=[10, RuntimeError(), 1800])
        with mock.patch.object(background.fail_log, "note") as note:
            self.assertEqual(self.rounds(mock.Mock(), gap, stop=3), [10, background.RETRY, 1800])
        note.assert_called_once_with()

    def test_every_quota_collector_survives_an_unexpected_error(self):
        """逐个真跑：第一轮抛出没料到的错，第二轮照样来。"""
        for name in LOOPS:
            with self.subTest(name=name):
                m = importlib.import_module(f"tower_plugins.quota.{name}")
                calls, waits = [], []

                def boom(*a, **k):
                    calls.append(1)
                    raise RuntimeError("没料到")

                def sleep(seconds):
                    waits.append(seconds)
                    if len(calls) >= 2 or len(waits) > 9:
                        raise Stop
                patches = [mock.patch.object(m, "refresh", boom), mock.patch.object(background.time, "sleep", sleep),
                           mock.patch.object(background.threading, "Thread"), mock.patch.object(background.fail_log, "note")]
                for key, value in dict(_started=False, current=lambda: None, _command=lambda: ["x"], missing=lambda: [], _merge_disk=lambda *a: None,
                                       refresh_models=lambda: None, _log=mock.Mock()).items():
                    if hasattr(m, key):
                        patches.append(mock.patch.object(m, key, value))
                for p in patches:
                    self.enterContext(p)
                m.start()
                with self.assertRaises(Stop):
                    background.threading.Thread.call_args.kwargs["target"]()
                self.assertEqual(len(calls), 2)


class PreviewExitTest(unittest.TestCase):
    def look(self, program):
        from tower_app.features.web.core import mirror_preview
        with mock.patch.object(background, "every") as every:
            mirror_preview.exit_with_code(program)
        return every.call_args.args[0]

    def test_preview_leaves_only_after_its_code_is_really_gone(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp, "mirror_server.py")
            look = self.look(program)
            with mock.patch("os._exit") as leave, mock.patch("builtins.print"):
                look()  # 还没有：第一次
                program.touch()
                look()  # 又有了：重新数
                program.unlink()
                look()
                leave.assert_not_called()
                look()
                leave.assert_called_once_with(0)

    def test_preview_leaves_even_if_its_log_pipe_is_gone(self):
        look = self.look("/没有这个目录/mirror_server.py")
        with mock.patch("os._exit") as leave, mock.patch("builtins.print", side_effect=BrokenPipeError):
            look()
            with self.assertRaises(BrokenPipeError):  # 真退出时走不到这里，测试里 _exit 是假的
                look()
        leave.assert_called_once_with(0)

    def test_live_board_never_installs_it(self):
        source = (Path(__file__).resolve().parents[1] / "skills/central-hub/scripts/mirror_server.py").read_text(encoding="utf-8")
        live, preview = source.split("if mirror_preview.starts_background_workers():")[1].split("    else:", 1)
        self.assertNotIn("exit_with_code", live)
        self.assertIn("exit_with_code(__file__)", preview)


if __name__ == "__main__":
    unittest.main()
