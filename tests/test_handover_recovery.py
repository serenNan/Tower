"""接管作业的续跑/解锁与常驻台落点核准：卡死的现场各一条红测。

两条真实卡死：
1. 作业 5dadfddc 停在 awaiting_ack：「找不到新会话 XXX 的记录文件」——新会话刚起、还没写下
   第一条消息，记录文件根本没生成；旧作业就一直算「进行中」，再点按钮永远 409、旧窗口永不关。
2. 部署台显式 `--worktree clientgg-pstar-dual`，新会话就落在 worktrees 下，而校验拿
   `agent cwd`（仓库根）去比，判「新会话工作目录与原 Claude 不同」，白关一次旧会话。
"""
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import tower_plugins.handover.handover_ack as ack  # noqa: E402
import tower_plugins.handover.handover_initiate as initiate  # noqa: E402
import tower_plugins.handover.handover_runner as runner  # noqa: E402
import tower_plugins.handover.handover_store as store  # noqa: E402
import tower_app.features.sessions.resident.resident_restart_target as target  # noqa: E402
import tower_app.features.sessions.resident.resident_restart_runtime as runtime  # noqa: E402

OLD, NEW = "w3J:p1", "w3J:p9"
OLD_SID = "11111111-1111-4111-8111-111111111111"
NEW_SID = "22222222-2222-4222-8222-222222222222"
BODY = "## 目标\n改完货代规则\n## 下一步\n跑回归\n"


def job(**fields):
    got = {"schema": store.SCHEMA, "id": store.new_id(), "created": store.now(),
           "generation": "gen1", "nonce": "n0nce", "state": store.AWAITING_DOC,
           "old_pane": OLD, "old_session": OLD_SID, "runtime": "claude",
           "cwd": "/repo/wt", "workspace": "w3J", "model": "opus", "effort": "high",
           "role": "", "provider": "", "profile": "",
           "task": {"id": 7, "title": "货代规则修复", "is_hub": False}, "migrated": {}}
    got.update(fields)
    return got


def _dead():
    """执行者早已死掉的心跳（现场遗留作业没有 beat，一律当死）。"""
    return {"pid": 1, "beat": time.strftime("%Y-%m-%dT%H:%M:%S",
                                            time.localtime(time.time() - 3600))}


def pane_row(pane, session):
    """herdr pane list 的一行：只留判身份要用的字段。"""
    return {"pane_id": pane, "agent": "claude", "cwd": "/repo/wt",
            "agent_status": "idle", "agent_session": {"value": session}}


def both_live():
    """两端都在、身份与作业登记一致的实况：这是接管能往前走的唯一前提。"""
    return [pane_row(OLD, OLD_SID), pane_row(NEW, NEW_SID)]


def unlock_code(handover_id):
    import tower_plugins.handover.handover_cli as handover_cli
    return 200 if handover_cli.main(["unlock", "--id", handover_id]) == 0 else 409


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = {"TOWER_HANDOVER_JOBS_DIR": str(self.tmp / "jobs"), "TOWER_SHARE_DB": str(self.tmp / "shares.sqlite3"),
               "TOWER_HANDOVER_DIR": str(self.tmp / "handover"),
               "TOWER_HANDOVER_LOG": str(self.tmp / "handover.log"),
               "HANDOVER_ACK_TIMEOUT": "0"}
        for p in (mock.patch.dict(os.environ, env),
                  mock.patch.object(runner, "_spawn", lambda hid: mock.Mock(pid=os.getpid())),
                  mock.patch.object(initiate, "check", lambda pane, hub="": (202, dict(RECORD))),
                  mock.patch("tower_plugins.handover.handover_prompt.inject",
                             return_value={"ok": True})):
            p.start()
            self.addCleanup(p.stop)

    def write(self, **fields):
        got = job(**fields)
        store.write_job(got["id"], got)
        return got

    def log(self):
        path = store.log_path()
        return path.read_text(encoding="utf-8") if path.exists() else ""


RECORD = {"ok": True, "pane": {"agent": "claude", "cwd": "/repo/wt", "workspace_id": "w3J",
                               "sid": OLD_SID},
          "runtime": "claude", "cwd": "/repo/wt", "workspace": "w3J",
          "session": OLD_SID, "model": "opus", "effort": "high", "role": "",
          "provider": "", "profile": "", "task": {"id": 7, "title": "货代规则修复"}}


class TestHeartbeat(Base):
    """执行者死没死只看心跳；pid 会被复用，光看 pid 会永久锁死。"""

    def test_fresh_heartbeat_counts_as_alive(self):
        got = self.write(state=store.AWAITING_ACK, worker={"pid": os.getpid(), "beat": store.now()})
        self.assertFalse(store.recoverable(got))

    def test_expired_heartbeat_counts_as_dead_even_if_pid_is_reused(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))
        got = self.write(state=store.MIGRATING, worker={"pid": os.getpid(), "beat": old})
        self.assertTrue(store.recoverable(got), "心跳过期就是死了，pid 复用不能永久挡重试")

    def test_alive_but_old_version_without_beat_cannot_lock_forever(self):
        got = self.write(state=store.AWAITING_ACK, worker={"pid": os.getpid()})
        self.assertTrue(store.recoverable(got))

    def test_old_version_worker_at_only_is_judged_by_its_age(self):
        """升级前的作业只有 `worker.at`、没有 `beat`：按 at 的年龄判，别一律当活也别一律当死。"""
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))
        fresh = self.write(state=store.MIGRATING, worker={"pid": os.getpid(), "at": store.now()})
        self.assertFalse(store.recoverable(fresh), "at 还新鲜就是活的，不能被判死抢走")
        stale = self.write(state=store.MIGRATING, worker={"pid": os.getpid(), "at": old})
        self.assertTrue(store.recoverable(stale), "at 过期就是死了，老作业不许永久锁死")

    def test_only_midway_states_are_recoverable(self):
        for state in (store.AWAITING_DOC, store.AWAITING_ACK, store.MIGRATING, store.DONE,
                      store.FAILED, store.CLOSE_FAILED):
            with self.subTest(state=state):
                got = self.write(state=state)
                with mock.patch("tower_app.features.sessions.session_live.panes",
                                return_value=both_live()):
                    self.assertEqual(store.recoverable(got), state in store.MIDWAY,
                                     "旧会话还在窗口里：等正文不算「停在中间态」")

    def test_an_abandoned_awaiting_doc_job_is_recoverable(self):
        """但旧端窗口已经没了/换了人的等正文作业必须能被 stuck 发现（否则无从解锁）。"""
        got = self.write(state=store.AWAITING_DOC, worker=_dead())
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertTrue(store.recoverable(store.read_job(got["id"])))


