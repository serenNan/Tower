"""一键接管执行器：提交正文 -> 脱离进程组起后台 -> 核回执 -> 迁移 -> 关旧窗。

核的事（顺序即纪律）：
- submit 后台进程必须 start_new_session=True，否则关旧窗时被 SIGHUP 一起杀掉；
- 回执核不过就绝不迁移、绝不关旧窗，作业落 failed 可重试；
- 迁移全部成功才关旧窗，关前先收执行者子 pane；
- 关窗失败单独记 close_failed（迁移已完成，不能假装没接管）；
- 代次不符、正文非法、缺模型档位都在动窗口之前拒掉。
"""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.handover.handover_prompt as handover_prompt  # noqa: E402
import tower_plugins.handover.handover_runner as runner  # noqa: E402
import tower_plugins.handover.handover_store as store  # noqa: E402
import tower_plugins.handover.mirror_handover_button as hobtn  # noqa: E402

OLD, NEW = "w3J:p1", "w3J:p9"
OLD_SID, NEW_SID = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
BODY = "## 目标\n改完货代规则\n## 下一步\n跑回归\n"


def migrate_steps():
    """迁移的全部步骤名（收尾幂等「迁移已完成」按这套名字判）。"""
    import tower_plugins.handover.handover_migrate as migrate
    return list(migrate.STEPS)


def pane_row(pane, session):
    """herdr pane list 的一行：只留判身份要用的字段。"""
    return {"pane_id": pane, "agent": "claude", "cwd": "/repo/wt",
            "agent_status": "idle", "agent_session": {"value": session}}


