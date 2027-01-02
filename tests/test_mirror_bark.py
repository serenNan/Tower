"""Bark 通知开关：接口、存储、冷却合并、只推回复、重启不补推、未开启不读 transcript。notify 一律 mock。
推送时机（是否值得打扰用户）由 tests/test_mirror_bark_event.py 守。"""
import http.client, json, os, unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_server as T
import tower_plugins.notify.bark_switch as switch
import tower_plugins.notify.mirror_bark as bark
import tower_plugins.notify.mirror_bark_event as ev
import tower_plugins.notify.mirror_bark_store as store
import tower_plugins.notify.mirror_ui_bark as mirror_ui_bark

PID = "w1:p1"


def line(role, content, uuid):
    if isinstance(content, str) and role == "assistant":
        content = [{"type": "text", "text": content}]
    return json.dumps({"type": role, "uuid": uuid, "message": {"role": role, "content": content}}, ensure_ascii=False) + "\n"


class Http(T.Base):
    def test_inbox_requests(self):
        path = '/notify-inbox'
        with mock.patch.dict(os.environ, TOWER_NOTIFY_INBOX=str(self.tmp / 'inbox.json')):
            self.assertEqual(self.req('GET', path=path)[0], 200)
            for bad in ([], {}, {'op': []}, {'op': 'read', 'id': 'x'}, {'op': 'dismiss', 'id': 1},
                        {'op': 'clear', 'id': 'x'}, {'op': 'other'}, {'op': 'read_all'}):
                self.assertEqual(self.req('POST', bad, path)[0], 400)
            self.assertEqual(self.req('POST', {'op': 'clear'}, path, **{'X-Board-Token': ''})[0], 403)
            self.assertEqual(self.req('POST', {'op': 'clear'}, path)[0], 200)

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"TOWER_BARK_PANES": str(self.tmp / "bark.json"),
                                           "TOWER_DESKTOP_PANES": str(self.tmp / "desktop.json"),
                                           "TOWER_BARK_SWITCH": str(self.tmp / "switch.json")})
        env.start()
        self.addCleanup(env.stop)

    def req(self, method, body=None, path="/bark-panes", **over):
        h = {"Host": self.host, "Origin": "http://" + self.host, "X-Board-Token": T.srv.csrf(T.KEY),
             "Content-Type": "application/json", **over}
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out

    def test_desktop_independent_and_validated(self):
        path = "/desktop-panes"
        for bad in ({"pane": "../x", "on": True}, {"pane": PID, "on": True, "extra": 1}):
            self.assertEqual(self.req("POST", bad, path)[0], 400)
        off = Path(os.environ["TOWER_DESKTOP_PANES"])
        off.write_text(json.dumps({PID: True}))   # 默认关时代存下的「已开」：默认开以后等于没改过
        self.assertEqual(json.loads(self.req("GET", path=path)[1]), {"muted": []})
        self.assertEqual(json.loads(self.req("POST", {"pane": PID, "on": False}, path)[1]), {"muted": [PID]})
        self.assertEqual(json.loads(off.read_text()), {PID: False})
        self.assertEqual(json.loads(self.req("GET", path=path)[1]), {"muted": [PID]})
        self.assertEqual(json.loads(self.req("GET")[1]), {"panes": []})
        self.assertEqual(json.loads(self.req("POST", {"pane": PID, "on": True}, path)[1]), {"muted": []})

    def test_toggle_roundtrip_and_guards(self):
        self.assertEqual(self.req("POST", {"pane": PID, "on": True}, Origin="http://evil")[0], 403)
        self.assertEqual(self.req("POST", {"pane": PID, "on": True}, **{"X-Board-Token": "x"})[0], 403)
        self.assertEqual(self.req("POST", {"pane": PID, "on": True}, Host="evil.local")[0], 404)
        for bad in ({"pane": "../x", "on": True}, {"pane": PID, "on": "yes"}, {"pane": PID}, {"pane": PID, "on": True, "x": 1}):
            self.assertEqual(self.req("POST", bad)[0], 400)
        self.assertEqual(json.loads(self.req("POST", {"pane": PID, "on": True})[1]), {"panes": [PID]})
        self.assertEqual(json.loads(self.req("GET")[1]), {"panes": [PID]})
        self.assertEqual(json.loads(Path(os.environ["TOWER_BARK_PANES"]).read_text()), {PID: True})
        self.assertEqual(json.loads(self.req("POST", {"pane": PID, "on": False})[1]), {"panes": []})
        self.assertEqual(json.loads(Path(os.environ["TOWER_BARK_PANES"]).read_text()), {})


    def test_kind_switch_roundtrip_and_guards(self):
        path = "/bark-switch"
        self.assertEqual(json.loads(self.req("GET", path=path)[1]), {"off": []})
        good = {"kind": "tunnel", "on": False}
        for bad in (None, [], {}, {"kind": "tunnel"}, {"kind": "tunnel", "on": 1}, {"kind": "别的", "on": False},
                    {"kind": ["tunnel"], "on": False}, {**good, "x": 1}):
            self.assertEqual(self.req("POST", bad, path)[0], 400, bad)
        self.assertEqual(self.req("POST", good, path, **{"X-Board-Token": "x"})[0], 403)
        self.assertEqual(self.req("POST", good, path, Origin="http://evil")[0], 403)
        self.assertEqual(json.loads(self.req("POST", good, path)[1]), {"off": ["tunnel"]})
        self.assertEqual(json.loads(self.req("GET", path=path)[1]), {"off": ["tunnel"]})

    def test_session_switch_kept_but_reported_covered(self):
        store.set_pane(PID, True)
        self.assertEqual(json.loads(self.req("GET")[1]), {"panes": [PID]})
        for kind in ("chat", switch.ALL):
            switch.set_on(kind, False)
            self.assertEqual(json.loads(self.req("GET")[1]), {"panes": [PID], "off": True})
            self.assertEqual(json.loads(self.req("GET", path="/desktop-panes")[1]), {"muted": []})
            switch.set_on(kind, True)
        self.assertEqual(json.loads(self.req("GET")[1]), {"panes": [PID]})


