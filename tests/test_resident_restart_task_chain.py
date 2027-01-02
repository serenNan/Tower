"""常驻台交接的定时任务链：旧会话列清单 -> 交接书 -> 新会话重列 -> 全量核实。

端到端走 restart_one，只 mock System（herdr/Bark 一次都不碰）；清单与重列结果都在临时目录。
两端的「写文件」都由假 prompt 侧效应完成：旧会话写交接书、新会话写重列清单，
这样测的是真文件往返，不是把结果直接塞进被测函数。
"""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import resident_restart as restart
from tests import resident_table  # noqa: F401  装上编的三台
from tests.test_resident_restart import sample

DECLARED = """# 接管

## 待拍事项
无

## 定时任务
- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检
- 每 60 分钟（Asia/Shanghai）· 刷新看板 · 看板心跳
"""
REBUILT = """## 定时任务
- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检
- 每 60 分钟（Asia/Shanghai）· 刷新看板 · 看板心跳
"""


class Chain:
    """一条最小可跑的交接链：真文件、假 herdr、两端各自写盘。"""

    def __init__(self, declared=DECLARED, rebuilt=REBUILT):
        self.dir = tempfile.TemporaryDirectory()
        self.add = self.dir.cleanup
        self.root = Path(self.dir.name)
        self.handoff = self.root / ".local/handoff/部署台-接管.md"
        self.handoff.parent.mkdir(parents=True)
        self.rebuilt = restart.after_path(self.handoff)
        self.declared, self.rebuilt_text = declared, rebuilt
        self.system = Mock(root=self.root)
        self.data = sample()
        self.system.snapshot.return_value = self.data
        self.system.time.return_value = 1000
        self.system.monotonic.return_value = 0
        self.system.started_ns = 0
        self.system.stamp.return_value = (1, 10)  # 交接书已存在且够新
        self.system.valid_handoff.return_value = True
        self.system.sleep = Mock()
        fresh = dict(self.data["agent"], agent_session={"value": "new-sid"})
        self.system.verify_started.return_value = fresh
        self.system.verify_awaiting.return_value = True
        self.system.prompt.side_effect = self.write

    def write(self, name, text):
        """假会话：旧会话收到提示写交接书，新会话收到提示写重列清单。"""
        if "请把在办事项" in text:
            if self.declared is not None:
                self.handoff.write_text(self.declared, encoding="utf-8")
        elif self.rebuilt_text is not None:
            Path(self.rebuilt).write_text(self.rebuilt_text, encoding="utf-8")

    def run(self):
        return restart.restart_one(self.system, restart.RESIDENTS[0], self.data)

    def prompts(self):
        return [call.args[1] for call in self.system.prompt.call_args_list]


class RequestTests(unittest.TestCase):
    def _run(self, **kwargs):
        chain = Chain(**kwargs)
        self.addCleanup(chain.add)
        return chain

    def test_old_session_is_told_to_list_every_scheduled_task_in_full(self):
        chain = self._run()
        chain.run()
        prompt = chain.prompts()[0]
        for text in ("## 定时任务", "每天 HH:MM", "每 N 分钟", "Asia/Shanghai",
                     "· 执行内容 · 身份", "一条都没有也要写「无」"):
            self.assertIn(text, prompt)

    def test_handoff_without_the_tasks_section_never_exits_the_old_session(self):
        chain = self._run(declared="# 接管\n\n## 待拍事项\n无\n")
        with self.assertRaisesRegex(ValueError, "定时任务"):
            chain.run()
        chain.system.exit_session.assert_not_called()
        chain.system.start.assert_not_called()

    def test_empty_tasks_section_in_handoff_is_refused(self):
        chain = self._run(declared="## 待拍事项\n无\n\n## 定时任务\n")
        with self.assertRaisesRegex(ValueError, "空"):
            chain.run()
        chain.system.exit_session.assert_not_called()


