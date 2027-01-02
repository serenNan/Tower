"""会话置顶：存取与清理（mirror_pins）、排序（mirror_list.arrange/side）、POST /pins 的 Host/Origin/CSRF/body/pane 校验、页面入口。"""
import http.client, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_server as T
import tower_app.features.web.home.mirror_list as mirror_list
import tower_app.features.web.home.mirror_pins as mirror_pins

mk = lambda i, s="空闲": {"id": i, "name": "会话" + i, "status": s, "color": "#000", "sid": "s" + i}
G = [("甲", [mk("w1:p1"), mk("w1:p2", "在跑"), mk("w1:p3", "等确认")]), ("乙", [mk("w1:p4")])]


class PinEnv(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = Path(t.name) / "pins.json"
        p = mock.patch.dict(os.environ, {"TOWER_MIRROR_PINS": str(self.f)})
        p.start()
        self.addCleanup(p.stop)


class TestStore(PinEnv):
    def test_persist_order_unpin_and_prune(self):
        live = {"w1:p1", "w1:p2", "w1:p3"}
        self.assertEqual(mirror_pins.load(), [])
        mirror_pins.update("w1:p2", True, live)
        mirror_pins.update("w1:p1", True, live)
        self.assertEqual(json.loads(self.f.read_text()), ["w1:p2", "w1:p1"])  # 落盘，按置顶先后
        mirror_pins.update("w1:p2", True, live)  # 重复置顶不产生两份
        self.assertEqual(mirror_pins.load(), ["w1:p1", "w1:p2"])
        mirror_pins.update("w1:p1", False, live)
        self.assertEqual(mirror_pins.load(), ["w1:p2"])
        self.assertEqual(mirror_pins.update("w1:p3", True, {"w1:p3"}), ["w1:p3"])  # w1:p2 已不在世，写入时清掉

    def test_bad_file_is_empty(self):
        self.f.write_text("{not json")
        self.assertEqual(mirror_pins.load(), [])
        self.f.write_text('{"a": 1}')
        self.assertEqual(mirror_pins.load(), [])


class TestOrder(unittest.TestCase):
    def test_pinned_group_first_then_priority(self):
        out = mirror_list.arrange(G, ["w1:p4", "w1:p2"])
        self.assertEqual([(s, [p["id"] for p in ps]) for s, ps in out], [("置顶", ["w1:p4", "w1:p2"]), ("全部会话", ["w1:p3", "w1:p1"])])

    def test_missing_pane_ignored_and_no_pins_unchanged(self):
        self.assertEqual(mirror_list.arrange(G, ["w9:p9"]), mirror_list.arrange(G))
        self.assertEqual(mirror_list.arrange(G)[0][0], "")

    def test_all_sessions_sorted_by_number_then_unnumbered(self):
        mk2 = lambda n, s="空闲", mt=0: {"id": "w1:p" + n.replace("#", "").replace(" ", "")[:3] + str(mt), "name": n, "status": s, "color": "#000", "mt": mt}
        g = [("甲", [mk2("#10 十", mt=1), mk2("总管", "在跑", 5), mk2("#9 九"), mk2("部署台", "等确认", 1), mk2("#2 二", "在跑"), mk2("日报审核台", "空闲", 9)])]
        names = [p["name"] for p in mirror_list.arrange(g)[0][1]]
        self.assertEqual(names, ["#2 二", "#9 九", "#10 十", "部署台", "总管", "日报审核台"])  # #10 在 #9 后（数值）；无编号的在后，按 RANK 再最近动静

    def test_pinned_keep_stored_order_not_number(self):
        g = [("甲", [{**mk("w1:p1"), "name": "#1 a"}, {**mk("w1:p2"), "name": "#2 b"}])]
        self.assertEqual([p["id"] for p in mirror_list.arrange(g, ["w1:p2", "w1:p1"])[0][1]], ["w1:p2", "w1:p1"])

    def test_side_html_has_pin_buttons(self):
        h = mirror_list.side(G, None, ["w1:p1"])
        self.assertIn("<h3>置顶</h3>", h)
        self.assertIn('data-pin="w1:p1" data-on="0"', h)  # 已置顶的按钮是「取消置顶」
        self.assertIn('data-pin="w1:p4" data-on="1"', h)
        self.assertEqual(h.count('class="pin"'), 4)


class TestPost(PinEnv, T.Base):
    def setUp(self):
        super().setUp()
        T.Base.setUp(self)
        for q in (mock.patch.object(T.srv.sess, "sessions", return_value=G),):
            q.start()
            self.addCleanup(q.stop)

    def post(self, body, token="ok", origin="ok", host=None, path="/pins"):
        c = http.client.HTTPConnection(self.host, timeout=5)
        h = {"Content-Type": "application/json", "Origin": "http://" + self.host if origin == "ok" else origin}
        if host:
            h["Host"] = host
        if token:
            h["X-Board-Token"] = T.srv.csrf(T.KEY) if token == "ok" else token
        c.request("POST", path, body=body, headers=h)
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out

    def test_pin_then_unpin_persists_and_returns_list(self):
        code, body = self.post('{"pane": "w1:p4", "on": true}')
        d = json.loads(body)
        self.assertEqual((code, d["pins"], mirror_pins.load()), (200, ["w1:p4"], ["w1:p4"]))
        self.assertIn("<h3>置顶</h3>", d["side"])
        self.assertEqual(json.loads(self.post('{"pane": "w1:p4", "on": false}')[1])["pins"], [])
        self.assertEqual(mirror_pins.load(), [])

    def test_reorder_ok_and_persists(self):
        for i in ("w1:p1", "w1:p2", "w1:p4"):
            self.post('{"pane": "%s", "on": true}' % i)
        code, body = self.post('{"order": ["w1:p4", "w1:p1", "w1:p2"]}', path="/pins/order")
        self.assertEqual((code, json.loads(body)["pins"], mirror_pins.load()), (200, ["w1:p4", "w1:p1", "w1:p2"], ["w1:p4", "w1:p1", "w1:p2"]))
        self.post('{"pane": "w1:p1", "on": false}')  # 取消置顶：从顺序里移除
        self.assertEqual(mirror_pins.load(), ["w1:p4", "w1:p2"])
        self.post('{"pane": "w1:p1", "on": true}')  # 新置顶排最后
        self.assertEqual(mirror_pins.load(), ["w1:p4", "w1:p2", "w1:p1"])

    def test_reorder_rejects_add_remove_dup_and_bad_body(self):
        for i in ("w1:p1", "w1:p2"):
            self.post('{"pane": "%s", "on": true}' % i)
        for bad, code in (('{"order": ["w1:p1", "w1:p2", "w1:p3"]}', 409), ('{"order": ["w1:p2", "w1:p3"]}', 409), ('{"order": ["w1:p1"]}', 409),
                          ('{"order": ["w1:p1", "w1:p1"]}', 409), ('{"order": []}', 409), ('{"order": ["../x"]}', 400), ('{"order": "w1:p1"}', 400),
                          ('{"order": ["w1:p1", "w1:p2"], "x": 1}', 400), ("not json", 400)):
            self.assertEqual(self.post(bad, path="/pins/order")[0], code, bad)
        self.assertEqual(mirror_pins.load(), ["w1:p1", "w1:p2"])

    def test_reorder_guards(self):
        self.post('{"pane": "w1:p1", "on": true}')
        self.post('{"pane": "w1:p2", "on": true}')
        ok = '{"order": ["w1:p2", "w1:p1"]}'
        self.assertEqual(self.post(ok, token=None, path="/pins/order")[0], 403)
        self.assertEqual(self.post(ok, token="wrong", path="/pins/order")[0], 403)
        self.assertEqual(self.post(ok, origin="http://evil.example", path="/pins/order")[0], 403)
        self.assertEqual(self.post(ok, host="evil.example", path="/pins/order")[0], 404)
        self.assertEqual(mirror_pins.load(), ["w1:p1", "w1:p2"])

    def test_validation(self):
        for bad in ('{"pane": "w1:p4"}', '{"pane": "w1:p4", "on": "yes"}', '{"pane": "w1:p4", "on": true, "x": 1}', '{"pane": 4, "on": true}',
                    '{"pane": "../x", "on": true}', "[]", "not json"):
            self.assertEqual(self.post(bad)[0], 400, bad)
        self.assertEqual(self.post('{"pane": "w9:p9", "on": true}')[0], 404)  # 只限已存在的 pane
        self.assertEqual(mirror_pins.load(), [])

    def test_guards(self):
        ok = '{"pane": "w1:p4", "on": true}'
        self.assertEqual(self.post(ok, token=None)[0], 403)
        self.assertEqual(self.post(ok, token="wrong")[0], 403)
        self.assertEqual(self.post(ok, origin="http://evil.example")[0], 403)
        self.assertEqual(self.post(ok, host="evil.example")[0], 404)
        self.assertEqual(mirror_pins.load(), [])

    def test_pages_have_entry_points(self):
        self.post('{"pane": "w1:p1", "on": true}')
        code, body, r = self.req("GET", "/s")
        self.assertIn('data-tok="%s"' % T.srv.csrf(T.KEY), body)  # 列表页带 CSRF token，置顶按钮用它
        self.assertIn("<h3>置顶</h3>", body)
        self.assertIn("connect-src 'self'", r.getheader("Content-Security-Policy"))

    def test_token_changes_when_pins_change(self):
        import tower_app.features.web.core.mirror_wait as mirror_wait
        a = mirror_wait.statuses(T.srv.sess.sessions, ttl=0)
        self.post('{"pane": "w1:p1", "on": true}')
        self.assertNotEqual(a, mirror_wait.statuses(T.srv.sess.sessions, ttl=0))  # 别的设备置顶，这边的长轮询要被唤醒


if __name__ == "__main__":
    unittest.main()