class Runtime(T.Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"TOWER_BARK_PANES": str(self.tmp / "bark.json"), "TOWER_CLAUDE_PROJECTS": str(self.tmp / "proj"),
                                           "TOWER_BOARD_STATUS_DIR": str(self.tmp / "status"),
                                           "TOWER_BARK_NOTIFIED": str(self.tmp / "bark-notified.json"),
                                           "TOWER_BARK_SWITCH": str(self.tmp / "switch.json")})
        env.start()
        self.addCleanup(env.stop)
        (self.tmp / "status").mkdir(exist_ok=True)
        (self.tmp / "proj" / "p").mkdir(parents=True)
        self.tp = self.tmp / "proj" / "p" / "sid1.jsonl"
        self.tp.write_text(line("user", "hi", "u0") + line("assistant", "**旧**回复", "a0"))
        os.environ["TOWER_DESKTOP_PANES"] = str(self.tmp / "desktop.json")
        self.pane = {"id": PID, "name": "#7 测试", "sid": "sid1", "agent": "claude"}
        bark._STATE.clear(); ev.reset_memory()
        store._MEM.update(path=None, data=None)
        store.set_pane(PID, True)
        store.set_pane(PID, False, 'desktop')   # 桌面默认开：测手机这一路时先关掉，别真弹到本机
        self.n = mock.Mock()

    def state(self, waiting):
        """本轮结构化状态：等用户，正文里也带着同一条 AWAITING（两条判据一致才算真待拍）。"""
        (self.tmp / "status" / "sid1.json").write_text(json.dumps(
            {"state": "等用户", "awaiting": waiting, "awaiting_at": "2026-10-17T10:00:00"}, ensure_ascii=False),
            encoding="utf-8")

    def await_round(self, waiting, key):
        """收尾一轮并声明在等用户：状态文件 + 末条正文同步。"""
        self.state(waiting)
        self.add(line("assistant", f"AWAITING:\n1. {waiting}", key))

    def tick(self, now):
        bark.tick(now=now, notify=self.n, panes={PID: self.pane})

    def add(self, *lines):
        with self.tp.open("a") as f:
            f.write("".join(lines))

    def test_channel_matrix_claims_once(self):
        os.environ['TOWER_NOTIFY_INBOX'] = str(self.tmp / 'inbox.json')
        for phone, desktop in ((True, False), (False, True), (True, True)):
            with self.subTest(phone=phone, desktop=desktop), mock.patch.object(bark.desktop, 'notify') as send, \
                    mock.patch.object(ev, 'claim', return_value=True) as claim:
                store.set_pane(PID, phone)
                store.set_pane(PID, desktop, 'desktop')
                bark._STATE.clear()
                self.n.reset_mock()
                self.tick(1000)
                self.await_round('确认选择', f'{phone}-{desktop}')
                self.tick(1100)
                claim.assert_called_once()
                self.assertEqual((self.n.call_count, send.call_count), (int(phone), int(desktop)))
                self.assertEqual((self.tmp / 'inbox.json').exists(), desktop)

    def test_kind_off_skips_phone_keeps_desktop_and_never_replays(self):
        os.environ['TOWER_NOTIFY_INBOX'] = str(self.tmp / 'inbox.json')
        import tg_bark
        store.set_pane(PID, True, 'desktop')
        with mock.patch.dict(os.environ, BARK_KEY='k'), mock.patch.object(tg_bark, '_urlopen') as phone, \
                mock.patch.object(bark.desktop, 'notify') as desktop:
            tick = lambda now: bark.tick(now=now, panes={PID: self.pane})  # noqa: E731  走真的发送器，只拦住联网那一下
            tick(1000)
            for step, (kind, on) in enumerate((('chat', False), (switch.ALL, False), ('chat', True)), 1):
                switch.set_on(kind, on)
                self.await_round(f'第 {step} 件事', f'k{step}')
                tick(1000 + step * 100)
                self.assertEqual((phone.call_count, desktop.call_count), (0, step))   # 手机不推，桌面照常
            switch.set_on(switch.ALL, True)
            tick(1400), tick(1500)
            self.assertEqual(phone.call_count, 0)   # 关着期间的事不补推
            self.await_round('打开以后的事', 'k9')
            tick(1600)
            self.assertEqual((phone.call_count, desktop.call_count), (1, 4))

    def test_desktop_on_by_default_except_steward(self):
        os.environ['TOWER_NOTIFY_INBOX'] = str(self.tmp / 'inbox.json')
        store.set_pane(PID, False)
        store.set_pane(PID, True, 'desktop')
        for hub, sent in (('aside', 0), ('work', 1)):   # 管家后台会话列表里看不见，不打扰
            with self.subTest(hub=hub), mock.patch.object(bark.desktop, 'notify') as send:
                self.pane['hub'] = hub
                self.tick(1000)
                self.await_round('确认选择', hub)
                self.tick(1100)
                self.assertEqual(send.call_count, sent)
        self.n.assert_not_called()

    def test_failed_discovery_keeps_baseline(self):
        self.tick(1000)
        bark.tick(now=1010, notify=self.n, panes={})
        self.await_round('你拍 A/B', 'a1')
        self.tick(1100)
        self.n.assert_called_once()   # 一次没取到会话不算关掉，刚停下的那轮照推

    def test_failed_push_is_retried_after_cooldown(self):
        """常驻台那条旧链：手机没发出去，冷却后补推同一条；用户已开新一轮就不补推旧事。"""
        self.n.return_value = False
        self.tick(1000)
        self.await_round("甲", "a1"); self.tick(1100)
        self.n.return_value = True
        self.tick(1110)
        self.assertEqual(self.n.call_count, 1)
        self.tick(1131); self.tick(1200)
        self.assertEqual(self.n.call_count, 2)
        self.n.return_value = False
        self.await_round("乙", "a2"); self.tick(1300)
        self.add(line("user", "知道了", "u3")); self.tick(1400); self.tick(1500)
        self.assertEqual(self.n.call_count, 3)

    def test_unsent_push_is_retried_after_restart(self):
        self.n.return_value = False
        self.tick(1000)
        self.await_round("甲", "a1"); self.tick(1100)
        bark._STATE.clear(); ev.reset_memory()  # 看板重启
        self.n.return_value = True
        self.tick(1200); self.tick(1300); self.tick(1400)
        self.assertEqual(self.n.call_count, 2)

    def test_restart_does_not_replay_history(self):
        self.tick(1000); self.tick(1100)
        self.n.assert_not_called()

    def test_pushes_only_reply_that_waits_for_user(self):
        self.tick(1000)
        self.add(line("user", "用户话", "u1"), line("assistant", [{"type": "text", "text": "中途说明"}, {"type": "tool_use", "id": "t", "name": "Bash", "input": {}}], "a1"))
        self.tick(1100)
        self.n.assert_not_called()   # 用户话、带工具调用的中途消息都不推
        self.add(line("user", [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}], "u2"), line("assistant", "## 完成\n**好了** `x`", "a2"))
        self.tick(1200)
        self.n.assert_not_called()   # 收尾了但没在等人、没有完成标记 -> 不打扰
        self.state("你拍 A/B")
        self.add(line("assistant", "AWAITING:\n1. 你拍 A/B", "a3"))
        self.tick(1300)
        self.assertEqual(self.n.call_args[0][0], "#7 测试")
        self.assertIn("你拍 A/B", self.n.call_args[0][1])
        self.tick(1400)
        self.assertEqual(self.n.call_count, 1)   # 同一件不重复推

    def test_cooldown_coalesces_to_latest(self):
        self.tick(1000)
        self.await_round("甲", "a1"); self.tick(1100)
        self.assertEqual(self.n.call_count, 1)
        self.await_round("乙", "a2"); self.tick(1110)
        self.await_round("丙", "a3"); self.tick(1120)
        self.assertEqual(self.n.call_count, 1)   # 冷却期内攒着，只留最新
        self.tick(1131)
        self.assertEqual(len(self.n.call_args_list), 2)
        self.assertIn("丙", self.n.call_args_list[1].args[1])   # 攒到的最新那条

    def test_disabled_pane_reads_nothing_and_reenable_rebaselines(self):
        store.set_pane(PID, False)
        with mock.patch.object(ev.tr, "transcript_path") as tp:
            self.tick(1000)
            tp.assert_not_called()
        store.set_pane(PID, True)
        self.await_round("你拍 A/B", "a1")
        self.tick(1100)
        self.await_round("你拍 C/D", "a2")
        self.tick(1200)
        self.n.assert_called_once()   # 重开以当前末条为基线，之后的新待拍照样推

    def test_unchanged_transcript_parsed_once(self):
        self.tick(1000)
        with mock.patch.object(ev, "last_turn") as lr:
            self.tick(1010); self.tick(1020)
            lr.assert_not_called()


