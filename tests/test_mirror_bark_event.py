"""Bark 推送时机（两条链共用的唯一判定）：只认结构化状态 + 本轮正文里 board_status 的纯解析结果；
普通回复、纯问答、上一轮残留状态、代码块里的历史 REPORT 都不推；状态文件缺失时才按本轮 AWAITING/
BLOCKED/完成 信号兜底。同一件事只推一次（去重表带文件锁、写失败留内存、坏文件挪走重建），子 agent
的完成由父会话报。notify 与 Herdr 全 mock，不联网、不读真实 bark.env。"""
import json, os, threading
from unittest import mock

from tests import test_mirror_server as T
import tower_plugins.notify.mirror_bark as bark
import tower_plugins.notify.mirror_bark_event as ev
import tower_plugins.notify.mirror_bark_store as store

PID = "w1:p1"
SID = "sid-1"


def line(role, content, uuid):
    if isinstance(content, str) and role == "assistant":
        content = [{"type": "text", "text": content}]
    return json.dumps({"type": role, "uuid": uuid, "message": {"role": role, "content": content}}, ensure_ascii=False) + "\n"


class Base(T.Base):
    def setUp(self):
        super().setUp()
        self.status = self.tmp / "status"
        self.status.mkdir()
        self.notified = self.tmp / "bark-notified.json"
        env = mock.patch.dict(os.environ, {
            "TOWER_BARK_PANES": str(self.tmp / "bark.json"),
            "TOWER_DESKTOP_PANES": str(self.tmp / "desktop.json"),
            "TOWER_BOARD_STATUS_DIR": str(self.status),
            "TOWER_BARK_NOTIFIED": str(self.notified),
            "TOWER_AGENT_MESSAGES_DB": str(self.tmp / "agent-messages.sqlite3"),
        })
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TOWER_BARK_EVENTS", None)
        self.tp = self.tmp / "sid-1.jsonl"
        self.tp.write_text(line("user", "hi", "u0") + line("assistant", "旧回复", "a0"))
        self.path = self.tp
        self.pane = {"id": PID, "name": "#7 测试", "sid": SID, "agent": "claude", "status": "空闲"}
        bark._STATE.clear(); ev.reset_memory()
        store._MEM.update(path=None, data=None)
        store.set_pane(PID, True)
        store.set_pane(PID, False, "desktop")
        self.n = mock.Mock()
        self._tp = mock.patch.object(ev.tr, "transcript_path", lambda pane: str(self.path))
        self._tp.start(); self.addCleanup(self._tp.stop)
        self.counter = 0

    def state(self, state, awaiting="", state_at="2026-10-17T10:00:00", awaiting_at=""):
        (self.status / f"{SID}.json").write_text(json.dumps({
            "state": state, "awaiting": awaiting, "state_at": state_at,
            "awaiting_at": awaiting_at or ("2026-10-17T10:00:00" if awaiting else ""),
        }, ensure_ascii=False), encoding="utf-8")

    def say(self, now, text):
        """本轮收尾：追加一条助手正文再 tick（真实链路上状态也是随这条回复写的）。"""
        self.counter += 1
        with self.path.open("a") as f:
            f.write(line("assistant", text, f"a{self.counter}"))
        self.tick(now)

    def tick(self, now):
        bark.tick(now=now, notify=self.n, panes={PID: self.pane})

    def swap(self, sid, path):
        """换会话（号复用）：路径与 sid 一起换，末条指纹基线重置。"""
        self.pane = dict(self.pane, sid=sid)
        self.path = path
        bark._STATE.clear(); ev.reset_memory()

    def parent_of(self, child, parent):
        """按 tower-messages 的 agent_parents 表登记父子关系（磁盘 schema 同源）。"""
        import sqlite3
        db = sqlite3.connect(os.environ["TOWER_AGENT_MESSAGES_DB"])
        db.execute("CREATE TABLE IF NOT EXISTS agent_parents (child_session TEXT, parent_session TEXT)")
        db.execute("INSERT INTO agent_parents VALUES (?,?)", (child, parent))
        db.commit(); db.close()
        import tower_app.features.web.chat.mirror_parent as mirror_parent
        mirror_parent.clear_cache()