class Env(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = {"TOWER_HANDOVER_JOBS_DIR": str(self.tmp / "jobs"), "TOWER_SHARE_DB": str(self.tmp / "shares.sqlite3"),
               "TOWER_HANDOVER_DIR": str(self.tmp / "handover"),
               "TOWER_HANDOVER_LOG": str(self.tmp / "handover.log"),
               "TOWER_TASKS_FILE": str(self.tmp / "tasks.json"),
               "TOWER_MIRROR_PINS": str(self.tmp / "pins.json"),
               "TOWER_BOARD_STATUS_DIR": str(self.tmp / "board-status"),
               "TOWER_GOALS_DIR": str(self.tmp / "goals"),
               "TOWER_BARK_PANES": str(self.tmp / "bark-panes.json"),
               "TOWER_DESKTOP_PANES": str(self.tmp / "desktop-panes.json"),
               "TOWER_TODO_FILE": str(self.tmp / "待办事项.md"),
               "TOWER_REMIND_STATE": str(self.tmp / "待办事项.reminders.json"),
               "TOWER_AGENT_MESSAGES_DB": str(self.tmp / "none.sqlite3"),
               "TOWER_HUB_PENDING": str(self.tmp / "hub-pending.md"),
               "TOWER_PIN_CMD": "",
               "HANDOVER_ACK_TIMEOUT": "0"}  # 红绿测试默认零等待：等回执的等待另外单独测
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        healthy = [pane_row(OLD, OLD_SID), pane_row(NEW, NEW_SID)]
        p = mock.patch("tower_app.features.sessions.session_live.panes", return_value=healthy)
        p.start()
        self.addCleanup(p.stop)
        self.live_rows = healthy
        self.hid = store.new_id()
        self.job = {"schema": store.SCHEMA, "id": self.hid, "created": store.now(), "state": store.AWAITING_DOC,
                    "generation": "gen1", "nonce": "n0nce", "old_pane": OLD, "old_session": OLD_SID,
                    "runtime": "claude", "cwd": "/repo/wt", "workspace": "w3J",
                    "model": "opus", "effort": "high", "role": "", "provider": "", "profile": "",
                    "task": {"id": 7, "title": "货代规则修复", "is_hub": False}, "migrated": {}}
        store.write_job(self.hid, self.job)
        self.body = self.tmp / "body.md"
        self.body.write_text(BODY, encoding="utf-8")

    def reload(self):
        return store.read_job(self.hid)

    def log_text(self):
        path = store.log_path()
        return path.read_text(encoding="utf-8") if path.exists() else ""


class TestSubmit(Env):
    def submit(self, generation="gen1", body=None):
        return runner.submit_body(self.hid, generation, str(body or self.body))

    def test_writes_body_and_doc_then_spawns_detached_worker(self):
        proc = mock.Mock(pid=4242)
        with mock.patch.object(runner.subprocess, "Popen", return_value=proc) as popen:
            got = self.submit()
        self.assertEqual(got["status"], store.LAUNCHING)
        self.assertEqual(got["pid"], 4242)
        popen.assert_called_once()
        argv, kwargs = popen.call_args[0][0], popen.call_args[1]
        self.assertEqual(argv[1:4], [str(runner._cli()), "continue", "--id"])  # 后台跑的是 continue
        self.assertIs(kwargs["start_new_session"], True, "必须脱离进程组，否则关旧窗时被 SIGHUP 带走")
        job = self.reload()
        self.assertEqual(job["state"], store.LAUNCHING)
        self.assertEqual(job["doc"]["body_sha256"], hashlib.sha256(BODY.encode()).hexdigest())
        self.assertEqual(job["doc"]["bytes"], len(BODY.encode()))
        self.assertEqual(store.read_body(self.hid), BODY)
        doc = store.read_doc(self.hid)
        self.assertIn(BODY, doc)
        self.assertIn("gen1", doc)
        self.assertIn("货代规则修复", doc)  # 新会话要知道自己接的是哪条线
        self.assertIn("\"id\": 7", doc)

    def test_generation_mismatch_is_refused_before_any_write(self):
        with mock.patch.object(runner.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                self.submit(generation="gen2")
        popen.assert_not_called()
        self.assertEqual(self.reload()["state"], store.AWAITING_DOC)
        self.assertEqual(store.read_body(self.hid), "")

    def test_already_running_is_not_submitted_twice(self):
        store.update_job(self.hid, state=store.AWAITING_ACK,
                         doc={"body_sha256": "x", "bytes": 1})
        with mock.patch.object(runner.subprocess, "Popen") as popen:
            got = self.submit()
        self.assertTrue(got["already"])
        popen.assert_not_called()

    def test_bad_bodies_are_refused(self):
        empty = self.tmp / "empty.md"
        empty.write_text("   \n", encoding="utf-8")
        big = self.tmp / "big.md"
        big.write_text("x" * (store.MAX_BODY_BYTES + 1), encoding="utf-8")
        link = self.tmp / "link.md"
        link.symlink_to(self.body)
        for path in (empty, big, link, self.tmp / "missing.md"):
            with self.assertRaises(ValueError, msg=str(path)):
                self.submit(body=path)
        self.assertEqual(self.reload()["state"], store.AWAITING_DOC)

    def test_missing_job_is_refused(self):
        with self.assertRaises(ValueError):
            runner.submit_body(store.new_id(), "gen1", str(self.body))

    def test_no_spawn_writes_everything_but_starts_no_worker(self):
        with mock.patch.object(runner.subprocess, "Popen") as popen:
            got = runner.submit_body(self.hid, "gen1", str(self.body), spawn=False)
        popen.assert_not_called()  # 只落盘：调试时先看作业，再自己跑 continue
        self.assertIs(got["spawned"], False)
        job = self.reload()
        self.assertEqual(job["state"], store.LAUNCHING)
        self.assertEqual(job["doc"]["body_sha256"], hashlib.sha256(BODY.encode()).hexdigest())
        self.assertNotIn("worker", job)

    def test_lock_is_released_before_spawning(self):
        """子进程的 continue 抢非阻塞锁：拉起它时本进程必须已经不持锁。"""
        held = []

        def spawn(handover_id):
            held.append(store.acquire(handover_id, reentrant=True))  # 子进程视角：这一下能拿到锁
            return mock.Mock(pid=4242)

        with mock.patch.object(runner, "_spawn", spawn):
            got = self.submit()
        self.assertEqual(got["pid"], 4242)
        self.assertIsNotNone(held[0], "拉起后台进程时锁还被持着，子进程会直接撞 BusyError")
        store.release_lock(held[0])

    def test_spawn_failure_lands_failed_with_reason(self):
        with mock.patch.object(runner, "_spawn", side_effect=OSError("进程表满了")):
            with self.assertRaises(runner.Failed) as got:
                self.submit()
        self.assertIn("拉起后台接管进程失败", str(got.exception))
        job = self.reload()
        self.assertEqual(job["state"], store.FAILED, "拉不起后台进程不能永远卡在 launching")
        self.assertIn("进程表满了", job["reason"])
        self.assertIn("spawn.failed", self.log_text())
        self.assertNotIn("worker", job)


class TestBodyWindow(Env):
    """submit 只在「真在等正文」那一步收正文；其余阶段要么幂等，要么明确拒。"""

    def test_repeated_submission_after_the_body_is_written_is_idempotent(self):
        """正文落盘、作业已经往后走：同一轮的重复提交，幂等返回，一个字节都不写。"""
        for state in (store.LAUNCHING, store.AWAITING_ACK, store.MIGRATING,
                      store.CLOSING, store.DONE):
            with self.subTest(state=state):
                store.write_job(self.hid, {**self.job, "state": state,
                                           "doc": {"body_sha256": "x", "bytes": 1}})
                with mock.patch.object(runner.subprocess, "Popen") as popen:
                    got = runner.submit_body(self.hid, "gen1", str(self.body))
                self.assertEqual((got["status"], got.get("already")), (state, True))
                popen.assert_not_called()
                self.assertEqual(self.reload()["state"], state)
                self.assertEqual(store.read_body(self.hid), "", "重复提交不该重写正文")

    def test_a_job_that_moved_on_without_a_body_is_refused(self):
        """没落盘正文却已过了 awaiting_doc：这不是重复提交，是坏掉的作业，不能拿新正文糊上。"""
        for state in (store.LAUNCHING, store.AWAITING_ACK, store.MIGRATING, store.CLOSING):
            with self.subTest(state=state):
                store.write_job(self.hid, {**self.job, "state": state})
                with mock.patch.object(runner.subprocess, "Popen") as popen:
                    with self.assertRaises(ValueError) as got:
                        runner.submit_body(self.hid, "gen1", str(self.body))
                self.assertIn("续跑", str(got.exception))
                popen.assert_not_called()
                self.assertEqual(self.reload()["state"], state)
                self.assertEqual(store.read_body(self.hid), "")

    def test_a_dead_after_submit_job_is_refused_not_silently_rewritten(self):
        """failed/close_failed 是「已经动过现场」的作业：再交正文会盖掉它，只能续跑。"""
        for state in (store.FAILED, store.CLOSE_FAILED):
            with self.subTest(state=state):
                store.write_job(self.hid, {**self.job, "state": state, "reason": "等不到回执"})
                with self.assertRaises(ValueError) as got:
                    runner.submit_body(self.hid, "gen1", str(self.body))
                self.assertIn("续跑", str(got.exception))
                self.assertEqual(self.reload()["state"], state)
                self.assertEqual(store.read_body(self.hid), "")

    def test_an_unlocked_job_cannot_be_resubmitted(self):
        """人工解锁过的作业是「这次作废」：不许再交正文把它救回来。"""
        store.write_job(self.hid, {**self.job, "state": store.FAILED,
                                   "unlocked": store.now(),
                                   "reason": "人工解锁：未迁移、新会话已不在场，可重新发起"})
        with self.assertRaises(ValueError) as got:
            runner.submit_body(self.hid, "gen1", str(self.body))
        self.assertIn("解锁", str(got.exception))
        self.assertEqual(store.read_body(self.hid), "")


class TestContinueGuards(Env):
    """continue 跑之前先核状态：解锁作废的、还没交正文的，一律不动作业。"""

    def test_an_unlocked_job_cannot_be_continued(self):
        store.write_job(self.hid, {**self.job, "state": store.FAILED,
                                   "unlocked": store.now()})
        with mock.patch("tower_app.features.sessions.session_panes.new_pane") as new_pane:
            with self.assertRaises(runner.Failed) as got:
                runner.run_takeover(self.hid)
        new_pane.assert_not_called()
        self.assertIn("解锁", str(got.exception))
        job = self.reload()
        self.assertEqual(job["state"], store.FAILED)
        self.assertTrue(job.get("unlocked"))

    def test_a_job_that_never_got_its_body_is_refused(self):
        with mock.patch("tower_app.features.sessions.session_panes.new_pane") as new_pane:
            with self.assertRaises(runner.Failed) as got:
                runner.run_takeover(self.hid)
        new_pane.assert_not_called()
        self.assertIn("正文", str(got.exception))
        self.assertEqual(self.reload()["state"], store.AWAITING_DOC)


class TestSpawnKeepsTheChildBeat(Env):
    """拉子进程之后父进程不许再写作业：写完一轮的子进程会被父进程的心跳钉成「还在跑」。"""

    def test_parent_does_not_touch_a_job_the_child_already_finished(self):
        def spawn(handover_id):
            # 子进程视角：抢到锁、干完、落终态并清掉执行者
            store.update_job(handover_id, state=store.DONE, worker={})
            return mock.Mock(pid=7777)

        with mock.patch.object(runner, "_spawn", spawn):
            runner.submit_body(self.hid, "gen1", str(self.body))
        job = self.reload()
        self.assertEqual(job["state"], store.DONE)
        self.assertEqual(job["worker"], {}, "父进程又把执行者心跳写回来了，这条作业会被当成还在跑")

    def test_resume_does_not_touch_a_job_the_child_already_finished(self):
        store.update_job(self.hid, state=store.FAILED, reason="等不到回执")

        def spawn(handover_id):
            store.update_job(handover_id, state=store.DONE, worker={})
            return mock.Mock(pid=8888)

        with mock.patch.object(runner, "_spawn", spawn):
            runner.resume(self.hid)
        job = self.reload()
        self.assertEqual(job["state"], store.DONE)
        self.assertEqual(job["worker"], {}, "续跑也不许父进程给已完成的作业补心跳")


class TestLaunch(Env):
    def test_opens_pane_starts_same_runtime_and_records_identity(self):
        opened = {}

        def new_pane(space, cwd, label):
            opened.update(space=space, cwd=cwd, label=label)
            return NEW

        started = {}
        with mock.patch("tower_app.features.sessions.session_panes.new_pane", new_pane), \
                mock.patch("tower_app.features.sessions.session_panes.start",
                           lambda pane, rt, tail, name: started.update(pane=pane, rt=rt, tail=tail, name=name)), \
                mock.patch("tower_app.features.sessions.session_panes.session_of", return_value=NEW_SID):
            job = runner._launch(self.hid, self.reload())
        self.assertEqual(opened["space"], "w3J")
        self.assertEqual(opened["label"], "#7 货代规则修复")
        self.assertEqual((started["rt"], started["tail"]), ("claude", ["--model", "opus", "--effort", "high"]))
        self.assertEqual((job["new_pane"], job["new_session"]), (NEW, NEW_SID))
        self.assertEqual(job["state"], store.AWAITING_ACK)

    def test_missing_workspace_fails_before_touching_herdr(self):
        store.update_job(self.hid, workspace="", cwd="")
        with mock.patch("tower_app.features.sessions.session_panes.new_pane") as new_pane:
            with self.assertRaises(runner.Failed):
                runner._launch(self.hid, self.reload())
        new_pane.assert_not_called()

    def test_no_model_is_refused_not_defaulted(self):
        store.update_job(self.hid, model="", effort="")
        with mock.patch("tower_app.features.sessions.session_panes.new_pane", return_value=NEW), \
                mock.patch("tower_app.features.sessions.session_panes.start") as start:
            with self.assertRaises(runner.Failed):
                runner._launch(self.hid, self.reload())
        start.assert_not_called()

    def test_agy_uses_launch_args_with_skip_permissions(self):
        store.update_job(self.hid, runtime="agy", model="gemini-4-neon-high", effort="high")
        started = {}
        with mock.patch("tower_app.features.sessions.session_panes.new_pane", return_value=NEW), \
                mock.patch("tower_app.features.sessions.session_panes.start",
                           lambda pane, rt, tail, name: started.update(rt=rt, tail=tail)), \
                mock.patch("tower_plugins.ai_agy.tool.live_sid", return_value=NEW_SID), \
                mock.patch("tower_plugins.ai_agy.records.transcript_path",
                           return_value=str(self.tmp / "t.jsonl")):
            runner._launch(self.hid, self.reload())
        self.assertEqual(started["rt"], "agy")
        self.assertIn("--dangerously-skip-permissions", started["tail"])
        self.assertIn("gemini-4-neon-high", started["tail"])

    def test_launch_is_resumable(self):
        store.update_job(self.hid, new_pane=NEW, new_session=NEW_SID)
        with mock.patch("tower_app.features.sessions.session_panes.new_pane") as new_pane:
            job = runner._launch(self.hid, self.reload())
        new_pane.assert_not_called()
        self.assertEqual(job["new_pane"], NEW)


class TestAck(Env):
    def setUp(self):
        super().setUp()
        store.update_job(self.hid, state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         doc={"body_sha256": hashlib.sha256(BODY.encode()).hexdigest(), "bytes": len(BODY)})
        self.marker = "HANDOVER-ACK gen1:" + hashlib.sha256(BODY.encode()).hexdigest()[:12] + ":n0nce"
        self.transcript = self.tmp / "new.jsonl"
        self.transcript.write_text("", encoding="utf-8")

    def prompt_calls(self):
        seen = []

        def prompt(pane, text):
            seen.append((pane, text))
        return seen, mock.patch("tower_app.features.sessions.session_panes.prompt", prompt)

    def test_prompts_new_pane_and_waits_for_the_exact_line(self):
        seen, patcher = self.prompt_calls()
        with patcher, \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of",
                           return_value=str(self.transcript)), \
                mock.patch("tower_plugins.handover.handover_ack.wait", return_value=True) as wait:
            job = runner._ack(self.hid, self.reload())
        self.assertEqual(seen[0][0], NEW)
        self.assertIn(str(store.doc_path(self.hid)), seen[0][1])  # 让新会话先去读交接书
        self.assertIn(self.marker, seen[0][1])
        self.assertEqual(wait.call_args[0][1], self.marker)
        self.assertTrue(job["acked"])

    def test_no_ack_means_no_migration_and_no_close(self):
        _seen, patcher = self.prompt_calls()
        with patcher, \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of",
                           return_value=str(self.transcript)), \
                mock.patch("tower_plugins.handover.handover_ack.wait", return_value=False), \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate_all, \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result") as herdr:
            with self.assertRaises(runner.Failed) as got:
                runner.run_takeover(self.hid)
        self.assertIn("等不到新会话的接管回执", str(got.exception))
        migrate_all.assert_not_called()
        herdr.assert_not_called()
        job = self.reload()
        self.assertFalse(job.get("acked"))
        self.assertNotEqual(job["state"], store.DONE)

    def test_already_acked_does_not_re_prompt(self):
        store.update_job(self.hid, acked=True)
        seen, patcher = self.prompt_calls()
        with patcher:  # Env 已给「两端都在且身份对得上」的实况
            job = runner._ack(self.hid, self.reload())
        self.assertEqual(seen, [])
        self.assertTrue(job["acked"])

    def test_missing_hash_cannot_produce_a_marker(self):
        store.update_job(self.hid, doc={})
        with self.assertRaises(runner.Failed):
            runner._ack(self.hid, self.reload())

    def test_missing_transcript_is_refused(self):
        _seen, patcher = self.prompt_calls()
        with patcher, \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of", return_value=""):
            with self.assertRaises(runner.Failed) as got:
                runner._ack(self.hid, self.reload())
        self.assertIn("找不到新会话", str(got.exception))