class TestResume(Base):
    """同一个作业原地续跑：不新开作业、不重换代次，认的还是这次接管。"""

    def test_resume_keeps_id_and_generation(self):
        got = self.write(state=store.AWAITING_ACK, generation="genKEEP", nonce="nKEEP")
        again = store.revive(got["id"])
        self.assertEqual((again["id"], again["generation"], again["nonce"]),
                         (got["id"], "genKEEP", "nKEEP"))
        self.assertEqual(again["resumed"], 1)

    def test_resume_is_refused_while_the_worker_is_alive(self):
        got = self.write(state=store.MIGRATING, worker={"pid": os.getpid(), "beat": store.now()})
        with self.assertRaises(ValueError):
            store.revive(got["id"])

    def test_resume_hands_the_worker_slot_to_the_new_runner(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))
        got = self.write(state=store.MIGRATING, worker={"pid": 1, "beat": old})
        again = store.revive(got["id"], holder=os.getpid())
        self.assertEqual(again["worker"]["pid"], os.getpid())
        self.assertFalse(store.recoverable(again), "刚接手的执行者不能被自己判成死的")

    def test_failed_job_resumes_from_the_start_not_from_a_stale_stage(self):
        got = self.write(state=store.FAILED, reason="等不到回执")
        again = store.revive(got["id"])
        self.assertEqual((again["state"], again["reason"]), (store.LAUNCHING, ""))

    def test_button_click_on_a_dead_midway_job_resumes_instead_of_409(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))
        got = self.write(state=store.MIGRATING, worker={"pid": 1, "beat": old})
        code, info = initiate.start(OLD)
        self.assertEqual(code, 202, info)
        self.assertTrue(info.get("resumed"))
        self.assertEqual(info["id"], got["id"], "必须是同一个作业，不许新建第二个")
        self.assertEqual(len(store.list_jobs()), 1)

    def test_click_while_the_worker_is_alive_is_409_not_a_write_failure(self):
        """执行者还活着是正常的「别重复发起」，必须 409 说清；不能报成作业写不了（503）。"""
        got = self.write(state=store.MIGRATING, new_pane=NEW, new_session=NEW_SID,
                         migrated={"pins": {"ok": True}},
                         worker={"pid": os.getpid(), "beat": store.now()})
        code, info = initiate.start(OLD)
        self.assertEqual(code, 409, info)
        self.assertIn("还在跑", info.get("reason", ""))
        self.assertEqual(store.read_job(got["id"])["state"], store.MIGRATING, "不许动活着的那条作业")

    def test_second_click_while_resuming_is_409_not_a_second_worker(self):
        got = self.write(state=store.MIGRATING, worker={"pid": 1, "beat": time.strftime(
            "%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))})
        first = initiate.start(OLD)
        second = initiate.start(OLD)
        self.assertEqual(first[0], 202)
        self.assertEqual(second[0], 409)
        self.assertEqual(len(store.list_jobs()), 1)
        self.assertEqual(store.read_job(got["id"])["resumed"], 1)


class TestNoOldGenerationReplay(Base):
    """旧代不可重放：已经起了新会话/迁了一半的失败作业，再点只能续跑同一条。"""

    def test_failed_job_with_a_new_session_resumes_instead_of_opening_a_second_one(self):
        got = self.write(state=store.FAILED, new_pane=NEW, new_session=NEW_SID,
                         reason="等不到回执")
        code, info = initiate.start(OLD)
        self.assertEqual(code, 202, info)
        self.assertTrue(info.get("resumed"))
        self.assertEqual(info["id"], got["id"], "不许新建作业：那会起第二条新会话")
        self.assertEqual(len(store.list_jobs()), 1)

    def test_failed_job_with_partial_migration_resumes_instead_of_replaying(self):
        got = self.write(state=store.FAILED, migrated={"pins": {"ok": True}}, reason="迁移中途挂了")
        code, info = initiate.start(OLD)
        self.assertEqual((code, info.get("id")), (202, got["id"]))
        self.assertEqual(store.read_job(got["id"])["state"], store.LAUNCHING,
                         "续跑从最近能动的一步继续，已迁移的步骤靠幂等重放")

    def test_failed_job_without_progress_still_allows_a_fresh_start(self):
        self.write(state=store.FAILED, reason="拉起后台接管进程失败")
        code, info = initiate.start(OLD)
        self.assertEqual(code, 202)
        self.assertFalse(info.get("resumed"), "一步都没动过的失败作业可以重新发起")
        self.assertEqual(len(store.list_jobs()), 2)


class TestConcurrentClicks(Base):
    """连点并发：两下同时到，只能有一个建/续作业，另一个明确回 409。"""

    def test_parallel_click_builds_one_job(self):
        results, ready = [], threading.Barrier(2)

        def click():
            ready.wait(timeout=5)
            results.append(initiate.start(OLD)[0])

        threads = [threading.Thread(target=click) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(sorted(results), [202, 409], "两下都必须有明确答复，不许都放过去")
        self.assertEqual(len(store.list_jobs()), 1, "并发连点只许有一个作业")

    def test_parallel_click_after_death_resumes_once(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))
        got = self.write(state=store.AWAITING_ACK, worker={"pid": 1, "beat": old})
        results, ready = [], threading.Barrier(2)

        def click():
            ready.wait(timeout=5)
            results.append(initiate.start(OLD)[0])

        threads = [threading.Thread(target=click) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertIn(202, results)
        self.assertIn(409, results, "第二个必须说清「已经在跑」，不能拉起第二个执行者")
        self.assertEqual(len(store.list_jobs()), 1)
        self.assertEqual(store.read_job(got["id"])["resumed"], 1)


class TestUnlock(Base):
    """安全解锁：只放行没起新会话、没迁移过的僵尸作业，其余必须走续跑。"""

    def test_zombie_without_new_session_can_be_unlocked(self):
        got = self.write(state=store.AWAITING_DOC, reason="提示词发不进旧会话")
        unlocked = store.unlock(got["id"])
        self.assertEqual(unlocked["state"], store.FAILED)
        self.assertIsNone(store.active_job_for(OLD), "解锁后要能重新发起")
        self.assertIn("unlock", self.log())

    def test_job_whose_new_session_is_still_in_the_window_is_refused(self):
        got = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         worker=_dead())
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[{"pane_id": NEW,
                                       "agent_session": {"value": NEW_SID}}]):
            self.assertEqual(unlock_code(got["id"]), 409)
            self.assertEqual(store.read_job(got["id"])["state"], store.AWAITING_ACK)

    def test_job_whose_new_window_is_gone_can_be_unlocked_and_restarted(self):
        """现场遗留作业的形状：新窗口真的没了（读得到列表、里面没这个号）。"""
        got = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         worker=_dead())
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[]):
            self.assertEqual(unlock_code(got["id"]), 200)
            code, info = initiate.start(OLD)
        self.assertEqual(code, 202, info)
        self.assertFalse(info.get("resumed"), "解锁过的作业作废，重新发起是新作业")
        self.assertNotEqual(info["id"], got["id"])

    def test_job_whose_new_window_has_no_session_id_is_refused(self):
        """新窗口还在但身份读不出 = unknown：这是「不知道是谁」，不许解锁。"""
        got = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         worker=_dead())
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(NEW, "")]):
            with self.assertRaisesRegex(ValueError, "判不了这条接管起的新会话还在不在"):
                store.unlock(got["id"])
        self.assertEqual(store.read_job(got["id"])["state"], store.AWAITING_ACK)

    def test_job_is_refused_when_herdr_cannot_be_read(self):
        """读不到实况就不许解锁：宁可让人再来一次，也不能把活着的接管解掉。"""
        got = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         worker=_dead())
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        side_effect=OSError("herdr 掉了")):
            with self.assertRaisesRegex(ValueError, "读不到 herdr 实况"):
                store.unlock(got["id"])
        self.assertEqual(store.read_job(got["id"])["state"], store.AWAITING_ACK)

    def test_job_with_partial_migration_is_refused(self):
        got = self.write(state=store.MIGRATING, migrated={"pins": {"ok": True}})
        with self.assertRaises(ValueError):
            store.unlock(got["id"])

    def test_live_worker_is_refused(self):
        got = self.write(state=store.MIGRATING, worker={"pid": os.getpid(), "beat": store.now()})
        with self.assertRaises(ValueError):
            store.unlock(got["id"])

    def test_cli_exposes_stuck_resume_and_unlock(self):
        stuck = self.write(state=store.AWAITING_ACK,
                           worker={"pid": 1, "beat": time.strftime(
                               "%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))})
        import tower_plugins.handover.handover_cli as handover_cli
        self.assertEqual(handover_cli.main(["stuck"]), 0)
        self.assertEqual(handover_cli.main(["unlock", "--id", stuck["id"]]), 0)
        self.assertEqual(store.read_job(stuck["id"])["state"], store.FAILED)
        # 新会话还在窗口里等提示的作业必须走续跑，解锁一律拒
        other = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID)


class TestUnlockedJobStaysDead(Base):
    """解锁 = 这次接管宣布作废：按钮、显式续跑、revive 全都不能把它救回来。"""

    def zombie(self, state=store.AWAITING_ACK, **fields):
        """没迁过、新窗没了、执行者死了 —— 正是允许解锁的形状。"""
        return self.write(state=state, new_pane=NEW, new_session=NEW_SID,
                          worker=_dead(), **fields)

    def unlock(self, handover_id):
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            return store.unlock(handover_id)

    def test_revive_refuses_an_unlocked_job(self):
        got = self.zombie()
        self.unlock(got["id"])
        with self.assertRaisesRegex(ValueError, "解锁"):
            store.revive(got["id"])

    def test_button_click_after_unlock_creates_a_new_job_not_the_old_one(self):
        got = self.zombie()
        self.unlock(got["id"])
        code, info = initiate.start(OLD)
        self.assertEqual(code, 202, info)
        self.assertNotEqual(info["id"], got["id"], "解锁过的作业不许被按钮复活")
        self.assertFalse(info.get("resumed"))
        self.assertEqual(store.read_job(got["id"])["state"], store.FAILED)

    def test_the_button_never_carries_an_unlocked_job_forward(self):
        got = self.zombie()
        self.unlock(got["id"])
        job = store.read_job(got["id"])
        self.assertTrue(job.get("unlocked"))
        self.assertIsNone(store.reusable_for(OLD), "解锁过的作业不是可续跑候选")
        self.assertFalse(store.has_progress(job))

    def test_explicit_resume_of_an_unlocked_job_is_refused(self):
        got = self.zombie()
        self.unlock(got["id"])
        code, info = initiate.resume(got["id"])
        self.assertEqual(code, 409, info)
        self.assertIn("解锁", info.get("reason", ""))
        self.assertEqual(store.read_job(got["id"])["state"], store.FAILED)

    def test_runner_resume_refuses_an_unlocked_job(self):
        got = self.zombie(state=store.MIGRATING)
        store.update_job(got["id"], unlocked=store.now(), state=store.FAILED)
        with self.assertRaisesRegex(ValueError, "解锁"):
            runner.resume(got["id"])


class TestUnlockIsAtomic(Base):
    """解锁必须在作业 operation 内重读核准：拿锁前的读数可能已经过期。"""

    def test_unlock_reads_the_job_while_holding_the_job_lock(self):
        """核准必须在 operation 内做：拿锁之前读到的状态可能已经被别人改过。"""
        got = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         worker=_dead())
        real = store.read_job
        held = []

        def watched(handover_id):
            held.append(bool(getattr(store._LOCAL, "held", {}).get(handover_id)))
            return real(handover_id)

        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]), \
                mock.patch.object(store, "read_job", watched):
            store.unlock(got["id"])
        self.assertTrue(held and all(held), "解锁的每次读作业都必须发生在持锁期间")

    def test_unlock_refuses_a_job_that_moved_on_before_the_lock_was_taken(self):
        """拿锁之后才读真身：这期间被推进成半截迁移的作业必须拒。"""
        got = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         worker=_dead())
        store.update_job(got["id"], state=store.MIGRATING, migrated={"pins": {"ok": True}})
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            with self.assertRaisesRegex(ValueError, "迁移了一部分"):
                store.unlock(got["id"])
        job = store.read_job(got["id"])
        self.assertEqual(job["state"], store.MIGRATING, "半截迁移的作业不许被解锁")
        self.assertNotIn("unlocked", job)

    def test_unlock_lock_contention_from_another_process_is_reported_not_swallowed(self):
        """别的进程持锁时（真 flock），解锁必须说「正在被处理」，不能当成写成功。"""
        got = self.write(state=store.AWAITING_ACK)
        path = store.jobs_root() / f"{got['id']}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        import fcntl
        with open(path, "a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                with mock.patch.object(store._LOCAL, "held", {}):
                    code, info = initiate.unlock(got["id"])
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
        self.assertEqual(code, 409, info)
        self.assertIn("正在被处理", info.get("reason", ""))

    def test_second_unlock_of_the_same_job_is_a_no_op(self):
        got = self.write(state=store.AWAITING_ACK)
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            first = store.unlock(got["id"])
            second = store.unlock(got["id"])
        self.assertEqual(first["state"], store.FAILED)
        self.assertEqual(second["unlocked"], first["unlocked"], "重复解锁不许改写作废时刻")


class TestEndToEndRecovery(Base):
    """按钮发起 -> 接管失败 -> 安全解锁 -> 重新发起：一条走完的路，不许中途复活旧作业。"""

    def setUp(self):
        super().setUp()
        self.body = self.tmp / "body.md"
        self.body.write_text(BODY, encoding="utf-8")

    def fail_the_takeover(self, handover_id):
        """起新窗成功、等回执超时：现场那条卡住的形状。"""
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()), \
                mock.patch("tower_app.features.sessions.session_panes.new_pane",
                           return_value=NEW), \
                mock.patch("tower_app.features.sessions.session_panes.start"), \
                mock.patch("tower_app.features.sessions.session_panes.session_of",
                           return_value=NEW_SID), \
                mock.patch("tower_app.features.sessions.session_panes.prompt"), \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of",
                           return_value=str(self.tmp / "new.jsonl")), \
                mock.patch.object(ack, "found", return_value=False):
            with self.assertRaises(runner.Failed) as got:
                runner.run_takeover(handover_id)
        self.assertIn("等不到新会话的接管回执", str(got.exception))
        store.update_job(handover_id, worker=_dead())  # 执行者进程随失败退出，心跳就此不再前进
        job = store.read_job(handover_id)
        self.assertEqual(job["state"], store.FAILED)
        self.assertEqual(job["failed_step"], "ack")
        self.assertEqual(job["migrated"], {}, "等不到回执一步都不许迁")
        return job

    def test_failed_takeover_can_be_unlocked_and_restarted_cleanly(self):
        code, info = initiate.start(OLD)
        self.assertEqual(code, 202, info)
        first = info["id"]
        runner.submit_body(first, store.read_job(first)["generation"], str(self.body))
        self.fail_the_takeover(first)
        # 新窗口也没了（执行者在关窗之前就退出/窗口被关）：这是允许解锁的形状
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            code, got = initiate.unlock(first)
        self.assertEqual(code, 200, got)
        self.assertIsNone(store.active_job_for(OLD), "解锁后按钮必须不再被旧作业挡住")

        code, again = initiate.start(OLD)
        self.assertEqual(code, 202, again)
        self.assertNotEqual(again["id"], first, "解锁过的作业作废，重新发起是新作业")
        self.assertFalse(again.get("resumed"))
        self.assertEqual(store.read_job(first)["state"], store.FAILED)
        self.assertTrue(store.read_job(first).get("unlocked"))
        self.assertEqual(len(store.list_jobs()), 2)

    def test_a_restarted_job_never_reuses_the_unlocked_generation(self):
        code, info = initiate.start(OLD)
        runner.submit_body(info["id"], store.read_job(info["id"])["generation"], str(self.body))
        self.fail_the_takeover(info["id"])
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            initiate.unlock(info["id"])
        code, again = initiate.start(OLD)
        old, new = store.read_job(info["id"]), store.read_job(again["id"])
        self.assertNotEqual(new["generation"], old["generation"], "旧代不可重放")
        self.assertNotEqual(new["nonce"], old["nonce"])
        self.assertEqual(new["state"], store.AWAITING_DOC)

    def test_no_prompt_is_ever_sent_to_the_unlocked_jobs_window(self):
        code, info = initiate.start(OLD)
        runner.submit_body(info["id"], store.read_job(info["id"])["generation"], str(self.body))
        self.fail_the_takeover(info["id"])
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            initiate.unlock(info["id"])
        sent = []
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]), \
                mock.patch("tower_app.features.sessions.session_panes.prompt",
                           lambda pane, text: sent.append(pane)):
            code, resume_info = initiate.resume(info["id"])
        self.assertEqual(code, 409, resume_info)
        self.assertEqual(sent, [], "作废的作业一个提示都不许再发出去")