class TakeOverTests(unittest.TestCase):
    def _run(self, **kwargs):
        chain = Chain(**kwargs)
        self.addCleanup(chain.add)
        return chain

    def test_new_session_is_told_to_list_then_rebuild_then_list_again(self):
        chain = self._run()
        self.assertEqual(chain.run(), "")
        prompt = chain.prompts()[-1]
        for text in ("1) 先列出", "2) 对着接管书", "重复的删到只剩一条", "3) 重建完",
                     str(restart.after_path(chain.handoff))):
            self.assertIn(text, prompt)
        self.assertIn("这一步必做，清单为空也要做", prompt)

    def test_empty_pending_still_checks_the_task_list(self):
        """空待拍不等于空定时任务：没有待拍事项也必须核任务。"""
        chain = self._run()
        chain.run()
        chain.system.verify_awaiting.assert_not_called()
        self.assertIn("定时任务", chain.prompts()[-1])

    def test_missing_task_after_rebuild_fails_with_a_reason(self):
        chain = self._run(rebuilt="## 定时任务\n- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检\n")
        self.assertIn("数量不一致", chain.run())

    def test_duplicated_task_after_rebuild_fails(self):
        chain = self._run(rebuilt=REBUILT + "- 每 60 分钟（Asia/Shanghai）· 刷新看板 · 看板心跳\n")
        self.assertIn("不止一次", chain.run())

    def test_extra_task_after_rebuild_fails(self):
        chain = self._run(rebuilt=REBUILT + "- 每 30 分钟（Asia/Shanghai）· 收拾日志 · 日志清理\n")
        result = chain.run()
        self.assertIn("收拾日志", result)
        self.assertIn("不在交接书清单里", result)

    def test_nothing_rebuilt_times_out_with_a_reason(self):
        chain = self._run(rebuilt=None)
        self.assertIn("没把重列结果写进", chain.run())

    def test_stale_listing_from_the_previous_generation_is_deleted_first(self):
        chain = self._run()
        Path(chain.rebuilt).write_text("## 定时任务\n- 每 5 分钟（Asia/Shanghai）· 旧清单 · 旧身份\n",
                                       encoding="utf-8")
        chain.run()
        # 旧清单在发提示前被清掉，新会话这回写了正确的一版。
        self.assertEqual(Path(chain.rebuilt).read_text(encoding="utf-8").strip(), REBUILT.strip())

    def test_a_stale_listing_never_covers_for_a_silent_new_session(self):
        chain = self._run(rebuilt=None)
        Path(chain.rebuilt).write_text(REBUILT, encoding="utf-8")
        self.assertIn("没把重列结果写进", chain.run())


class BoundedWaitTests(unittest.TestCase):
    """模拟时钟停走时也不能死等：轮次上限与时钟谁先到都收工，且不真睡。"""

    def test_frozen_clock_still_ends_the_handoff_wait(self):
        chain = Chain(rebuilt=REBUILT)
        self.addCleanup(chain.add)
        chain.system.stamp.return_value = None      # 交接书一直没被写
        chain.system.monotonic.return_value = 0     # 且时钟停走
        with self.assertRaisesRegex(TimeoutError, "交接超时"):
            chain.run()
        self.assertLessEqual(chain.system.sleep.call_count,
                             int(restart.HANDOFF_TIMEOUT / restart.HANDOFF_POLL) + 1)
        chain.system.sleep.assert_called_with(2)

    def test_frozen_clock_still_ends_the_rebuild_wait(self):
        chain = Chain(rebuilt=None)
        self.addCleanup(chain.add)
        chain.system.monotonic.return_value = 0
        self.assertIn("没把重列结果写进", chain.run())
        self.assertLessEqual(chain.system.sleep.call_count,
                             int(restart.REBUILD_TIMEOUT / restart.REBUILD_GAP) + 1)

    def test_rebuild_wait_never_sleeps_unbounded(self):
        chain = Chain(rebuilt=None)
        self.addCleanup(chain.add)
        chain.system.sleep.reset_mock()
        chain.run()
        self.assertLessEqual(chain.system.sleep.call_count,
                             int(restart.REBUILD_TIMEOUT / restart.REBUILD_GAP) + 1)


class ReportingTests(unittest.TestCase):
    def test_a_failed_task_check_is_reported_not_swallowed(self):
        chain = Chain(rebuilt="## 定时任务\n- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检\n")
        self.addCleanup(chain.add)
        with redirect_stdout(io.StringIO()) as out:
            restart.run(chain.system)
        first = out.getvalue().strip().splitlines()[0]
        self.assertIn("未核实", first)
        self.assertIn("数量不一致", first)


if __name__ == "__main__":
    unittest.main()