class TestRunTakeoverFinishOnly(Env):
    """入口 run_takeover：回执已核 + 迁移全做完时只剩关窗收尾。

    这条路的真实场景：旧窗自己先没了（用户手动关了/进程崩了），新会话已收下整份台账。
    此时不能再走 _ack/_migrate 那两道「两端都得 live」的闸——那样会把一条只剩关窗的作业
    永远挡在 failed 上，_close 的幂等收尾永远够不着。
    """

    def finished(self, **fields):
        patch = {"state": store.MIGRATING, "new_pane": NEW, "new_session": NEW_SID, "acked": True,
                 "migrated": {name: {"ok": True} for name in migrate_steps()}}
        patch.update(fields)
        store.update_job(self.hid, **patch)
        return self.reload()

    def live(self, *rows):
        return mock.patch("tower_app.features.sessions.session_live.panes",
                          return_value=list(rows))

    def chain(self):
        kids = mock.patch("tower_app.features.sessions.session_panes.close_children")
        herdr = mock.patch("tower_app.features.sessions.session_panes.herdr_result")
        return kids, herdr

    def test_a_finished_takeover_whose_old_window_is_already_gone_ends_as_done(self):
        self.finished()
        kids, herdr = self.chain()
        with self.live(pane_row(NEW, NEW_SID)), kids as ck, herdr as hd:
            job = runner.run_takeover(self.hid)
        ck.assert_not_called()
        hd.assert_not_called()
        self.assertEqual(job["state"], store.DONE)
        self.assertEqual(job["closed_children"], [], "旧窗已经没了，它名下的子窗一个也不许去收")
        self.assertEqual(job["new_url"], "/s/" + NEW)
        self.assertIn("gone_already", self.log_text())

    def test_the_finishing_path_never_prompts_or_migrates_again(self):
        self.finished()
        kids, herdr = self.chain()
        with self.live(pane_row(NEW, NEW_SID)), kids, herdr, \
                mock.patch("tower_app.features.sessions.session_panes.prompt") as prompt, \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            runner.run_takeover(self.hid)
        prompt.assert_not_called()
        migrate.assert_not_called()

    def test_a_finished_takeover_still_closes_a_live_old_window(self):
        self.finished()
        with self.live(pane_row(OLD, OLD_SID), pane_row(NEW, NEW_SID)), \
                mock.patch("tower_app.features.sessions.session_panes.close_children",
                           return_value=["w3J:p3"]), \
                mock.patch("tower_app.features.sessions.session_panes.pane_ids",
                           side_effect=[{OLD}, set()]), \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result", return_value="{}"), \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            job = runner.run_takeover(self.hid)
        migrate.assert_not_called()
        self.assertEqual(job["state"], store.DONE)
        self.assertEqual(job["closed_children"], ["w3J:p3"])

    def test_an_unfinished_takeover_is_refused_without_side_effects(self):
        self.finished(migrated={"pins": {"ok": True}})
        kids, herdr = self.chain()
        with self.live(pane_row(NEW, NEW_SID)), kids as ck, herdr as hd, \
                mock.patch("tower_app.features.sessions.session_panes.prompt") as prompt, \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            with self.assertRaises(runner.Failed) as got:
                runner.run_takeover(self.hid)
        self.assertIn("旧窗口", str(got.exception))
        prompt.assert_not_called()
        migrate.assert_not_called()
        ck.assert_not_called()
        hd.assert_not_called()
        job = self.reload()
        self.assertNotEqual(job["state"], store.DONE)
        self.assertEqual(job["state"], store.FAILED)
        self.assertEqual(job["failed_step"], "migrate")

    def test_a_finished_takeover_whose_new_session_changed_hands_is_refused(self):
        self.finished()
        kids, herdr = self.chain()
        with self.live(pane_row(NEW, "somebody-else")), kids as ck, herdr as hd:
            with self.assertRaises(runner.Failed) as got:
                runner.run_takeover(self.hid)
        self.assertIn("不是这次接管起的", str(got.exception))
        ck.assert_not_called()
        hd.assert_not_called()
        self.assertEqual(self.reload()["state"], store.FAILED)

    def test_a_finished_takeover_whose_new_window_is_gone_is_refused(self):
        self.finished()
        kids, herdr = self.chain()
        with self.live(), kids as ck, herdr as hd:
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        ck.assert_not_called()
        hd.assert_not_called()
        self.assertEqual(self.reload()["state"], store.FAILED)

    def test_an_unacked_job_never_takes_the_finishing_path(self):
        """回执没核过就不许跳过发提示：迁移全绿也不行（迁移全绿但没回执只能是伪造的作业）。"""
        self.finished(acked=False, migrated={name: {"ok": True} for name in migrate_steps()},
                      prompted=None)
        kids, herdr = self.chain()
        with self.live(pane_row(NEW, NEW_SID)), kids as ck, herdr as hd, \
                mock.patch("tower_app.features.sessions.session_panes.prompt",
                           side_effect=RuntimeError("不测这条路")), \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of",
                           return_value=str(self.tmp / "t.jsonl")):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        ck.assert_not_called()
        hd.assert_not_called()
        self.assertNotEqual(self.reload()["state"], store.DONE)


