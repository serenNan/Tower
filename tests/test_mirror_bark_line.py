"""整条线 Bark：执行者在跑不推、全停满 60 秒只推一次、弹框立刻推、常驻台全停不推。去重表在临时目录。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.notify.mirror_bark_line as bl  # noqa: E402
import tower_app.features.web.home.line_status as ls  # noqa: E402


AT_100 = "1970-01-01T00:01:40Z"


def pane(pid, status, name, owner=None, tab="t1"):
    return {"id": pid, "name": name, "status": status, "owner": owner, "workspace_id": "w", "tab_id": tab,
            "agent": "codex", "sid": "sid-" + pid}


class TestBarkLine(unittest.TestCase):
    def setUp(self):
        ls.reset()
        tmp = tempfile.mkdtemp()
        self.inbox = os.path.join(tmp, 'inbox.json')
        self.enterContext(mock.patch.dict(os.environ, TOWER_NOTIFY_INBOX=self.inbox))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_BOARD_STATUS_DIR": tmp, "TOWER_MIRROR_ROOT": tmp}))
        self.replied = {}  # pane -> 最后回复时间；没写的当作第 100 秒
        self.enterContext(mock.patch.object(bl.ev, "replied_at", side_effect=lambda p: self.replied.get(p["id"], AT_100)))
        self.said, self.asked = {}, {}  # pane -> 这一轮正文 / 用户最后开口的时间
        self.enterContext(mock.patch.object(bl.ev, "turn_text", side_effect=lambda p: (self.said.get(p["id"], ""),) * 2))
        self.enterContext(mock.patch.object(bl.live, "asked_at", side_effect=lambda p: self.asked.get(p["id"], "")))
        self.busy = set()  # 记录末尾已经有新的一轮的 pane
        self.enterContext(mock.patch.object(bl.live, "busy", side_effect=lambda p: p["id"] in self.busy))
        self.enterContext(mock.patch.object(bl.live, "pulled", set()))
        self.enterContext(mock.patch.object(bl, "_latest", {}))
        self.enterContext(mock.patch.object(bl, "_done", {}))
        self.enterContext(mock.patch.object(bl, "_boot", []))
        self.enterContext(mock.patch.object(bl, "_SEEN", set()))
        self.enterContext(mock.patch.dict(os.environ, TOWER_BARK_NOTIFIED=os.path.join(tmp, "n.json")))
        self.enterContext(mock.patch.object(bl.ev, "_approval_key", return_value="允许 rm？"))
        self.on = ["L"]  # 默认 L 线开了通知开关
        self.muted = ["L", "C"]  # 桌面默认开：测手机这一路时先关掉
        self.enterContext(mock.patch.object(bl.store, "enabled", side_effect=lambda: self.on))
        self.enterContext(mock.patch.object(bl.store, "muted", side_effect=lambda: self.muted))
        bl.ev.reset_memory()
        self.sent, self.claimed = [], set()

    def just_started(self):
        ls._boot[0] = True  # 看板刚起来：已经停着的线首轮就判为停下

    def tick(self, g, tasks, t):
        self.tick_bg(g, tasks, t, {})

    def tick_bg(self, g, tasks, t, pending):
        ls.annotate(g, tasks, now=t, bg=lambda p: pending)
        bl.tick(g, lambda title, body: self.sent.append((title, body)), t)
        self.claimed = set(bl.ev.load())

    def test_member_channels_and_destination(self):
        self.muted = []
        root = pane('L', '空闲', 'root')
        child = pane('C', '等确认', 'child', owner='L')
        groups = [('s', [root, child])]
        with mock.patch.object(bl.desktop, 'notify') as send:
            self.tick(groups, {'L': {}}, 0)
            send.assert_called_once_with('C', 'child', bl.ev.APPROVAL_BODY)
            self.assertTrue(os.path.exists(self.inbox))
            self.assertEqual(len(self.sent), 1)
            self.on = []
            child['status'] = '空闲'
            self.tick(groups, {'L': {}}, 1)
            self.tick(groups, {'L': {}}, 100)
            self.assertEqual(send.call_args.args[:2], ('L', 'root'))
            self.assertEqual([item['pane'] for item in json.loads(Path(self.inbox).read_text())], ['L', 'C'])
            self.assertEqual(len(self.sent), 1)

    def test_muting_root_silences_line_and_member_only_itself(self):
        self.on = []
        child = pane('C', '等确认', 'child', owner='L')
        groups = [('s', [pane('L', '空闲', 'root'), child])]
        for muted, approval, stopped in ((['L'], [], []), (['C'], [], ['L']), ([], ['C'], ['L'])):
            with self.subTest(muted=muted), mock.patch.object(bl.desktop, 'notify') as send:
                self.muted = muted
                Path(os.environ["TOWER_BARK_NOTIFIED"]).unlink(missing_ok=True); bl._done.clear(); ls.reset()
                child['status'] = '等确认'
                self.tick(groups, {'L': {}}, 0)
                self.assertEqual([call.args[0] for call in send.call_args_list], approval)
                send.reset_mock()
                child['status'] = '空闲'
                self.tick(groups, {'L': {}}, 1)
                self.tick(groups, {'L': {}}, 100)
                self.assertEqual([call.args[0] for call in send.call_args_list], stopped)
        self.assertEqual(self.sent, [])

    def test_waiting_before_start_silent_on_both_channels(self):
        self.muted = []
        with mock.patch.object(bl.desktop, 'notify') as send:
            self.tick([('s', [pane('L', '等确认', 'root')])], {'L': {}}, 1000)
            self.assertTrue(self.claimed)
            self.assertFalse(self.sent)
            send.assert_not_called()
            self.assertFalse(os.path.exists(self.inbox))

    def test_phone_only_no_inbox(self):
        self.tick([('s', [pane('L', '等确认', 'root')])], {'L': {}}, 0)
        self.assertTrue(self.sent)
        self.assertFalse(os.path.exists(self.inbox))

    def test_executor_running_no_push(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "在跑", "c", owner="L")])]
        for t in (0, 100, 500):
            self.tick(g, {"L": {}}, t)
        self.assertEqual(self.sent, [])

    def test_stopped_pushes_once(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "空闲", "c", owner="L")])]
        self.tick(g, {"L": {}}, 0)
        self.assertEqual(self.sent, [])  # 交接空档内不推
        for t in (5, 61, 300):
            self.tick(g, {"L": {}}, t)
        self.assertEqual(self.sent, [("#1 x", "待你指示：已完成当前步骤")])

    def test_approval_pushes_immediately_with_blocked_pane_title(self):
        g = [("s", [pane("L", "空闲", "#1 x"), pane("C", "等确认", "x-codex", owner="L")])]
        self.tick(g, {"L": {}}, 0)
        self.assertEqual(self.sent, [("x-codex", bl.ev.APPROVAL_BODY)])

    def test_switch_off_line_not_pushed(self):
        self.on = []  # 没开开关：停下、弹框都不推
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "等确认", "c", owner="L")])]
        for t in (0, 61, 300):
            self.tick(g, {"L": {}}, t)
        self.assertEqual(self.sent, [])

    def test_switch_on_executor_counts_for_line(self):
        self.on = ["C"]  # 只在执行者上开了也算这条线开了
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "空闲", "c", owner="L")])]
        for t in (0, 61):
            self.tick(g, {"L": {}}, t)
        self.assertEqual(len(self.sent), 1)

    def stop(self, *panes, t):
        for now in (t, t + 10):
            self.tick([("s", list(panes))], {"L": {}}, now)
        return len(self.sent)

    def test_only_new_reply_pushes_again(self):
        root, child = pane("L", "做完", "#1 x"), pane("C", "空闲", "c", owner="L")
        self.replied = {"L": "2026-01-01T01", "C": "2026-01-01T02"}
        self.assertEqual(self.stop(root, child, t=0), 1)
        self.assertEqual(self.stop(root, t=100), 1)      # 关掉执行者不算又停下一次
        ls.reset()
        self.assertEqual(self.stop(root, t=200), 1)      # 重新计时、没有新回复：不推
        self.replied["L"] = "2026-01-01T03"
        self.assertEqual(self.stop(root, t=300), 2)      # 真有新回复才推

    def test_line_without_any_reply_is_silent(self):
        self.replied = {"L": ""}
        self.assertEqual(self.stop(pane("L", "做完", "#1 x"), t=0), 0)
        self.replied = {"L": None}   # 读不到会话记录的客户端：沿用停下时间，宁可推
        self.assertEqual(self.stop(pane("L", "做完", "#1 x"), t=100), 1)

    def bg(self, t, text, replied=None, asked=None):
        """后台任务还在跑时会话停下：正文是 text。"""
        self.said["L"] = text
        if replied:
            self.replied["L"] = replied
        if asked:
            self.asked["L"] = asked
        g = [("s", [pane("L", "做完", "#4 x")])]
        for now in (t, t + 10):
            self.tick_bg(g, {"L": {}}, now, {"shells": 1})
        self.assertEqual(g[0][1][0]["line_bg"], "shell")
        return [body for _, body in self.sent]

    def test_waiting_for_background_task_is_silent(self):
        """回放：全量测试跑满 10 分钟，会话没有要用户做的事，过去照样弹「后台指令已跑 N 分钟」。"""
        for text in ("全量测试在跑。\n\nAWAITING: 无", "AWAITING: 等全量测试跑完", "AWAITING:\n1. 等部署台回报\n2. 等 8090 部署结果", "还在跑"):
            with self.subTest(text=text):
                ls.reset(), bl._done.clear()
                self.assertEqual(self.bg(0, text) + self.bg(700, text) + self.bg(3500, text), [])
        self.assertEqual(self.bg(3601, "还在跑"), ["等了一个多小时还没动静，可能卡住了"])
        self.assertEqual(len(self.bg(4000, "还在跑")), 1)

    def test_finished_means_tests_and_deploys_are_finished_too(self):
        """回放 #20：部署交给部署台、还没部完，末尾写「无」，过去 8 分钟弹了 3 次「做完」。真部完才弹一次。"""
        line = pane("L", "做完", "#20 x")
        for n, text in enumerate(("合并和部署已交出去，**还没部完**。\nAWAITING: 无", "云端 8011 还没部，排在乙方后面。\nAWAITING: 无",
                                  "只剩云端 8011 还在排队，部完我核一遍告诉你。\nAWAITING: 无")):
            self.said["L"], self.replied["L"] = text, f"1970-01-01T00:0{n + 2}:00Z"
            self.assertEqual(self.stop(line, t=n * 60 + 120), 0)
        self.said["L"], self.replied["L"] = "8011 部完了，核过正常。\nAWAITING: 无", "1970-01-01T00:10:00Z"
        self.stop(line, t=600)
        self.assertEqual(self.sent, [("#20 x", "做完了，点开看结果")])

    def test_waiting_with_no_answer_is_told_once_after_an_hour(self):
        """从正文猜的「还在等」可能猜错：停满一小时没动静，提醒一次，不能永远不说。"""
        self.said["L"], line = "还没部完。\nAWAITING: 无", pane("L", "做完", "#20 x")   # 第 100 秒回复的
        self.assertEqual([self.stop(line, t=t) for t in (100, 1800, 3600, 3701, 5000)], [0, 0, 0, 1, 1])
        self.assertEqual(self.sent[0][1], "等了一个多小时还没动静，可能卡住了")

    def test_long_running_service_does_not_hide_later_work(self):
        """后台挂着一个预览服务几小时了：之后每次把活干完照常通知；服务起来不久时先当任务等。"""
        g = [("s", [pane("L", "做完", "#1 x")])]
        def done(at, clock, start=0):
            self.said["L"], self.replied["L"] = "都做完了。\nAWAITING: 无", clock
            for t in (at, at + 10):
                self.tick_bg(g, {"L": {}}, t, {"shells": 1, "shell_since": start, "last": start})
            return [body for _, body in self.sent]
        self.assertEqual(done(600, "1970-01-01T00:10:00Z", start=1), [])
        self.assertEqual(done(7200, "1970-01-01T02:00:00Z", start=1), ["做完了，点开看结果"])
        self.assertEqual(len(done(7300, "1970-01-01T02:01:40Z", start=7250)), 1)   # 又起了一轮测试：等它

    def test_subagent_counts_as_unfinished_work(self):
        """后台子代理在审代码：没有要用户做的事就等，满 30 分钟界面转橙也不弹；有事要用户拍，马上弹。"""
        g, start = [("s", [pane("L", "做完", "#1 x")])], ls.time.time() - 2400
        n = {"agents": 1, "agent_since": start, "last": start}
        self.replied["L"] = datetime.fromtimestamp(start + 5, timezone.utc).isoformat()
        def tick(offset):
            ls.annotate(g, {"L": {}}, now=start + offset, bg=lambda p: n)
            bl.tick(g, lambda title, body: self.sent.append(body), start + offset)
            return len(self.sent)
        self.said["L"] = "在审。\nAWAITING: 无"
        self.assertEqual([tick(t) for t in (2400, 2410, 3500)], [0, 0, 0])
        self.assertEqual(g[0][1][0]["line"], "you")
        self.said["L"] = "在审。\nAWAITING: 你拍 用甲还是乙：甲（建议）/乙"
        self.assertEqual([tick(t) for t in (3510, 3520)], [1, 1])
        ls.reset(), self.sent.clear(), bl._done.clear()
        n.update(agent_since=ls.time.time() - 5, last=ls.time.time() - 5)   # 刚起的子代理：界面还是绿的
        self.said["L"], self.replied["L"] = "在审。\nAWAITING: 你拍 用丙还是丁：丙（建议）/丁", datetime.fromtimestamp(start + 2395, timezone.utc).isoformat()
        self.assertEqual((tick(2400), g[0][1][0]["line"]), (1, "run"))

    def test_waiting_for_others_while_an_old_service_runs_is_silent(self):
        """后台挂着几小时的服务，会话写明在等部署台：不能说成做完了。"""
        self.said["L"], self.replied["L"] = "AWAITING: 等部署台部 8011", "1970-01-01T02:00:00Z"
        for t in (7200, 7210, 20000):
            self.tick_bg([("s", [pane("L", "做完", "#1 x")])], {"L": {}}, t, {"shells": 1, "shell_since": 1, "last": 1})
        self.assertEqual(self.sent, [])

    def test_only_a_monitor_left_is_silent(self):
        self.said["L"] = "看着日志。\nAWAITING: 无"
        for t in (120, 130, 5000):
            self.tick_bg([("s", [pane("L", "做完", "#1 x")])], {"L": {}}, t, {"shells": 1, "monitors": 1})
        self.assertEqual(self.sent, [])

    def test_new_turn_already_started_is_not_judged_by_old_text(self):
        """用户刚回了话、状态还没跟上：这时读不到这一轮正文，不能拿上一轮的事再弹。"""
        self.busy.add("L")
        self.assertEqual(self.bg(0, "AWAITING: 你做：发给客户"), [])

    def test_ask_is_pushed_at_once_while_background_runs(self):
        """回放 #16：后台挂着预览服务，会话其实在等拍板，过去要等 10 分钟还写成「后台运行中」。"""
        ask = "AWAITING:\n1. 等部署台回报\n2. 你拍 这批改动：提交合主线（建议）/再改"
        self.assertEqual(self.bg(0, ask), ["待你指示：你拍 这批改动：提交合主线（建议）/再改"])
        self.assertEqual(len(self.bg(4000, ask)), 1)

    def test_same_ask_repeats_only_after_user_speaks(self):
        """回放：后台任务每跑完一个，会话醒来报一次、接着跑下一个，要做的事没变，过去 25 分钟弹了 4 次。"""
        ask = "AWAITING: 你拍 用 P104 再登一次：登（建议）/先不登"
        self.assertEqual(len(self.bg(0, ask, "2026-01-01T01", "2026-01-01T00")), 1)
        self.assertEqual(len(self.bg(100, "又跑完一批\n" + ask, "2026-01-01T02")), 1)
        self.assertEqual(len(self.bg(300, "AWAITING:\n1. 你拍 改动：提交（建议）/先不提交", "2026-01-01T04")), 2)  # 有新的事
        self.assertEqual(len(self.bg(400, ask, "2026-01-01T06", "2026-01-01T05")), 3)   # 用户问过一句，回答了要告诉他

    def test_background_ending_without_reply_does_not_repeat(self):
        ask = "AWAITING: 你做：发给客户"
        self.bg(0, ask)
        self.assertEqual(self.stop(pane("L", "做完", "#4 x"), t=100), 1)

    def test_stopped_line_waiting_for_others_is_silent(self):
        """回放：整条线停下，只是在等部署台、等别的会话。"""
        status = Path(os.environ["TOWER_BOARD_STATUS_DIR"]) / "sid-L.json"
        cases = ((["等部署台合 main、部 8011"], None), (["等单部署多用户部 8090，部好我通知你", "等部署台合 main"], None),
                 (["无需操作，等部署台合完"], None), ([], "待你指示：已完成当前步骤"), (["无"], "做完了，点开看结果"),
                 (["等部署台合 main", "你做：问客户改过没有"], "待你指示：你做：问客户改过没有"),
                 (["是否提交并交部署台合并"], "待你指示：是否提交并交部署台合并"))
        for n, (items, body) in enumerate(cases):
            with self.subTest(items=items):
                status.write_text(json.dumps({"state": "等用户", "awaiting_items": items}))
                self.sent.clear()
                self.replied["L"] = f"2026-01-01T0{n}"
                self.stop(pane("L", "做完", "#1 x"), t=n * 100)
                self.assertEqual(self.sent, [("#1 x", body)] if body else [])

    CLOSING = (   # 12-22、12-23 真弹过的三条，弹完几秒窗口就关了
        "检查全过。\n\nAWAITING:\n1. #M Tower 模型选择器支持 5.6 并自动升级 · 请求关线 · 已核：worktree/分支已删、无未提交、遗留：无 · 用户原话：“关掉（建议）”",
        "可以关。\n\nREPORT #G 电脑桌面通知\nAWAITING:\n1. #G 电脑桌面通知 · 请求关线 · 已核：worktree/分支已删、无未提交、遗留：无 · 用户原话：“应该没有什么要改的吧？可以收尾关掉了吧？”",
        "已通知个人总管关线。\n\nAWAITING:\n1. #D 每晚测试 3 组超时修复 · 请求关线 · 已核无遗留 · 用户原话：“是不是可以收尾关掉了？”",
        "关线请求已发。\n\nAWAITING:\n1. #K 飞书 MCP 自动写日报调研 · 请求关线 · 已核：无未提交、遗留：无 · 用户原话：“可以”\n2. 你做：12-27 前重新登录")

    def test_line_asking_to_be_closed_is_silent(self):
        """回放 #M、#G、#D：用户说了关掉，会话把「请求关线」写进 AWAITING，关窗前又弹一次「待你指示」。"""
        self.muted = []
        with mock.patch.object(bl.desktop, "notify") as send:
            for n, text in enumerate(self.CLOSING):
                with self.subTest(text=text):
                    self.replied["L"] = f"1970-01-01T00:0{n + 2}:00Z"
                    self.said["L"] = text
                    self.stop(pane("L", "做完", "#1 x"), t=n * 60 + 120)
                    ls.reset(), self.bg(n * 60 + 140, text)   # 后台还挂着服务也一样
                    ls.reset()
                    self.assertEqual((self.sent, send.call_count, os.path.exists(self.inbox)), ([], 0, False))
            self.replied["L"], self.said["L"] = "1970-01-01T00:10:00Z", "还不能关。\nAWAITING: 你拍 没合的改动：合（建议）/丢掉"
            self.stop(pane("L", "做完", "#1 x"), t=600)   # 总管退回来又有事要拍：照常弹
            self.assertEqual([body for _, body in self.sent], ["待你指示：你拍 没合的改动：合（建议）/丢掉"])

    def test_line_never_closed_is_told_once_after_an_hour(self):
        self.said["L"], line = self.CLOSING[0], pane("L", "做完", "#1 x")   # 第 100 秒回复的
        self.assertEqual([self.stop(line, t=t) for t in (100, 1800, 3680, 3701, 5000)], [0, 0, 0, 1, 1])
        self.assertEqual(self.sent[0][1], "等了一个多小时还没动静，可能卡住了")

    def test_closing_line_without_readable_transcript_counts_from_stop(self):
        """读不到会话记录的客户端：从停下算起，不能一发请求就说等了一个多小时。"""
        status = Path(os.environ["TOWER_BOARD_STATUS_DIR"]) / "sid-L.json"
        status.write_text(json.dumps({"state": "等用户", "awaiting_items": ["#B abc · 请求关线 · 已核无改动、无遗留"]}))
        self.replied["L"] = None
        bl._boot.append(0)   # 看板早就起来了
        g, start = [("s", [pane("L", "做完", "#B abc")])], ls.time.time()
        for t in (start, start + 10, start + 600):
            self.tick(g, {"L": {}}, t)
        self.assertEqual(self.sent, [])

    def test_failed_phone_push_is_not_retried_once_the_pane_is_gone(self):
        g, tried = [("s", [pane("L", "做完", "#1 x")])], []
        def tick(groups, t):
            ls.annotate(groups, {"L": {}}, now=t, bg=lambda p: {})
            bl.tick(groups, lambda title, body: tried.append(t) or False, t)
        self.said["L"] = "AWAITING: 你拍 A/B"
        for t in (0, 10):
            tick(g, t)
        self.assertEqual(tried, [10])
        for t in (30, 100, 500):
            tick([("s", [pane("X", "在跑", "#2 y")])], t)
        self.assertEqual(tried, [10])

    def test_stale_status_file_does_not_decide(self):
        """状态文件还是上一轮的：以这一轮正文为准。"""
        status = Path(os.environ["TOWER_BOARD_STATUS_DIR"]) / "sid-L.json"
        status.write_text(json.dumps({"state": "等用户", "awaiting_items": ["等部署台合 main"]}))
        self.said["L"] = "部好了\nAWAITING:\n1. 你做：刷新看看"
        self.stop(pane("L", "做完", "#1 x"), t=0)
        self.assertEqual(self.sent, [("#1 x", "待你指示：你做：刷新看看")])

    def test_line_woken_right_after_stopping_is_not_pushed(self):
        """回放 #4：20:37:35 停下，20:37:43 部署台来信又开跑，20:37:45 照样弹了；看板状态还没跟上。"""
        self.busy.add("L")
        g = [("s", [pane("L", "做完", "#4 x")])]
        def tick(t):
            ls.annotate(g, {"L": {}}, now=t, bg=lambda p: {})
            ls._info["L"].setdefault("since_wall", 0)
            if "since" in ls._info["L"]:
                ls._info["L"]["since_wall"] = 0
            bl.tick(g, lambda title, body: self.sent.append(title), t)
            return len(self.sent)
        self.assertEqual([tick(t) for t in (0, 10, 20)], [0, 0, 0])
        self.assertEqual(tick(40), 1)      # 一直没跑起来：真卡在半路，要告诉用户

    def test_pulled_ask_returns_to_list_without_banner(self):
        """后台任务把会话叫醒又停下：要做的事没变，用户还没看过，就悄悄放回列表。"""
        self.muted, ask = [], "AWAITING: 你做：发给客户"
        rows = lambda: json.loads(Path(self.inbox).read_text())
        with mock.patch.object(bl.desktop, "notify") as send:
            self.bg(0, ask, "2026-01-01T01")
            self.assertNotIn("quiet", rows()[0])   # 头一回：桌面壳要弹
            bl.inbox.post({"op": "clear"})
            self.bg(100, ask, "2026-01-01T02")
            self.assertEqual(rows(), [])        # 用户看过了：不再放回
            bl.live.pulled.add("L")
            self.bg(200, ask, "2026-01-01T03")
            self.assertEqual([row["body"] for row in rows()], ["待你指示：你做：发给客户"])
            self.assertTrue(rows()[0]["quiet"])     # 桌面壳看到这个就不弹
            send.assert_called_once()

    def test_idle_line_stays_silent_after_table_overflows(self):
        """去重表满了会丢最旧的登记：一直停着的线不能因此又推一遍。"""
        idle = pane("L", "做完", "#1 x")
        self.assertEqual(self.stop(idle, t=0), 1)
        with mock.patch.object(bl.ev, "KEEP", 3):
            for n in range(5):
                bl.ev.claim(bl.ev.Event("other", "待你指示", str(n), ""), 100 + n)
            self.assertEqual(len(bl.ev.load()), 3)
            self.assertEqual(self.stop(idle, t=200), 1)

    def test_later_tag_not_pushed(self):
        g = [("s", [pane("L", "做完", "#1 x")])]
        for t in (0, 61, 300):
            self.tick(g, {"L": {"quadrant": "q4"}}, t)
        self.assertEqual(self.sent, [])

    def test_resident_approval_left_to_switch_chain(self):
        g = [("s", [pane("R", "等确认", "部署台")])]
        self.tick(g, {}, 0)
        self.assertEqual(self.sent, [])

    def test_waiting_long_before_start_claims_without_push(self):
        """重启时早就停着的线：登记不推，不一次性推一批。"""
        self.just_started()
        g = [("s", [pane("L", "做完", "#1 x")])]
        for t in (1000, 1061):  # transcript 最后写入是 100，早于首轮 90 秒以上
            self.tick(g, {"L": {}}, t)
        self.assertEqual((self.sent, len(self.claimed)), ([], 1))

    def test_new_prompt_right_after_start_is_pushed(self):
        """回放：看板重启后 90 秒内新弹的权限框，过去被登记成「已推」，再也不推。"""
        p = pane("L", "在跑", "#1 x")
        g = [("s", [p])]
        self.tick(g, {"L": {}}, 1000)
        p["status"] = "等确认"
        for t in (1010, 1020, 1600):
            self.tick(g, {"L": {}}, t)
        self.assertEqual(self.sent, [("#1 x", bl.ev.APPROVAL_BODY)])

    def test_stopped_during_restart_gap_is_pushed(self):
        """重启空档里刚停下的（首轮前 90 秒内还有动静）也要推；早推过的由去重表挡。"""
        self.just_started()
        self.tick([("s", [pane("L", "做完", "#1 x")])], {"L": {}}, 150)
        self.assertEqual(len(self.sent), 1)

    def test_prompt_raised_during_restart_gap_is_pushed(self):
        """重启空档里弹的确认框：Codex 弹框前没有新回复，得看会话文件刚动过没有。"""
        path = Path(tempfile.mkdtemp()) / "sid.jsonl"
        path.write_text("{}")
        for wrote, sent in ((800, 0), (990, 1)):
            with self.subTest(wrote=wrote), mock.patch.object(bl.ev.tr, "transcript_path", return_value=str(path)):
                os.utime(path, (wrote, wrote))
                ls.reset(), bl._boot.clear(), bl._SEEN.clear()
                Path(os.environ["TOWER_BARK_NOTIFIED"]).unlink(missing_ok=True); bl._done.clear()
                self.tick([("s", [pane("L", "等确认", "#1 x")])], {"L": {}}, 1000)
                self.assertEqual(len(self.sent), sent)

    def test_old_prompt_stays_silent_when_another_member_just_wrote(self):
        """启动前早就卡着的确认框：同线另一个会话刚写过记录，也不算新弹的。"""
        tmp = Path(tempfile.mkdtemp())
        for pid, wrote in (("L", 995), ("C", 100)):
            (tmp / pid).write_text("{}")
            os.utime(tmp / pid, (wrote, wrote))
        root, child = pane("L", "在跑", "#1 x"), pane("C", "等确认", "c", owner="L")
        for first in ([root, child], [root]):   # 首轮就到齐；首轮只读到组长，下一轮才读到弹框的
            with self.subTest(first=len(first)), \
                    mock.patch.object(bl.ev.tr, "transcript_path", side_effect=lambda p: str(tmp / p["id"])):
                ls.reset(), bl._boot.clear(), bl._SEEN.clear()
                Path(os.environ["TOWER_BARK_NOTIFIED"]).unlink(missing_ok=True); bl._done.clear()
                for t, panes in ((1000, first), (1010, [root, child])):
                    self.tick([("s", panes)], {"L": {}}, t)
                self.assertEqual((self.sent, len(self.claimed)), ([], 1))

    def test_line_found_late_is_judged_by_start_time(self):
        """启动前 20 秒才停下、启动后第 80 秒才读到：按启动那一刻算是新事，要推。"""
        self.just_started()
        busy, late = pane("B", "在跑", "#2 y", tab="t2"), pane("L", "做完", "#1 x")
        for t, panes in ((120, [busy]), (200, [busy, late]), (208, [busy, late])):  # 最后回复在第 100 秒
            self.tick([("s", panes)], {"L": {}, "B": {}}, t)
        self.assertEqual(len(self.sent), 1)

    def test_empty_first_round_does_not_use_up_baseline(self):
        self.just_started()
        bl.tick([], self.fail, 990)  # 刚启动没读到会话
        self.tick([("s", [pane("L", "做完", "#1 x")])], {"L": {}}, 1000)
        self.assertEqual((self.sent, len(self.claimed)), ([], 1))

    def test_old_line_showing_up_late_after_start_is_silent(self):
        """首轮只读到部分会话：晚一轮才出现的老线、读不到记录时间的老线，也不许趁重启推一批。"""
        busy, late = pane("B", "在跑", "#2 y", tab="t2"), pane("L", "做完", "#1 x")
        for at in (AT_100, None):
            with self.subTest(at=at):
                self.replied = {"L": at}
                ls.reset(), bl._boot.clear(), bl._SEEN.clear()
                self.just_started()
                for t, panes in ((1000, [busy]), (1010, [busy, late]), (1020, [busy, late]), (1200, [busy, late])):
                    self.tick([("s", panes)], {"L": {}, "B": {}}, t)
                self.assertEqual(self.sent, [])

    def test_running_line_that_stops_right_after_start_is_pushed(self):
        """启动时还在跑、90 秒内停下：读不到记录时间也要推。"""
        self.just_started()
        p = pane("L", "在跑", "#1 x")
        self.replied = {"L": None}
        self.tick([("s", [p])], {"L": {}}, 1000)
        p["status"] = "做完"
        for t in (1010, 1020, 1030):
            self.tick([("s", [p])], {"L": {}}, t)
        self.assertEqual(len(self.sent), 1)

    def test_stuck_background_right_after_start_is_pushed(self):
        self.just_started()
        g = [("s", [pane("L", "做完", "#1 x")])]
        for t in (1000, 1300, 4610):
            with mock.patch.object(bl, "RECENT", 4000):  # 放宽窗口：三轮都算刚启动
                self.tick_bg(g, {"L": {}}, t, {"shells": 1})
        self.assertEqual(len(self.sent), 1)

    def test_unsent_push_is_retried_after_restart(self):
        """推送失败后看板重启、又过了 90 秒：不能当旧事消音。"""
        g = [("s", [pane("L", "等确认", "#1 x")])]
        bl._boot.append(0)  # 首推时看板早就起来了
        ls.annotate(g, {"L": {}}, now=100, bg=lambda p: {})
        bl.tick(g, lambda title, body: False, 100)
        bl._boot.clear(), bl._SEEN.clear(), bl.ev.reset_memory()
        bl.tick(g, lambda title, body: self.sent.append(title), 1000)
        self.assertEqual(self.sent, ["#1 x"])

    def test_resident_stopped_no_push(self):
        g = [("s", [pane("R", "做完", "部署台")])]
        for t in (0, 100):
            self.tick(g, {}, t)
        self.assertEqual(self.sent, [])


