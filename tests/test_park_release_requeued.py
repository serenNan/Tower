"""恢复收尾按 uuid + 恢复代次 + 真实新 pane/sid/新任务校验；历史号被复用后不碰新任务。"""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from tower_app import tasks
from tower_plugins.hub.ledger import tasks_park
from tests.test_tasks import TasksTestCase

PARK_ID = "11111111-2222-3333-4444-555555555555"
OTHER = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
GEN = "gen000000001"
RGEN = "rgen00000001"


class ParkResolvedTest(TasksTestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = tasks.main(list(argv))
            except SystemExit as e:  # argparse 参数错（如把历史号当定位键）按 2 退出
                code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue()

    def add(self, title="货代规则修复", pane="w3J:p1"):
        code, out = self.run_cli("add", "--title", title, "--space", "w3J", "--pane", pane,
                                 "--hub", "work", "--cat", "fix", "--company", "乙方")
        self.assertEqual(code, 0, out)
        return json.loads(out)["id"]

    def ledger(self):
        with open(self.tasks_file, encoding="utf-8") as f:
            return json.load(f)

    def raw(self):
        with open(self.tasks_file, encoding="utf-8") as f:
            return f.read()

    def parked_and_released(self):
        tid = self.add()
        code, out = self.run_cli("park-prepare", str(tid), "--park-id", PARK_ID, "--generation", GEN,
                                 "--expect-pane", "w3J:p1", "--expect-session", "sess-1")
        self.assertEqual(code, 0, out)
        with patch.object(tasks_park, "pane_gone", return_value=(True, "")):
            code, out = self.run_cli("park-release", str(tid), "--park-id", PARK_ID, "--generation", GEN,
                                     "--handover", "/repo/.local/parking/" + PARK_ID + "/handover.md")
        self.assertEqual(code, 0, out)
        return tid

    def claim(self, generation=RGEN, park_generation=GEN):
        return self.run_cli("park-resume-claim", "--park-id", PARK_ID,
                            "--generation", park_generation, "--resume-generation", generation)

    def resolved(self, *extra, pane="w3J:p9", session="sess-new", task=None, generation=RGEN):
        argv = ["park-resolved", "--park-id", PARK_ID, "--resume-generation", generation,
                "--new-pane", pane, "--new-session", session]
        if task is not None:
            argv += ["--task", str(task)]
        return self.run_cli(*argv)

    def test_resolved_marks_record_restored(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        new = self.add(title="新线", pane="w3J:p9")
        code, out = self.resolved(task=new)
        self.assertEqual(code, 0, out)
        rec = self.ledger()["released"][0]
        self.assertEqual(rec["restored"]["task_id"], new)
        self.assertEqual(rec["restored"]["pane"], "w3J:p9")
        self.assertEqual(rec["restored"]["session"], "sess-new")
        self.assertEqual(rec["restored"]["resume_generation"], RGEN)

    def test_resolved_requires_matching_new_task_pane(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        new = self.add(title="新线", pane="w3J:p9")
        before = self.raw()
        code, out = self.resolved(task=new, pane="w3J:p8")
        self.assertEqual(code, 1)
        self.assertIn("窗口", out)
        self.assertEqual(self.raw(), before)

    def test_resolved_refuses_unknown_park_id(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        new = self.add(title="新线", pane="w3J:p9")
        before = self.raw()
        code, out = self.run_cli("park-resolved", "--park-id", OTHER, "--resume-generation", RGEN,
                                 "--new-pane", "w3J:p9", "--new-session", "sess-new", "--task", str(new))
        self.assertEqual(code, 1)
        self.assertIn("停放", out)
        self.assertEqual(self.raw(), before)

    def test_resolved_refuses_when_new_task_missing(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        before = self.raw()
        code, out = self.resolved(task=999, pane="w3J:p9")
        self.assertEqual(code, 1)
        self.assertIn("任务", out)
        self.assertEqual(self.raw(), before)

    def test_resolved_twice_is_idempotent_and_keeps_first_binding(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        new = self.add(title="新线", pane="w3J:p9")
        self.assertEqual(self.resolved(task=new)[0], 0)
        first = self.raw()
        self.assertEqual(self.resolved(task=new)[0], 0)
        self.assertEqual(self.raw(), first)

    def test_number_reused_by_other_task_is_never_touched(self):
        tid = self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        reused = self.add(title="别人拿到的号", pane="w3J:p9")
        self.assertEqual(reused, tid)
        before = {t["id"]: t for t in self.ledger()["tasks"]}[reused]
        code, out = self.resolved(task=reused)
        self.assertEqual(code, 0, out)
        after = {t["id"]: t for t in self.ledger()["tasks"]}[reused]
        self.assertEqual(after, before)

    def test_free_number_may_be_assigned_again_to_the_restored_line(self):
        """恢复时「新编号」是重新走 free_id 拿的：旧号还空着，分回同号是合法的正向情况。"""
        tid = self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        again = self.add(title="同一件事恢复", pane="w3J:p9")
        self.assertEqual(again, tid)  # free_id 自然分到刚空出的号，不是按历史号强占
        code, out = self.resolved(task=again)
        self.assertEqual(code, 0, out)
        rec = [r for r in self.ledger()["released"] if r.get("park_id") == PARK_ID][0]
        self.assertEqual(rec["restored"]["task_id"], again)
        self.assertEqual(rec["restored"]["pane"], "w3J:p9")
        self.assertEqual(rec["restored"]["resume_generation"], RGEN)
        live = {t["id"]: t for t in self.ledger()["tasks"]}[again]
        self.assertEqual(live["state"], "running")  # 台账里那条仍是活动线，不会因为恢复被关掉

    def test_historical_number_cannot_be_used_as_lookup_key(self):
        tid = self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        before = self.raw()
        code, out = self.run_cli("park-resolved", str(tid), "--resume-generation", RGEN,
                                 "--new-pane", "w3J:p9", "--new-session", "sess-new")
        self.assertEqual(code, 2)  # 位置参数不收历史号：只认 --park-id
        self.assertEqual(self.raw(), before)

    # ---------- 恢复代次必须先绑定：迟到的旧代次永远拒 ----------
    def test_accept_without_claim_is_refused(self):
        """没先登记恢复代次就收尾：拒。accept 不允许自己决定代次。"""
        self.parked_and_released()
        new = self.add(title="新线", pane="w3J:p9")
        before = self.raw()
        code, out = self.resolved(task=new)
        self.assertEqual(code, 1)
        self.assertIn("恢复代次", out)
        self.assertEqual(self.raw(), before)
        self.assertNotIn("restored", self.ledger()["released"][0])

    def test_late_superseded_generation_g1_never_accepted(self):
        """G1 请求超时 -> 用户重试 G2 -> 迟到的 G1 accept 先到：只能拒。"""
        self.parked_and_released()
        self.assertEqual(self.claim("rgen-A0000001")[0], 0)   # 第一次请求：G1
        self.assertEqual(self.claim(RGEN)[0], 0)              # 超时后重试：G2 覆盖
        rec = self.ledger()["released"][0]
        self.assertEqual(rec["resume"]["generation"], RGEN)
        self.assertIn("rgen-A0000001", rec["resume"]["superseded"])
        new = self.add(title="新线", pane="w3J:p9")
        before = self.raw()
        code, out = self.resolved(task=new, generation="rgen-A0000001")
        self.assertEqual(code, 1)
        self.assertIn("代次", out)
        self.assertEqual(self.raw(), before)
        self.assertNotIn("restored", self.ledger()["released"][0])
        # 当前代次 G2 仍然可以正常收尾
        code, out = self.resolved(task=new)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.ledger()["released"][0]["restored"]["resume_generation"], RGEN)

    def test_claim_writes_before_pane_exists(self):
        """绑定发生在建新窗口之前，所以此刻台账里只有代次、没有新窗口。"""
        self.parked_and_released()
        code, out = self.claim()
        self.assertEqual(code, 0, out)
        rec = self.ledger()["released"][0]
        self.assertEqual(rec["resume"]["generation"], RGEN)
        self.assertNotIn("restored", rec)
        self.assertTrue(rec["resume"]["claimed_at"])

    def test_claim_twice_same_generation_is_idempotent(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        first = self.raw()
        self.assertEqual(self.claim()[0], 0)
        self.assertEqual(self.raw(), first)

    def test_claim_requires_matching_park_generation(self):
        self.parked_and_released()
        before = self.raw()
        code, out = self.claim(park_generation="gen999999999")
        self.assertEqual(code, 1)
        self.assertIn("代次", out)
        self.assertEqual(self.raw(), before)

    def test_claim_refuses_unknown_or_unreleased_park_id(self):
        tid = self.add()
        code, out = self.run_cli("park-prepare", str(tid), "--park-id", PARK_ID, "--generation", GEN,
                                 "--expect-pane", "w3J:p1", "--expect-session", "sess-1")
        self.assertEqual(code, 0, out)
        before = self.raw()  # 只保号未释放：不接受恢复代次登记
        code, out = self.claim()
        self.assertEqual(code, 1)
        self.assertIn("停放", out)
        self.assertEqual(self.raw(), before)

    def test_claim_after_restored_with_other_generation_refuses(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        new = self.add(title="新线", pane="w3J:p9")
        self.assertEqual(self.resolved(task=new)[0], 0)
        first = self.raw()
        code, out = self.claim("rgen-BBBBBBBB")
        self.assertEqual(code, 1)
        self.assertIn("收尾", out)
        self.assertEqual(self.raw(), first)

    def test_restored_binding_is_immutable_across_generations(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        new = self.add(title="新线", pane="w3J:p9")
        self.assertEqual(self.resolved(task=new)[0], 0)
        first = self.raw()
        code, out = self.resolved(task=new, generation=RGEN, pane="w3J:p8")
        self.assertEqual(code, 1)
        self.assertEqual(self.raw(), first)

    def test_missing_new_session_refuses(self):
        self.parked_and_released()
        self.assertEqual(self.claim()[0], 0)
        new = self.add(title="新线", pane="w3J:p9")
        before = self.raw()
        code, out = self.run_cli("park-resolved", "--park-id", PARK_ID, "--resume-generation", RGEN,
                                 "--new-pane", "w3J:p9", "--task", str(new))
        self.assertEqual(code, 2)
        self.assertEqual(self.raw(), before)


if __name__ == "__main__":
    unittest.main()