class TestUnlockUnderRunnerLock(Base):
    """执行者正在动这条作业时，点解锁必须说「正在被处理」，而不是照旧读数写进去。"""

    def test_unlock_reports_busy_while_the_runner_holds_the_job(self):
        got = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                         worker=_dead())
        holding, release = threading.Event(), threading.Event()
        out = {}

        def hold():
            with store.operation(got["id"]):
                holding.set()
                release.wait(5)

        worker = threading.Thread(target=hold)
        worker.start()
        try:
            self.assertTrue(holding.wait(5), "另一个执行者没拿到锁")
            with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
                out["code"], out["info"] = initiate.unlock(got["id"])
        finally:
            release.set()
            worker.join(10)
        self.assertEqual(out["code"], 409, out)
        self.assertIn("正在被处理", out["info"].get("reason", ""))
        job = store.read_job(got["id"])
        self.assertEqual(job["state"], store.AWAITING_ACK, "抢不到锁就一步不动")
        self.assertNotIn("unlocked", job)


class TestAbandonedAwaitingDoc(Base):
    """旧会话在发起后、提交正文之前退出：作业永久停在 awaiting_doc，按钮挡死、stuck 也不列。

    这种作业没有任何可续跑的东西：没正文、没起新窗、没迁过一步、执行者从来没被拉起过。
    唯一硬证据在**旧端窗口**，且必须读到可信完整的 pane 列表：
    - gone：列表读得到、里面确实没这个窗口号；
    - other：窗口还在，但里面已是另一条会话。
    live（旧会话还在等交正文）与 unknown（读不清/没登记会话 id）一律保持等待，不凭年龄判废弃。
    解锁与重发都只认这一条判据：gone 只作废、让人重选会话；other 且身份与当前会话精确相等才重发。
    """

    def abandoned(self, **fields):
        got = {"worker": _dead()}
        got.update(fields)
        return self.write(state=store.AWAITING_DOC, **got)

    def assertWaiting(self, handover_id):
        self.assertFalse(store.abandoned_awaiting_doc(store.read_job(handover_id)))

    def test_old_window_gone_makes_it_an_abandoned_waiting_for_a_body(self):
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertTrue(store.abandoned_awaiting_doc(store.read_job(got["id"])))

    def test_old_window_taken_by_another_session_is_abandoned_too(self):
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, "somebody-else")]):
            self.assertTrue(store.abandoned_awaiting_doc(store.read_job(got["id"])))

    def test_a_live_old_session_keeps_waiting(self):
        """旧会话还在、身份也对得上：那是正常等正文，不是废弃。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()):
            self.assertWaiting(got["id"])

    def test_unreadable_pane_list_keeps_waiting(self):
        """读不清实况 = unknown：判不了就等，绝不拿「读失败」当「已消失」。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        side_effect=OSError("herdr 掉了")):
            self.assertWaiting(got["id"])

    def test_a_window_without_a_readable_session_id_keeps_waiting(self):
        """窗口在但会话 id 读不出 = unknown：判不出换没换人，一律等。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, "")]):
            self.assertWaiting(got["id"])

    def test_age_alone_never_makes_a_job_abandoned(self):
        got = self.abandoned(created="2020-01-01T00:00:00")
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()):
            self.assertWaiting(got["id"])

    def test_an_unregistered_old_session_can_never_be_judged(self):
        """作业没登记旧会话 id：判不出窗口里是不是它，不许作废。"""
        got = self.abandoned(old_session="")
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertWaiting(got["id"])

    def test_a_job_that_already_got_its_body_is_never_abandoned(self):
        got = self.abandoned(doc={"body_sha256": "a" * 64})
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertWaiting(got["id"])

    def test_a_job_that_already_opened_a_new_window_is_not_this_shape(self):
        """已经起了新窗：那不是「等正文僵尸」，得走新窗 gone/other 那条既有判据。"""
        got = self.abandoned(new_pane=NEW, new_session=NEW_SID)
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertWaiting(got["id"])

    def test_a_job_with_migration_progress_is_never_abandoned(self):
        got = self.abandoned(migrated={"pins": {"ok": True}})
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertWaiting(got["id"])

    def test_a_live_worker_keeps_the_job_waiting(self):
        got = self.abandoned(worker={"pid": os.getpid(), "beat": store.now()})
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertWaiting(got["id"])

    def test_stuck_lists_the_abandoned_job_and_says_it_can_be_unlocked(self):
        """现场症状：这种作业一个列表都不进，用户根本拿不到作业号去解锁。"""
        got = self.abandoned()
        import tower_plugins.handover.handover_cli as handover_cli
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            rows = handover_cli._stuck_rows()
        self.assertEqual([r["id"] for r in rows], [got["id"]])
        self.assertTrue(rows[0]["can_unlock"])
        self.assertEqual(rows[0]["state"], store.AWAITING_DOC)

    def test_stuck_does_not_list_a_job_that_is_still_waiting_normally(self):
        self.abandoned()
        import tower_plugins.handover.handover_cli as handover_cli
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()):
            rows = handover_cli._stuck_rows()
        self.assertEqual(rows, [], "正常等正文的作业不该出现在 stuck 里")

    def test_stuck_cli_prints_the_abandoned_job(self):
        self.abandoned()
        import tower_plugins.handover.handover_cli as handover_cli
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(handover_cli.main(["stuck"]), 0)
        self.assertIn(store.AWAITING_DOC, out.getvalue())

    def test_abandoned_job_can_be_unlocked_and_restarted_as_a_new_job(self):
        """gone：解锁作废，人重新选会话再发起（这里模拟重新选中的就是这条会话）。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            self.assertEqual(unlock_code(got["id"]), 200)
            job = store.read_job(got["id"])
            self.assertEqual(job["state"], store.FAILED)
            self.assertTrue(job.get("unlocked"))
            code, info = initiate.start(OLD)
        self.assertEqual(code, 202, info)
        self.assertNotEqual(info["id"], got["id"])
        self.assertFalse(info.get("resumed"), "作废的作业不许被续跑复活")

    def test_a_job_still_waiting_normally_is_refused_by_unlock(self):
        """还在正常等正文的作业绝不能解锁：解锁会把一条活着的接管宣布作废。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()):
            self.assertEqual(unlock_code(got["id"]), 409)
        job = store.read_job(got["id"])
        self.assertEqual(job["state"], store.AWAITING_DOC)
        self.assertNotIn("unlocked", job)

    def test_unlock_of_an_abandoned_job_says_which_way_it_went(self):
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            job, mode, live = store.supersede_awaiting_doc(got["id"])
        self.assertEqual((mode, live), ("pick", ""), "窗口没了只能作废，不能替人挑会话重发")
        self.assertIn("重新选择", job.get("reason", ""))

    def test_button_resends_when_the_window_now_holds_the_session_being_clicked(self):
        """唯一允许直接新建的例外：窗口里那条会话正是这次被点的会话。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, "fresh-session")]), \
                mock.patch.object(initiate, "check", lambda pane, hub="": (202, dict(
                    RECORD, session="fresh-session"))):
            code, info = initiate.start(OLD)
        self.assertEqual(code, 202, info)
        self.assertNotEqual(info["id"], got["id"], "重新发起必须是新作业")
        self.assertFalse(info.get("resumed"))
        old = store.read_job(got["id"])
        self.assertEqual(old["state"], store.FAILED)
        self.assertTrue(old.get("unlocked"), "旧作业必须明确作废，不能留着继续挡按钮")
        self.assertNotEqual(store.read_job(info["id"])["generation"], got["generation"])

    def test_button_only_supersedes_but_asks_to_pick_again_when_the_window_is_gone(self):
        """gone：只作废、不重发——按钮不替用户挑一个窗口接着发起。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            code, info = initiate.start(OLD)
        self.assertEqual(code, 409, info)
        self.assertIn("重新选择", info.get("reason", ""))
        old = store.read_job(got["id"])
        self.assertEqual(old["state"], store.FAILED)
        self.assertTrue(old.get("unlocked"), "废作业必须当场作废，别让它继续挡按钮")
        self.assertEqual([j["id"] for j in store.list_jobs()], [got["id"]],
                         "gap 已 gone 时不许自动建新作业")

    def test_button_does_not_resend_when_the_window_session_is_not_the_one_being_clicked(self):
        """other 但身份对不上（拿不到当前会话身份）：只作废，不重发。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, "fresh-session")]), \
                mock.patch.object(initiate, "check", lambda pane, hub="": (202, dict(
                    RECORD, session=""))):
            code, info = initiate.start(OLD)
        self.assertEqual(code, 409, info)
        self.assertEqual([j["id"] for j in store.list_jobs()], [got["id"]])

    def test_button_does_not_supersede_when_the_window_cannot_be_read(self):
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        side_effect=OSError("herdr 掉了")):
            code, info = initiate.start(OLD)
        self.assertEqual(code, 409, info)
        self.assertNotIn("unlocked", store.read_job(got["id"]))
        self.assertEqual(store.read_job(got["id"])["state"], store.AWAITING_DOC)

    def test_a_live_old_session_is_never_superseded_by_the_button(self):
        """旧会话还在等正文：按钮必须等它，不能抢在它前面作废重发。"""
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()):
            code, info = initiate.start(OLD)
        self.assertEqual(code, 409, info)
        job = store.read_job(got["id"])
        self.assertEqual(job["state"], store.AWAITING_DOC)
        self.assertNotIn("unlocked", job)

    def test_supersede_rechecks_the_job_under_its_lock(self):
        """锁内重读：别人正持锁动这条作业时，一次字段也不改，回 409。"""
        got = self.abandoned()
        holding, release = threading.Event(), threading.Event()
        out = {}

        def hold():
            with store.operation(got["id"]):
                holding.set()
                release.wait(5)

        worker = threading.Thread(target=hold)
        worker.start()
        try:
            self.assertTrue(holding.wait(5), "另一个执行者没拿到锁")
            with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
                out["code"], out["info"] = initiate.start(OLD)
        finally:
            release.set()
            worker.join(10)
        self.assertEqual(out["code"], 409, out)
        job = store.read_job(got["id"])
        self.assertEqual(job["state"], store.AWAITING_DOC)
        self.assertNotIn("unlocked", job)

    def test_supersede_reads_the_window_exactly_once(self):
        """判拒、定走法、取重发身份必须是同一份快照：只许读一次 pane 列表。

        分两次读就有空隙——判拒时还是 other、写 unlocked 时已经变回 live，等于把一条还在
        等正文的接管作废掉。这里按调用次数钉死：只有一次。
        """
        got = self.abandoned()
        rows = [pane_row(OLD, "fresh-session")]
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=rows) as panes:
            store.supersede_awaiting_doc(got["id"])
        self.assertEqual(panes.call_count, 1, "判据与走法必须出自同一次读数")

    def test_supersede_writes_nothing_when_the_snapshot_is_not_other(self):
        """锁内快照若已变回 live/unknown：一个字都不写，回 409 让人看。"""
        got = self.abandoned()
        for rows in (both_live(), None):
            with self.subTest(rows="live" if rows else "unreadable"):
                boom = mock.patch("tower_app.features.sessions.session_live.panes",
                                  return_value=rows) if rows else \
                    mock.patch("tower_app.features.sessions.session_live.panes",
                               side_effect=OSError("herdr 掉了"))
                with boom:
                    code, info = initiate.start(OLD)
                self.assertEqual(code, 409, info)
                job = store.read_job(got["id"])
                self.assertEqual(job["state"], store.AWAITING_DOC)
                self.assertNotIn("unlocked", job)
                self.assertEqual([j["id"] for j in store.list_jobs()], [got["id"]])

    def test_a_superseded_generation_cannot_be_submitted_afterwards(self):
        """明确作废之后，旧代的 submit 不许把它推起来（即便正文文件就在手边）。"""
        got = self.abandoned()
        body = self.tmp / "body.md"
        body.write_text(BODY, encoding="utf-8")
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            initiate.start(OLD)
        with self.assertRaisesRegex(ValueError, "解锁"):
            runner.submit_body(got["id"], got["generation"], str(body))
        job = store.read_job(got["id"])
        self.assertEqual(job["state"], store.FAILED)
        self.assertNotIn("doc", job)

    def test_a_superseded_generation_cannot_be_resumed_either(self):
        got = self.abandoned()
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=[]):
            initiate.start(OLD)
        self.assertEqual(initiate.resume(got["id"])[0], 409)
        with self.assertRaisesRegex(ValueError, "解锁"):
            store.revive(got["id"])
        self.assertEqual(store.read_job(got["id"])["state"], store.FAILED)