class TestRewrittenTranscript(unittest.TestCase):
    def test_rewrite_without_new_reply_is_not_a_new_stop(self):
        """会话文件被原样改写（改名、恢复会话都会）：回复还是一小时前那条，不能再推一遍。"""
        ls.reset(); bl.ev.reset_memory()
        tmp = Path(tempfile.mkdtemp())
        path = tmp / 'sid.jsonl'
        def reply(ts):
            return json.dumps({'type': 'assistant', 'uuid': ts, 'timestamp': ts,
                               'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': '好了'}]}}) + '\n'
        env = dict(TOWER_BARK_PANES='bark.json', TOWER_DESKTOP_PANES='desktop.json', TOWER_BARK_NOTIFIED='notified.json',
                   TOWER_NOTIFY_INBOX='inbox.json', TOWER_BOARD_STATUS_DIR='status', TOWER_MIRROR_ROOT='root')
        self.enterContext(mock.patch.dict(os.environ, {key: str(tmp / name) for key, name in env.items()}))
        self.enterContext(mock.patch.object(bl.ev.tr, 'transcript_path', return_value=str(path)))
        self.enterContext(mock.patch.object(bl, '_boot', [0]))  # 看板早就起来了
        self.enterContext(mock.patch.object(bl, '_latest', {}))
        bl.store.set_pane('L', True)
        bl.store.set_pane('L', False, 'desktop')
        groups, sent = [('s', [pane('L', '做完', '#10 x')])], []
        def stopped(text, now):
            path.write_text(text)
            os.utime(path, (now, now))
            for t in (now, now + 10):
                ls.annotate(groups, {'L': {}}, now=t, bg=lambda p: {})
                bl.tick(groups, lambda title, body: sent.append(title), t)
            return len(sent)
        first = reply('2026-12-22T07:25:11.703Z')
        self.assertEqual(stopped(first, 1000), 1)
        self.assertEqual(stopped(first, 5000), 1)
        self.assertEqual(stopped(first + reply('2026-12-22T09:03:10.000Z'), 9000), 2)


class TestOldChainSkipsLines(unittest.TestCase):
    def test_ledger_line_not_pushed_by_switch_chain(self):
        import tower_plugins.notify.mirror_bark as bark
        p = dict(pane("L", "做完", "#1 x"), line="you", line_task=True)
        with mock.patch.object(bark.store, "enabled", return_value=["L"]), \
                mock.patch.object(bark.store, "muted", return_value=[]), mock.patch.object(bark.line, "tick"), \
                mock.patch.object(bark.ev, "turn") as turn:
            bark.tick(now=0, notify=lambda *a: None, groups=[("s", [p])])
        turn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