class Scope(Base):
    def test_plain_reply_without_state_does_not_push(self):
        self.tick(1000)
        self.say(1000, "我看了下代码，是这样的")
        self.n.assert_not_called()

    def test_pure_qa_state_done_without_marker_does_not_push(self):
        self.state("完成")
        self.tick(1000)
        self.say(1000, "好的，这个函数返回 None")
        self.n.assert_not_called()

    def test_waiting_pushes_once_then_dedupes(self):
        self.tick(1000)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.say(1010, "两条路选一条\nAWAITING:\n1. 你拍 A/B")
        self.n.assert_called_once()
        self.assertIn("你拍 A/B", self.n.call_args[0][1])
        self.say(1100, "再补充一句")
        self.say(1200, "还有一句")
        self.assertEqual(self.n.call_count, 1)

    def test_waiting_for_others_does_not_push(self):
        """常驻台停下只是在等部署、等测试：不打扰；夹着一件要用户做的就照推。"""
        self.tick(1000)
        self.state("等用户", "等部署台回报 8011")
        self.say(1010, "AWAITING:\n1. 等部署台回报 8011\n2. 等测试结果（我来跟）")
        self.n.assert_not_called()
        self.say(1100, "AWAITING:\n1. 等部署台回报 8011\n2. 你做：核对日报")
        self.n.assert_called_once()

    def test_asking_to_be_closed_does_not_push(self):
        """台账先记关线、窗口几秒后才关，这段空档归这条链判：交付词、夹带的别的事都不推。"""
        ask = "#G 电脑桌面通知 · 请求关线 · 已核：worktree/分支已删、无未提交、遗留：无 · 用户原话：“收尾关掉吧”"
        self.tick(1000)
        self.state("等用户", ask)
        self.say(1010, f"AWAITING:\n1. {ask}\n2. 你做：重新登录")
        self.state("完成", ask)
        self.say(1100, f"可以关。\n\nREPORT #G 电脑桌面通知\nAWAITING:\n1. {ask}")
        self.n.assert_not_called()

    def test_hub_relaying_a_close_request_still_pushes(self):
        self.pane["name"] = "个人总管"
        self.tick(1000)
        self.state("等用户", "你拍 推送：推/不推")
        self.say(1010, "AWAITING:\n1. #K x · 请求关线 · 我在复核\n2. 你拍 推送：推/不推")
        self.n.assert_called_once()

    def test_closing_reads_only_the_request_line(self):
        for item in ("#D 每晚测试 3 组超时修复 · 请求关线 · 已核无遗留", "#E 请求关线 · 已核：无未提交", "#2A 丁方示例 HAR 核对 · 请求关线 · 已核", "1. #B abc · 请求关线 · 已核无改动",
                     "#14 月方示例 · CMA 官网订舱分析 · 请求关线，已交工作总管人工关 · 已核：无未提交"):
            with self.subTest(item=item):
                self.assertTrue(ev.closing(["你做：重新登录", item]))
        for items in ([], None, ["无"], ["你拍 本会话：关掉（建议）/先留着"], ["你拍 #K 请求关线 · 原话对不上：关/不关"], ["#D 关线后不再通知 · 你拍 方案"],
                      ["你在合完后说「关掉本会话」：我重跑收尾自查并向问题台请求关线"], ["#D x · 请求关线被退回：你拍 没合的改动怎么办"],
                      ["#K x · 检查没过，暂不请求关线，你拍 合/丢"], ["#K 暂不请求关线 · 你拍 合/丢"]):
            with self.subTest(items=items):
                self.assertFalse(ev.closing(items))

    def test_asks_keeps_only_items_for_user(self):
        for item in ("你拍 A/B", "你做：等部署完点一下", "等你拍板", "是否提交并交部署台合并", "待合，已交部署台", "待你确认", "等部署台部完你拍 三家怎么录",
                     "You do: open a ticket", "Your call on merging: merge / hold", "停掉在跑的任务吗"):
            with self.subTest(item=item):
                self.assertEqual((ev.asks([item]), ev.waiting([item])), ([item], False))
        for item in ("等部署台回报", "等 8090 部署和 main 合并的回报", "等单部署多用户部 8090，部好我通知你", "等客户回：两问", "待部署台回报：乙方部署",
                     "等独立审核结果（自动回来）", "Wait for the regression to finish", "无需操作，Codex 在跑"):
            with self.subTest(item=item):
                self.assertEqual((ev.asks([item]), ev.waiting([item])), ([], True))
        for items in ([], None, ["无"], ["none"], ["无。"]):
            self.assertEqual((ev.asks(items), ev.waiting(items)), ([], False))

    def test_still_reads_unfinished_work_from_the_text(self):
        """回放：末尾写「无」，正文却说还没部完、测试还在跑。左边算没完，右边算做完了。"""
        for text in ("合并和部署已交出去，**还没部完**。", "8090 已上线；云端 8011 还在排队，部完我核一遍告诉你。", "部署请求已发给部署台，它还没回话。",
                     "带修正的最后一轮测试还在跑，跑完我再报。", "部署台还在等 #3 的测试跑完，main 没合。", "问题已补完，正在等第三轮复审。", "正在后台跑全量测试",
                     "结果回来就给你数字。", "审核员已起，我在等它回结论"):
            with self.subTest(text=text):
                self.assertTrue(ev.still(text))
        for text in ("两单都部完了，网页正常。", "修好了，2 分钟里看了 4 个在跑会话，都没闪。", "都已推到远端，还没部署，按约定攒着等你说「部」。", "接口要等 30 秒才返回，已加提示。",
                     "完整一轮要等今晚，今天的活都做完了。", "提示里的「还在排队」改成了「还没部完」。", "日志：\n```\n测试还在跑\n```\n已修好", "> 还没部完\n这句已删掉", "回复好了，改好就能用。"):
            with self.subTest(text=text):
                self.assertFalse(ev.still(text))

    def test_turn_survives_compaction_and_slash_commands(self):
        """回放 #16：自动压缩后记录末尾是「引用了某文件」，等用户拍的那条还是最后一轮。"""
        ask = line("assistant", "AWAITING:\n1. 你拍 A/B", "a1")
        self.path.write_text(ask)
        before = ev.turn(self.pane)
        extra = [{"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "接着上文"}},
                 {"type": "attachment", "attachment": {"type": "compact_file_reference", "displayPath": "a.py"}},
                 {"type": "system", "subtype": "informational", "level": "info", "content": "提示"},
                 {"type": "user", "message": {"role": "user", "content": "<command-name>/model</command-name>"}},
                 {"type": "user", "message": {"role": "user", "content": "<local-command-stdout>ok</local-command-stdout>"}}]
        self.path.write_text(ask + "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in extra))
        self.assertEqual(ev.turn(self.pane), before)
        for text in ("那选 A", "<task-notification><task-id>a</task-id></task-notification>"):   # 真有新的一轮：没收尾
            self.path.write_text(ask + line("user", text, "u2"))
            self.assertIsNone(ev.turn(self.pane))

    def test_new_state_after_user_handled_pushes_again(self):
        self.tick(1000)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.say(1010, "AWAITING:\n1. 你拍 A/B")
        self.state("", "")
        self.say(1100, "你批了 A，我接着做")
        self.state("等用户", "你拍 C/D", awaiting_at="2026-10-17T11:00:00")
        self.say(1300, "AWAITING:\n1. 你拍 C/D")
        self.assertEqual(self.n.call_count, 2)
        self.assertIn("你拍 C/D", self.n.call_args[0][1])

    def test_task_completion_pushes_once(self):
        self.tick(1000)
        self.state("完成", state_at="2026-10-17T10:00:05")
        self.say(1010, "改完了\nREPORT #H 测试线")
        self.assertEqual(self.n.call_count, 1)
        self.say(1100, "顺手写了报告")
        self.assertEqual(self.n.call_count, 1)

    def test_completion_waits_for_background_tasks(self):
        """常驻台报了完成，后台测试还没跑完、或正文说还没部完：先不弹，跑完它自己会再报。"""
        self.tick(1000)
        self.state("完成", state_at="2026-10-17T10:00:05")
        pending = {"shells": 1, "last": ev.time.time()}
        with mock.patch.object(bark.live.line_bg, "pending", side_effect=lambda *a, **k: pending):
            self.say(1010, "改完了，测试在跑\nREPORT #H 测试线")
            pending = {}
            self.state("完成", state_at="2026-10-17T10:01:05")
            self.say(1050, "已交部署台，还没部完\nREPORT #H 测试线")
            self.n.assert_not_called()
            self.state("完成", state_at="2026-10-17T10:02:05")
            self.say(1090, "部完了\nREPORT #H 测试线")
        self.n.assert_called_once()

    def test_blocked_pushes(self):
        self.tick(1000)
        self.state("卡住", "缺一份原件", awaiting_at="2026-10-17T10:00:02")
        self.say(1010, "BLOCKED #H 测试线")
        self.assertEqual(self.n.call_count, 1)

    def test_approval_from_pane_status_pushes(self):
        self.tick(1000)
        self.pane = dict(self.pane, status="等确认", agent="codex")
        self.say(1010, "要跑 rm -rf 吗")
        self.assertEqual(self.n.call_count, 1)

    def test_approval_pushes_even_mid_turn(self):
        """权限框卡在轮中（收尾前）也推：等确认不靠「这轮收尾」，也不靠下一次正文变化。"""
        self.tick(1000)
        self.pane = dict(self.pane, status="等确认")
        with self.tp.open("a") as f:
            f.write(line("user", "继续", "u1") +
                    line("assistant", [{"type": "text", "text": "要跑吗"},
                                       {"type": "tool_use", "id": "t", "name": "Bash", "input": {}}], "a1"))
        with mock.patch.object(ev, "prompt", return_value="要跑吗"):   # 屏幕上的框
            self.tick(1010)
            self.assertEqual(self.n.call_count, 1)
            self.assertIn("等你确认", self.n.call_args[0][1])
            self.tick(1020)
        self.assertEqual(self.n.call_count, 1)   # 同一件不重复推

    def test_stale_state_without_new_signal_not_pushed(self):
        """状态文件还是上一轮的「等用户」，本轮已经答完没在等人 -> 不补推旧事。"""
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.tick(1000)
        self.say(1010, "顺带说一句，日志我已经清过了")
        self.n.assert_not_called()

    def test_mid_turn_reply_does_not_push(self):
        self.tick(1000)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        with self.tp.open("a") as f:
            f.write(line("user", "继续说", "u1") +
                    line("assistant", [{"type": "text", "text": "中途说明"},
                                       {"type": "tool_use", "id": "t", "name": "Bash", "input": {}}], "a1"))
        self.tick(1010)
        self.n.assert_not_called()   # 这轮还没收尾

    def test_subagent_completion_reported_by_parent_only(self):
        """子 agent（在 agent_parents 登记了父会话）自己那轮完成不推；父会话报完成才推。"""
        child = "sid-child"
        (self.status / f"{child}.json").write_text(json.dumps(
            {"state": "完成", "state_at": "2026-10-17T10:00:05"}, ensure_ascii=False))
        self.parent_of(child, SID)
        child_tp = self.tmp / f"{child}.jsonl"
        child_tp.write_text(line("user", "干活", "c0") + line("assistant", "做完了\nREPORT #H 子任务", "c1"))
        self.pane = dict(self.pane, sid=child)
        self.path = child_tp
        bark._STATE.clear(); ev.reset_memory()
        self.tick(1000)
        self.say(1010, "补充一句")
        self.n.assert_not_called()   # 子会话不自己报完成

        self.pane = dict(self.pane, sid=SID)
        self.path = self.tp
        bark._STATE.clear(); ev.reset_memory()
        self.state("完成", state_at="2026-10-17T10:00:05")
        self.tick(1100)
        self.say(1110, "全部做完\nREPORT #H 测试线")
        self.assertEqual(self.n.call_count, 1)   # 父会话照常推

    def test_pane_number_reuse_does_not_dedupe(self):
        self.tick(1000)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.say(1010, "AWAITING:\n1. 你拍 A/B")
        self.assertEqual(self.n.call_count, 1)
        tp2 = self.tmp / "sid-2.jsonl"
        tp2.write_text(line("user", "hi", "b0") + line("assistant", "新会话\nAWAITING:\n1. 你拍 A/B", "b1"))
        (self.status / "sid-2.json").write_text(json.dumps(
            {"state": "等用户", "awaiting": "你拍 A/B", "awaiting_at": "2026-10-17T10:00:01"}, ensure_ascii=False))
        self.swap("sid-2", tp2)
        self.say(1020, "新会话\nAWAITING:\n1. 你拍 A/B")   # 重开后的基线
        self.tick(1030)
        self.say(1040, "一样的事\nAWAITING:\n1. 你拍 A/B")
        self.assertEqual(self.n.call_count, 2)   # 号复用换了 sid，不算同一件

    def test_dedupe_survives_restart(self):
        self.tick(1000)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.say(1010, "AWAITING:\n1. 你拍 A/B")
        self.assertEqual(self.n.call_count, 1)
        bark._STATE.clear(); ev.reset_memory()   # 等价重启：去重状态在盘上
        self.say(1200, "还是一样的事")
        self.assertEqual(self.n.call_count, 1)

    def test_replied_at_ignores_rewrites_and_slash_commands(self):
        def row(role, text, ts, **kw):
            return json.dumps({"type": role, "timestamp": ts, "uuid": ts, "message": {"role": role, "content": text}, **kw}) + "\n"
        reply = row("user", "在吗", "2026-12-22T07:23:00Z") + row("assistant", [{"type": "text", "text": "好了"}], "2026-12-22T07:25:00Z")
        self.path.write_text(reply)
        self.assertEqual(ev.replied_at(self.pane), "2026-12-22T07:25:00Z")
        extra = (row("user", "<command-name>/model</command-name>", "2026-12-22T08:26:57Z")
                 + json.dumps({"type": "system", "subtype": "away_summary", "content": "回顾", "timestamp": "2026-12-22T08:40:00Z"}) + "\n"
                 + json.dumps({"type": "system", "subtype": "informational", "level": "info", "content": "提示", "timestamp": "2026-12-22T08:41:00Z"}) + "\n"
                 + json.dumps({"type": "custom-title", "customTitle": "#10"}) + "\n")
        self.path.write_text(reply + extra)
        os.utime(self.path, (2_000_000_000, 2_000_000_000))
        self.assertEqual(ev.replied_at(self.pane), "2026-12-22T07:25:00Z")
        self.path.write_text(row("user", "在吗", "2026-12-22T07:23:00Z"))
        self.assertEqual(ev.replied_at(self.pane), "")
        self.path = self.tmp / "missing.jsonl"
        self.assertIsNone(ev.replied_at(self.pane))

    def test_disabled_pane_still_silent(self):
        store.set_pane(PID, False)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.say(1010, "AWAITING:\n1. 你拍 A/B")
        self.n.assert_not_called()

    def test_pending_new_session_waits_for_own_turn(self):
        """别的 pane 里发生的变化不影响本条：主会话没有新回复就不推。"""
        self.tick(1000)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.tick(1010)
        self.n.assert_not_called()

    def test_history_report_inside_code_block_does_not_count(self):
        """正文里引用的历史 REPORT / 引用块里的 DONE 不算本轮交付。"""
        self.tick(1000)
        self.state("完成", state_at="2026-10-17T10:00:05")
        self.say(1010, "上一轮的记录长这样：\n```\nREPORT #H 老报告\nDONE\n```\n还有引用：\n> DONE\n")
        self.n.assert_not_called()

    def test_completion_needs_marker_on_its_own_line(self):
        """「已完成 REPORT 里的条目」这类行内文字不算交付标记。"""
        self.tick(1000)
        self.state("完成", state_at="2026-10-17T10:00:05")
        self.say(1010, "我已经把 REPORT 里的条目都核过了")
        self.n.assert_not_called()


class Fallback(Base):
    """结构化状态缺失（没装 Stop hook、runtime 不写状态）时的保守兜底：只看本轮自己的信号。"""

    def test_awaiting_signal_without_state_file_pushes(self):
        self.tick(1000)
        self.say(1010, "两条路\nAWAITING:\n1. 你拍 A/B")
        self.assertEqual(self.n.call_count, 1)
        self.assertIn("你拍 A/B", self.n.call_args[0][1])

    def test_no_signal_without_state_file_stays_silent(self):
        self.tick(1000)
        self.say(1010, "纯问答：这个函数返回 None")
        self.n.assert_not_called()

    def test_done_marker_without_state_file_pushes(self):
        self.tick(1000)
        self.say(1010, "交付了\nREPORT #H 测试线")
        self.assertEqual(self.n.call_count, 1)

    def test_fallback_can_be_switched_off(self):
        os.environ["TOWER_BARK_EVENTS"] = "0"
        self.addCleanup(os.environ.pop, "TOWER_BARK_EVENTS", None)
        self.tick(1000)
        self.say(1010, "AWAITING:\n1. 你拍 A/B")
        self.n.assert_not_called()


class Dedupe(Base):
    def test_unreadable_state_is_quarantined_not_silenced(self):
        """去重文件读坏：挪走重建，本次照推（不能永久静默），坏文件留证据。"""
        self.notified.write_text("{坏 json")
        self.tick(1000)
        self.state("等用户", "你拍 A/B", awaiting_at="2026-10-17T10:00:01")
        self.say(1010, "AWAITING:\n1. 你拍 A/B")
        self.assertEqual(self.n.call_count, 1)
        self.assertEqual(len(list(self.tmp.glob("bark-notified.json.bad-*"))), 1)

    def test_write_failure_keeps_memory_dedupe(self):
        """写盘失败不能当成「已记账」了事：内存里认这条，别反复推。"""
        event = ev.Event(SID, "等用户", "你拍 A/B", "等你拍板：你拍 A/B")
        with mock.patch.object(ev, "_write", return_value=False):
            self.assertTrue(ev.claim(event, 1000))
            self.assertFalse(ev.claim(event, 1001))
        self.assertFalse(self.notified.exists())   # 盘上确实没写进去
        self.assertFalse(ev.claim(event, 1002))    # 内存兜住

    def test_memory_cache_refreshed_after_successful_write(self):
        """写成功后内存与盘一致，换个进程（reset）也认得。"""
        event = ev.Event(SID, "等用户", "你拍 A/B", "等你拍板：你拍 A/B")
        self.assertTrue(ev.claim(event, 1000))
        ev.reset_memory()
        self.assertFalse(ev.claim(event, 1001))
        self.assertIn(event.fp, json.loads(self.notified.read_text()))

    def test_concurrent_claim_has_single_winner(self):
        """两条发送线程同时 claim 同一件事：只有一个 True（跨线程/跨进程都靠 .lock 串行）。"""
        event = ev.Event(SID, "等用户", "你拍 A/B", "等你拍板：你拍 A/B")
        wins = []
        start = threading.Barrier(8)

        def go():
            start.wait()
            wins.append(ev.claim(event, 1000))

        threads = [threading.Thread(target=go) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(wins.count(True), 1)
        self.assertEqual(len([k for k in json.loads(self.notified.read_text())]), 1)

    def test_lock_file_is_separate_from_data_file(self):
        """锁的是独立 .lock，不锁数据文件本身。"""
        self.assertTrue(ev.claim(ev.Event(SID, "等用户", "x", "等你拍板：x"), 1000))
        self.assertTrue((self.tmp / "bark-notified.json.lock").exists())


if __name__ == "__main__":
    import unittest
    unittest.main()