class TestAckWaitsForTranscript(Base):
    """首条消息回执：记录文件是写下第一条消息才生成的，不能一开窗就去读、读不到就判死。"""

    def setUp(self):
        super().setUp()
        self.hid = self.write(state=store.AWAITING_ACK, new_pane=NEW, new_session=NEW_SID,
                              doc={"body_sha256": "a" * 64})
        self.marker = ack.marker_of(store.read_job(self.hid["id"]))

    def test_wait_re_resolves_the_path_each_round_and_succeeds_when_it_appears(self):
        """第一轮还取不到记录，第二轮才落盘：这是现场那条「找不到记录文件」的形状。"""
        got = self.tmp / "late.jsonl"
        rounds = itertools.count()
        calls = []

        def resolve():
            calls.append(1)
            return str(got) if next(rounds) >= 1 else ""

        with mock.patch.object(ack, "found", side_effect=lambda path, *a: path == str(got)), \
                mock.patch.object(ack.time, "sleep", lambda _s: None):
            self.assertTrue(ack.wait("", self.marker, resolve=resolve, timeout=5, interval=0))
        self.assertGreaterEqual(len(calls), 2, "每轮都重取路径，不靠第一轮的空值定生死")

    def test_wait_heartbeats_while_waiting_so_the_job_stays_owned(self):
        beats = []
        with mock.patch.object(ack, "found", return_value=False), \
                mock.patch.object(ack.time, "sleep", lambda _s: None):
            self.assertFalse(ack.wait("x", self.marker, timeout=0, heartbeat=lambda: beats.append(1)))
        self.assertTrue(beats, "等待期间要打心跳，否则会被判成死掉的执行者")

    def test_missing_transcript_is_retried_then_fails_with_the_exact_reason(self):
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()), \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of",
                        return_value=""), \
                mock.patch("tower_app.features.sessions.session_panes.prompt"), \
                mock.patch.object(ack, "found", return_value=False):
            with self.assertRaises(runner.Failed) as got:
                runner._ack(self.hid["id"], store.read_job(self.hid["id"]))
        self.assertIn("找不到新会话", str(got.exception))
        self.assertIn("旧窗口未关", str(got.exception))
        self.assertEqual(store.read_job(self.hid["id"])["state"], store.AWAITING_ACK,
                         "等不到回执不许自己往前走到迁移")

    def test_prompt_is_sent_only_once_across_resumes(self):
        sent = []
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()), \
                mock.patch("tower_app.features.sessions.session_panes.transcript_of",
                        return_value=str(self.tmp / "t.jsonl")), \
                mock.patch("tower_app.features.sessions.session_panes.prompt",
                           lambda pane, text: sent.append(pane)), \
                mock.patch.object(ack, "found", return_value=False):
            for _ in range(2):
                with self.assertRaises(runner.Failed):
                    runner._ack(self.hid["id"], store.read_job(self.hid["id"]))
        self.assertEqual(sent, [NEW], "续跑不能重发提示，否则新会话会把交接书读两遍")

    def test_prompt_goes_to_a_verified_identity_only(self):
        """窗口号被复用、里面换成另一条会话时，绝不把提示发进去。"""
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=[pane_row(OLD, OLD_SID), pane_row(NEW, "somebody-else")]), \
                mock.patch("tower_app.features.sessions.session_panes.prompt") as prompt:
            with self.assertRaises(runner.Failed) as got:
                runner._ack(self.hid["id"], store.read_job(self.hid["id"]))
        prompt.assert_not_called()
        self.assertIn("不是登记的", str(got.exception))

    def test_resume_of_migrating_job_does_not_reopen_a_window(self):
        store.update_job(self.hid["id"], state=store.MIGRATING, acked=True)
        with mock.patch("tower_app.features.sessions.session_live.panes",
                        return_value=both_live()), \
                mock.patch("tower_app.features.sessions.session_panes.new_pane") as new_pane:
            runner._launch(self.hid["id"], store.read_job(self.hid["id"]))
        new_pane.assert_not_called()