class Ui(T.Base):
    def test_button_and_inject(self):
        b = mirror_ui_bark.button()
        self.assertIn("bark-btn", b); self.assertIn('aria-label="通知"', b)
        for label in ('手机 Bark', '电脑桌面', '/desktop-panes', '/bark-panes'):
            self.assertIn(label, mirror_ui_bark.JS)
        out = mirror_ui_bark.inject("<html><head></head><body></body></html>", "tok")
        self.assertIn("bark-runtime", out)
        self.assertEqual(mirror_ui_bark.inject(out, "tok"), out)
        self.assertEqual(mirror_ui_bark.inject(b"\xff", "t"), b"\xff")


class StartThread(unittest.TestCase):
    """镜像启动时会调 start()；这里在**全新模块实例**里跑，守「启动即崩」的回归。

    为什么不能直接用模块级 bark：import 过一次后 _THREAD 已被赋值，即使源码少了初始化行，
    读取也不报错，空洞就漏了。所以每次按文件重新 exec 一个干净命名空间再测。"""

    def _fresh(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("_bark_fresh_start", bark.__file__)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)   # 干净命名空间：没有上一轮 start() 留下的 _THREAD
        return m

    def test_start_builds_and_reuses_one_thread(self):
        m = self._fresh()
        made = []

        class FakeThread:
            def __init__(self, **kw):
                self.kw = kw
                self.started = 0
                made.append(self)

            def is_alive(self):
                return True

            def start(self):
                self.started += 1

        class FakeThreading:
            Thread = FakeThread

        m.threading = FakeThreading          # 不起真实后台线程，防真推送
        first = m.start()
        self.assertIsInstance(first, FakeThread)   # 线程真被构造出来（不是返回 None）
        self.assertEqual(len(made), 1)             # 只构造一次
        self.assertEqual(first.started, 1)         # 只 start 一次
        self.assertIs(m._THREAD, first)            # 模块变量指向同一实例
        self.assertIs(m.start(), first)            # 二次调用返回同一对象
        self.assertEqual(len(made), 1)             # 二次没再构造
        self.assertEqual(first.started, 1)         # 二次没再 start
        self.assertTrue(first.kw.get("daemon"))    # 不能拦住退出