class TestClose(Env):
    def setUp(self):
        super().setUp()
        store.update_job(self.hid, state=store.MIGRATING, new_pane=NEW, new_session=NEW_SID, acked=True)

    def test_closes_children_first_then_old_pane(self):
        order = []

        def herdr(*argv, **_kw):
            order.append(argv)
            return "{}"

        with mock.patch("tower_app.features.sessions.session_panes.close_children",
                        lambda pane: (order.append(("children", pane)), ["w3J:p3"])[1]), \
                mock.patch("tower_app.features.sessions.session_panes.pane_ids",
                           side_effect=[{OLD}, set()]), \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result", herdr):
            job = runner._close(self.hid, self.reload())
        self.assertEqual(order[0], ("children", OLD))  # 先收执行者
        self.assertEqual(order[1], ("pane", "close", OLD))
        self.assertEqual(job["state"], store.DONE)
        self.assertEqual(job["new_url"], "/s/" + NEW)
        self.assertEqual(job["closed_children"], ["w3J:p3"])

    def test_old_pane_still_there_is_close_failed(self):
        with mock.patch("tower_app.features.sessions.session_panes.close_children", return_value=[]), \
                mock.patch("tower_app.features.sessions.session_panes.pane_ids", return_value={OLD}), \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result", return_value="{}"):
            with self.assertRaises(runner.Failed):
                runner._close(self.hid, self.reload())
        job = self.reload()
        self.assertEqual(job["state"], store.CLOSE_FAILED)
        self.assertIn("关了还在", job["reason"])

    def test_herdr_failure_is_close_failed_not_done(self):
        with mock.patch("tower_app.features.sessions.session_panes.close_children",
                        side_effect=RuntimeError("herdr 无回应")), \
                mock.patch("tower_app.features.sessions.session_panes.pane_ids", return_value={OLD}):
            with self.assertRaises(runner.Failed) as got:
                runner._close(self.hid, self.reload())
        self.assertIn("迁移已完成", str(got.exception))
        self.assertEqual(self.reload()["state"], store.CLOSE_FAILED)