class TestWorktreeTarget(unittest.TestCase):
    """常驻台落点：显式 --worktree 先解析成同仓库注册的那个 worktree，再关旧会话。"""

    @classmethod
    def setUpClass(cls):
        """临时仓库 + 一个登记过的 worktree，不依赖本机有没有某个真实项目。"""
        cls.ROOT = os.path.realpath(cls.enterClassContext(tempfile.TemporaryDirectory()))
        for args in (["init", "-q"],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"],
                     ["worktree", "add", "-q", "--detach", ".claude/worktrees/clientgg-pstar-dual"]):
            subprocess.run(["git", "-C", cls.ROOT, *args], check=True, capture_output=True)

    def test_explicit_worktree_resolves_under_the_same_repo(self):
        argv = ["claude", "--worktree", "clientgg-pstar-dual"]
        self.assertEqual(str(target.target(argv, self.ROOT)),
                         f"{self.ROOT}/.claude/worktrees/clientgg-pstar-dual")

    def test_no_worktree_keeps_the_original_cwd_even_inside_a_worktree(self):
        inside = f"{self.ROOT}/.claude/worktrees/clientgg-pstar-dual"
        self.assertEqual(str(target.target(["claude"], inside)), inside)

    def test_relative_or_foreign_worktree_is_refused(self):
        for argv in (["claude", "--worktree", "../elsewhere"],
                     ["claude", "--worktree", "/tmp/not-this-repo"],
                     ["claude", "--worktree"],
                     ["claude", "--worktree", "a", "-w", "b"]):
            with self.subTest(argv=argv):
                with self.assertRaises(ValueError):
                    target.target(argv, self.ROOT)

    def test_verify_reports_both_expected_and_actual(self):
        argv = ["claude", "--worktree", "clientgg-pstar-dual"]
        with self.assertRaises(ValueError) as got:
            target.verify(argv, self.ROOT, "/somewhere/else")
        self.assertIn("clientgg-pstar-dual", str(got.exception))
        self.assertIn("/somewhere/else", str(got.exception))

    def test_system_refuses_to_exit_when_the_target_cannot_be_resolved(self):
        system = runtime.System(Path(self.ROOT))
        data = {"agent": {"name": "deploy-desk", "pane_id": "w9:p8E", "agent_status": "idle",
                          "agent_session": {"value": "sid"}, "cwd": self.ROOT},
                "process": {"pid": 42, "cwd": self.ROOT,
                            "argv": ["claude", "--worktree", "/tmp/not-this-repo"]}}
        with self.assertRaises(ValueError):
            system.exit_session(data)
        self.assertNotIn("/exit", json.dumps(data))

    def test_new_session_in_the_approved_worktree_is_accepted(self):
        system = runtime.System(Path(self.ROOT))
        argv = ["claude", "--worktree", "clientgg-pstar-dual"]
        want = f"{self.ROOT}/.claude/worktrees/clientgg-pstar-dual"
        data = {"agent": {"name": "deploy-desk", "pane_id": "w9:p8E", "agent_status": "idle",
                          "agent_session": {"value": "old"}, "cwd": self.ROOT},
                "process": {"pid": 42, "cwd": self.ROOT, "argv": argv}}
        fresh = dict(data["agent"], agent_session={"value": "new"})
        system.agent = mock.Mock(return_value=fresh)
        system.claude_process = mock.Mock(return_value={"pid": 99, "cwd": want})
        self.assertEqual(system.verify_started(data), fresh)

    def test_landing_outside_the_approved_worktree_is_still_refused(self):
        system = runtime.System(Path(self.ROOT))
        data = {"agent": {"name": "deploy-desk", "pane_id": "w9:p8E", "agent_status": "idle",
                          "agent_session": {"value": "old"}, "cwd": self.ROOT},
                "process": {"pid": 42, "cwd": self.ROOT,
                            "argv": ["claude", "--worktree", "clientgg-pstar-dual"]}}
        fresh = dict(data["agent"], agent_session={"value": "new"})
        system.agent = mock.Mock(return_value=fresh)
        system.claude_process = mock.Mock(return_value={"pid": 99, "cwd": self.ROOT})
        with self.assertRaises(ValueError) as got:
            system.verify_started(data)
        self.assertIn("期望", str(got.exception))
        self.assertIn("实测", str(got.exception))


if __name__ == "__main__":
    unittest.main()