class TestOldIdentity(Env):
    """关旧窗/子窗、迁移之前都要重查旧会话身份：查不到或换了人就不许动现场。"""

    def setUp(self):
        super().setUp()
        store.update_job(self.hid, state=store.MIGRATING, new_pane=NEW, new_session=NEW_SID, acked=True)

    def test_close_refuses_when_the_old_session_identity_cannot_be_read(self):
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        side_effect=RuntimeError("herdr 无回应")), \
                mock.patch("tower_app.features.sessions.session_panes.close_children") as kids, \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result") as herdr:
            with self.assertRaises(runner.Failed) as got:
                runner._close(self.hid, self.reload())
        kids.assert_not_called()
        herdr.assert_not_called()
        self.assertIn("身份", str(got.exception))
        self.assertNotEqual(self.reload()["state"], store.DONE)

    def test_close_refuses_when_the_old_pane_now_runs_another_session(self):
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, "somebody-else")]), \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result") as herdr:
            with self.assertRaises(runner.Failed) as got:
                runner._close(self.hid, self.reload())
        herdr.assert_not_called()
        self.assertIn("不是接管时的", str(got.exception))

    def test_close_proceeds_when_the_old_identity_matches(self):
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, OLD_SID)]), \
                mock.patch("tower_app.features.sessions.session_panes.close_children",
                           return_value=[]), \
                mock.patch("tower_app.features.sessions.session_panes.pane_ids",
                           side_effect=[{OLD}, set()]), \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result", return_value="{}"):
            job = runner._close(self.hid, self.reload())
        self.assertEqual(job["state"], store.DONE)

    def test_migration_refuses_when_the_old_pane_changed_hands(self):
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, "somebody-else")]), \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            with self.assertRaises(runner.Failed) as got:
                runner._migrate(self.hid, self.reload())
        migrate.assert_not_called()
        self.assertIn("不是登记的", str(got.exception))
        self.assertEqual(self.reload()["state"], store.FAILED)

    def test_migration_refuses_when_the_old_identity_is_unreadable(self):
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        side_effect=RuntimeError("herdr 无回应")), \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            with self.assertRaises(runner.Failed):
                runner._migrate(self.hid, self.reload())
        migrate.assert_not_called()

    def rows(self, old=(OLD, OLD_SID), new=(NEW, NEW_SID)):
        """两端身份实况：默认两端都在且与登记一致；给 False 表示那一端不出现。"""
        return [pane_row(pair[0], pair[1]) for pair in (old, new) if pair]

    def test_a_job_without_a_recorded_old_session_cannot_migrate(self):
        """没登记旧会话 id = 不知道那是谁，不许迁移（不能拿「没登记」当「已确认」）。"""
        store.update_job(self.hid, old_session="")
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=self.rows()), \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            with self.assertRaises(runner.Failed) as got:
                runner._migrate(self.hid, self.reload())
        migrate.assert_not_called()
        self.assertIn("旧窗口", str(got.exception))

    def test_a_job_without_a_recorded_new_session_never_gets_a_prompt(self):
        """新会话 id 空 = 认不出是谁，不许发提示。"""
        self.ack_env()
        store.update_job(self.hid, new_session="")
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=self.rows()), \
                mock.patch("tower_app.features.sessions.session_panes.prompt") as prompt:
            with self.assertRaises(runner.Failed) as got:
                runner._ack(self.hid, self.reload())
        prompt.assert_not_called()
        self.assertIn("认不出", str(got.exception))

    def test_a_job_without_a_recorded_new_session_is_reported_as_unknown(self):
        """没登记新会话 id 自己就是「认不出」，别拿旧窗先没了当借口。"""
        self.ack_env()
        store.update_job(self.hid, new_session="")
        got = runner._live_identity(self.reload(), "new")
        self.assertEqual(got["where"], store.UNKNOWN)
        self.assertIn("没登记会话 id", runner._why_not_this_side("new", got))

    def test_migration_refuses_when_the_new_window_is_not_the_recorded_session(self):
        """迁移前也要核新会话：新窗换了人，迁过去等于把台账指向别人。"""
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=self.rows(new=(NEW, "somebody-else"))), \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            with self.assertRaises(runner.Failed) as got:
                runner._migrate(self.hid, self.reload())
        migrate.assert_not_called()
        self.assertIn("不是登记的", str(got.exception))
        self.assertEqual(self.reload()["state"], store.FAILED)

    def test_migration_refuses_when_the_new_window_is_gone(self):
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, OLD_SID)]), \
                mock.patch("tower_plugins.handover.handover_migrate.migrate_all") as migrate:
            with self.assertRaises(runner.Failed):
                runner._migrate(self.hid, self.reload())
        migrate.assert_not_called()

    def test_acked_job_is_still_rechecked_before_migrating(self):
        """回执已核过也要重查身份：回执之后窗口完全可能换人。"""
        store.update_job(self.hid, acked=True)
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=self.rows(new=(NEW, "somebody-else"))):
            with self.assertRaises(runner.Failed):
                runner._ack(self.hid, self.reload())

    def test_close_skips_a_gone_old_window_only_after_migration_finished(self):
        """旧窗自己没了 + 迁移已做完 = 收尾幂等跳过，一个子窗也不收。"""
        store.update_job(self.hid, migrated={name: {"ok": True} for name in migrate_steps()})
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=self.rows(old=False)), \
                mock.patch("tower_app.features.sessions.session_panes.close_children") as kids, \
                mock.patch("tower_app.features.sessions.session_panes.herdr_result") as herdr:
            job = runner._close(self.hid, self.reload())
        kids.assert_not_called()
        herdr.assert_not_called()
        self.assertEqual(job["state"], store.DONE)

    def test_close_refuses_a_gone_old_window_with_partial_migration(self):
        store.update_job(self.hid, migrated={"pins": {"ok": True}})
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=self.rows(old=False)), \
                mock.patch("tower_app.features.sessions.session_panes.close_children") as kids:
            with self.assertRaises(runner.Failed):
                runner._close(self.hid, self.reload())
        kids.assert_not_called()
        self.assertNotEqual(self.reload()["state"], store.DONE)

    def ack_env(self):
        """核回执要的那套作业字段：代次、正文哈希、新窗身份。"""
        store.update_job(self.hid, state=store.AWAITING_ACK, acked=False,
                         new_pane=NEW, new_session=NEW_SID,
                         doc={"body_sha256": hashlib.sha256(BODY.encode()).hexdigest(),
                              "bytes": len(BODY)})

    def test_a_new_window_without_a_session_id_counts_as_unknown(self):
        """新窗在、会话身份空 = unknown：不许当成「已确认」往前跑。"""
        self.ack_env()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=self.rows(new=(NEW, ""))), \
                mock.patch("tower_app.features.sessions.session_panes.prompt") as prompt:
            with self.assertRaises(runner.Failed) as got:
                runner._ack(self.hid, self.reload())
        prompt.assert_not_called()
        self.assertIn("认不出", str(got.exception))

    def test_a_window_that_is_gone_is_not_the_same_as_unknown_for_ack(self):
        """窗口真没了也不许发提示：两端都得 live 且身份相等，缺一端就落失败。"""
        self.ack_env()
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]), \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of",
                           return_value=str(self.tmp / "t.jsonl")), \
                mock.patch("tower_app.features.sessions.session_panes.prompt") as prompt:
            with self.assertRaises(runner.Failed) as got:
                runner._ack(self.hid, self.reload())
        prompt.assert_not_called()
        self.assertIn("已经不在了", str(got.exception))


class TestRunTakeover(Env):
    def test_done_job_is_a_no_op(self):
        store.update_job(self.hid, state=store.DONE)
        with mock.patch.object(runner, "_launch") as launch:
            run = runner.run_takeover(self.hid)
        launch.assert_not_called()
        self.assertEqual(run["state"], store.DONE)

    def test_happy_path_runs_four_steps_in_order(self):
        seen = []
        store.update_job(self.hid, state=store.LAUNCHING)
        with mock.patch.object(runner, "_launch", side_effect=lambda i, j: (seen.append("launch"), dict(j))[1]), \
                mock.patch.object(runner, "_ack", side_effect=lambda i, j: (seen.append("ack"), {"acked": True})[1]), \
                mock.patch.object(runner, "_migrate", side_effect=lambda i, j: (seen.append("migrate"), {"state": store.MIGRATING})[1]), \
                mock.patch.object(runner, "_close", side_effect=lambda i, j: (seen.append("close"), {"state": store.DONE})[1]):
            got = runner.run_takeover(self.hid)
        self.assertEqual(seen, ["launch", "ack", "migrate", "close"])
        self.assertEqual(got["state"], store.DONE)
        self.assertIn("takeover.start", self.log_text())

    def test_step_failure_is_logged_and_does_not_report_done(self):
        store.update_job(self.hid, state=store.LAUNCHING)
        with mock.patch.object(runner, "_launch", side_effect=runner.Failed("起不了新会话")):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        self.assertIn("takeover.failed", self.log_text())
        self.assertNotEqual(self.reload()["state"], store.DONE)

    def test_unexpected_migration_error_lands_failed_with_reason(self):
        """sqlite3.Error 之类的意外不能直接冒出去，否则作业停在 migrating 且没有 reason。"""
        store.update_job(self.hid, state=store.MIGRATING, new_pane=NEW, new_session=NEW_SID, acked=True)
        with mock.patch("tower_plugins.handover.handover_migrate.migrate_all",
                        side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(runner.Failed) as got:
                runner.run_takeover(self.hid)
        self.assertIn("database is locked", str(got.exception))
        job = self.reload()
        self.assertEqual(job["state"], store.FAILED)
        self.assertIn("database is locked", job["reason"])

    def test_unexpected_error_after_closing_stage_lands_close_failed(self):
        store.update_job(self.hid, state=store.CLOSING, new_pane=NEW, new_session=NEW_SID, acked=True)

        def boom(*_a, **_k):
            raise OSError("herdr 无回应")

        with mock.patch.object(runner, "_launch", lambda i, j: j), \
                mock.patch.object(runner, "_ack", lambda i, j: j), \
                mock.patch.object(runner, "_migrate", lambda i, j: j), \
                mock.patch.object(runner, "_close", side_effect=boom):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        job = self.reload()
        self.assertEqual(job["state"], store.CLOSE_FAILED)
        self.assertIn("herdr 无回应", job["reason"])

    def test_unexpected_error_while_launching_lands_failed(self):
        store.update_job(self.hid, state=store.LAUNCHING)
        with mock.patch.object(runner, "_launch", side_effect=OSError("磁盘满了")):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        job = self.reload()
        self.assertEqual(job["state"], store.FAILED)
        self.assertIn("磁盘满了", job["reason"])

    def test_failed_step_is_written_into_the_job_not_only_the_log(self):
        """只记日志 = 作业停在中间态且没有原因，用户与续跑者都不知道卡在哪一步。"""
        store.update_job(self.hid, state=store.MIGRATING, new_pane=NEW, new_session=NEW_SID, acked=True)
        with mock.patch.object(runner, "_migrate", side_effect=runner.Failed("迁移时写库失败")):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        job = self.reload()
        self.assertEqual(job["state"], store.FAILED)
        self.assertIn("迁移时写库失败", job["reason"])
        self.assertEqual(job["failed_step"], "migrate")

    def test_failure_while_closing_keeps_close_failed(self):
        store.update_job(self.hid, state=store.CLOSING, new_pane=NEW, new_session=NEW_SID, acked=True)
        with mock.patch.object(runner, "_launch", lambda i, j: j), \
                mock.patch.object(runner, "_ack", lambda i, j: j), \
                mock.patch.object(runner, "_migrate", lambda i, j: j), \
                mock.patch.object(runner, "_close", side_effect=runner.Failed("旧窗口关不掉")):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        job = self.reload()
        self.assertEqual(job["state"], store.CLOSE_FAILED)
        self.assertIn("旧窗口关不掉", job["reason"])
        self.assertEqual(job["failed_step"], "close")

    def test_an_earlier_close_failed_reason_is_never_downgraded_to_failed(self):
        store.update_job(self.hid, state=store.CLOSING, new_pane=NEW, new_session=NEW_SID, acked=True)
        with mock.patch.object(runner, "_launch", lambda i, j: j), \
                mock.patch.object(runner, "_ack", lambda i, j: j), \
                mock.patch.object(runner, "_migrate", lambda i, j: j), \
                mock.patch.object(runner, "_close", side_effect=runner.Failed("关窗超时")):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        store.update_job(self.hid, state=store.FAILED)
        with mock.patch.object(runner, "_launch", side_effect=runner.Failed("再续跑一次又失败")):
            with self.assertRaises(runner.Failed):
                runner.run_takeover(self.hid)
        self.assertEqual(self.reload()["state"], store.FAILED)


class TestPrompt(Env):
    def test_inject_marks_before_sending_and_never_repeats(self):
        store.update_job(self.hid, injection=None)
        sent = []
        with mock.patch("tower_app.features.sessions.session_panes.prompt",
                        lambda pane, text: sent.append((pane, text))):
            first = handover_prompt.inject(self.hid)
            second = handover_prompt.inject(self.hid)
        self.assertEqual(len(sent), 1, "同一轮只注入一次")
        self.assertEqual(sent[0][0], OLD)
        self.assertTrue(first["ok"] and second["deferred"])
        self.assertEqual(self.reload()["injection"]["state"], "sent")

    def test_inject_failure_keeps_unknown_state_and_does_not_resend(self):
        store.update_job(self.hid, injection=None)
        with mock.patch("tower_app.features.sessions.session_panes.prompt",
                        side_effect=RuntimeError("herdr 挂了")) as prompt:
            with self.assertRaises(ValueError):
                handover_prompt.inject(self.hid)
            again = handover_prompt.inject(self.hid)
        self.assertEqual(prompt.call_count, 1)
        self.assertTrue(again["deferred"])
        self.assertEqual(self.reload()["injection"]["state"], "unknown")

    def test_prompt_text_carries_command_and_no_user_content(self):
        text = handover_prompt.text(self.hid)
        self.assertIn(str(store.body_path(self.hid)), text)
        self.assertIn("handover_cli.py", text)
        self.assertIn("submit", text)
        self.assertIn("不要自己开新窗口", text)
        self.assertNotIn(BODY, text)  # 提示词不夹用户/会话正文

    def test_hub_gets_three_section_instructions(self):
        store.update_job(self.hid, task={"id": 7, "is_hub": True})
        text = handover_prompt.text(self.hid)
        for section in ("已闭环", "等用户拍板", "在跑会话"):
            self.assertIn(section, text)

    def test_missing_generation_cannot_be_injected(self):
        store.update_job(self.hid, generation="")
        with self.assertRaises(ValueError):
            handover_prompt.text(self.hid)


class TestStates(unittest.TestCase):
    """状态名是对外合同：字面值写反了，页面文案与后端状态就对不上。"""

    def test_terminal_literals_are_not_swapped(self):
        self.assertEqual(store.FAILED, 'failed')
        self.assertEqual(store.CLOSE_FAILED, 'close_failed')
        self.assertEqual(store.TERMINAL, (store.DONE, 'failed', 'close_failed'))

    def test_ui_stage_labels_cover_every_state(self):
        for state in store.STAGES + store.TERMINAL:
            self.assertIn(f'{state}:"', hobtn.JS, state)
        self.assertIn('failed:"接管失败"', hobtn.JS)
        self.assertIn('close_failed:"迁移完成但旧窗口没关掉"', hobtn.JS)

    def test_active_job_lookup_ignores_terminal_states(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.dict(os.environ, {"TOWER_HANDOVER_JOBS_DIR": str(Path(tmp.name) / "jobs"),
                                         "TOWER_HANDOVER_DIR": str(Path(tmp.name) / "handover")})
        p.start()
        self.addCleanup(p.stop)
        for state in store.TERMINAL:
            hid = store.new_id()
            store.write_job(hid, {"id": hid, "state": state, "old_pane": OLD})
        self.assertIsNone(store.active_job_for(OLD))
        hid = store.new_id()
        store.write_job(hid, {"id": hid, "state": store.AWAITING_DOC, "old_pane": OLD})
        self.assertEqual(store.active_job_for(OLD)["id"], hid)
        self.assertIsNone(store.active_job_for(NEW))


if __name__ == "__main__":
    unittest.main()
