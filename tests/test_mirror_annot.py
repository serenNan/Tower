"""讲解页批注：存储读写与状态流转（mirror_annot_store）、CLI annot.py 的 list/done、POST /annot 与 GET /annot 的 Host/Origin/CSRF/路径穿越/字段校验、
纯函数（定位、消息格式与 120 字截断，node 直接跑 JS 源码）。"""
import contextlib, http.client, io, json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from tests import test_mirror_server as T
import annot
import tower_plugins.docs.mirror_annot_pure as pure
import tower_plugins.docs.mirror_annot_store as st


class AnnotEnv(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name) / "annot"
        p = mock.patch.dict(os.environ, {"TOWER_ANNOT_DIR": str(self.dir)})
        p.start()
        self.addCleanup(p.stop)


def add(name="#8 x.html", text="原文甲", note="改成乙"):
    return st.apply(name, "add", {"text": text, "note": note, "pos": 3})


class TestStore(AnnotEnv):
    def test_add_persists_with_incrementing_ids(self):
        add()
        items = add(text="第二段")
        self.assertEqual([(x["id"], x["state"]) for x in items], [(1, "draft"), (2, "draft")])
        self.assertEqual(st.load("#8 x.html"), items)
        self.assertEqual(json.loads((self.dir / "#8_x.html.json").read_text())[0]["note"], "改成乙")

    def test_flow_draft_sent_done_reopen(self):
        add(); add()
        st.apply("#8 x.html", "send", {"ids": [1, 2]})
        self.assertEqual({x["state"] for x in st.load("#8 x.html")}, {"sent"})
        st.apply("#8 x.html", "done", {"ids": [1]})
        self.assertEqual([x["state"] for x in st.load("#8 x.html")], ["done", "sent"])
        st.apply("#8 x.html", "reopen", {"id": 1})
        self.assertEqual(st.load("#8 x.html")[0]["state"], "sent")
        st.apply("#8 x.html", "done", {"ids": "all"})  # all = 所有已交给的
        self.assertEqual({x["state"] for x in st.load("#8 x.html")}, {"done"})

    def test_only_draft_editable_deletable(self):
        add()
        st.apply("#8 x.html", "edit", {"id": 1, "note": "新意见"})
        self.assertEqual(st.load("#8 x.html")[0]["note"], "新意见")
        st.apply("#8 x.html", "send", {"ids": [1]})
        for op, a in (("edit", {"id": 1, "note": "x"}), ("del", {"id": 1}), ("send", {"ids": [1]}), ("reopen", {"id": 2})):
            with self.assertRaises(ValueError, msg=op):
                st.apply("#8 x.html", op, a)
        self.assertEqual(len(st.load("#8 x.html")), 1)

    def test_delete_draft_and_ids_not_reused(self):
        add(); add()
        st.apply("#8 x.html", "del", {"id": 2})
        self.assertEqual(add()[-1]["id"], 2)  # 最大号+1，删掉末尾的号可再用；中间号不会重号
        add()
        st.apply("#8 x.html", "del", {"id": 1})
        self.assertEqual(add()[-1]["id"], 4)

    def test_failed_batch_changes_nothing(self):
        add()
        with self.assertRaises(ValueError):
            st.apply("#8 x.html", "send", {"ids": [1, 9]})
        self.assertEqual(st.load("#8 x.html")[0]["state"], "draft")

    def test_bad_file_and_safe_key(self):
        self.dir.mkdir(parents=True)
        (self.dir / "a.html.json").write_text("{bad")
        self.assertEqual(st.load("a.html"), [])
        self.assertEqual(st.safe_key("../../etc/a b.html"), "a_b.html")
        self.assertEqual(st.safe_key("/x/y/#7 方案.html"), "#7_方案.html")
        self.assertEqual(st.safe_key(".."), "_")


class TestCli(AnnotEnv):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = annot.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_list_and_done_by_path_or_name(self):
        add(); add(text="第二段", note="删掉")
        st.apply("#8 x.html", "send", {"ids": [1, 2]})
        code, out, _ = self.run_cli("list", "/Users/x/handoff/#8 x.html")  # 给路径也认
        self.assertEqual(code, 0)
        self.assertIn("1\t已交给\t批注\t「原文甲」\t改成乙", out)
        self.assertEqual(self.run_cli("done", "#8 x.html", "1")[0], 0)
        self.assertEqual([x["state"] for x in st.load("#8 x.html")], ["done", "sent"])
        self.assertEqual(self.run_cli("done", "/a/b/#8 x.html", "all")[0], 0)
        self.assertEqual({x["state"] for x in st.load("#8 x.html")}, {"done"})

    def test_done_errors(self):
        add()
        self.assertEqual(self.run_cli("done", "#8 x.html", "7")[0], 1)
        self.assertEqual(self.run_cli("done", "#8 x.html", "abc")[0], 1)
        self.assertEqual(self.run_cli("done", "#8 x.html")[0], 2)
        self.assertEqual(self.run_cli("nope", "x")[0], 2)


class TestApi(AnnotEnv, T.Base):
    def setUp(self):
        AnnotEnv.setUp(self)
        T.Base.setUp(self)
        self.key = "tower/" + quote("#8 x.html")  # locate 收的是已 unquote 的相对路径
        self.key = "tower/#8 x.html"

    def post(self, body, token="ok", origin="ok", host=None):
        c = http.client.HTTPConnection(self.host, timeout=5)
        h = {"Content-Type": "application/json", "Origin": "http://" + self.host if origin == "ok" else origin}
        if host:
            h["Host"] = host
        if token:
            h["X-Board-Token"] = T.srv.csrf(T.KEY) if token == "ok" else token
        c.request("POST", "/annot", body=body if isinstance(body, str) else json.dumps(body), headers=h)
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out

    def op(self, op, **kw):
        return self.post({"doc": self.key, "op": op, **kw})

    def test_add_get_and_flow(self):
        code, body = self.op("add", text="原文甲", note="改", pos=2)
        self.assertEqual((code, json.loads(body)["items"][0]["state"]), (200, "draft"))
        self.assertEqual(st.load("#8 x.html")[0]["text"], "原文甲")
        code, body, _ = self.req("GET", "/annot?doc=" + quote(self.key))
        self.assertEqual((code, len(json.loads(body)["items"])), (200, 1))
        self.assertEqual(json.loads(self.op("send", ids=[1])[1])["items"][0]["state"], "sent")
        self.assertEqual(json.loads(self.op("done", ids=[1])[1])["items"][0]["state"], "done")
        self.assertEqual(json.loads(self.op("reopen", id=1)[1])["items"][0]["state"], "sent")
        self.assertEqual(self.op("del", id=1)[0], 409)  # 已交给的不能删

    def test_csrf_origin_host(self):
        for kw in ({"token": None}, {"token": "bad"}):
            self.assertEqual(self.post({"doc": self.key, "op": "done", "ids": "all"}, **kw)[0], 403, kw)
        self.assertEqual(self.post({"doc": self.key, "op": "done", "ids": "all"}, origin="http://evil.com")[0], 403)
        self.assertEqual(self.post({"doc": self.key, "op": "done", "ids": "all"}, host="evil.com")[0], 404)
        self.assertEqual(st.load("#8 x.html"), [])

    def test_path_traversal_and_unknown_doc(self):
        for k in ("tower/../secret.html", "tower/link.html", "tower/.hidden.html", "nope/a.html", "../x", "tower", "tower/a.md"):
            self.assertIn(self.post({"doc": k, "op": "add", "text": "a", "note": "b"})[0], (404,), str(k))
        self.assertEqual(self.req("GET", "/annot?doc=" + quote("tower/../secret.html"))[0], 404)
        self.assertFalse(self.dir.exists())

    def test_field_validation(self):
        big = "字" * (st.MAX_NOTE + 1)
        bad = [dict(op="add", text="a"), dict(op="add", text="a", note="b", x=1), dict(op="add", text="", note="b"), dict(op="add", text=" ", note="b"),
               dict(op="add", text="a" * (st.MAX_TEXT + 1), note="b"), dict(op="add", text="a", note=big), dict(op="add", text="a", note="b", pos=-1),
               dict(op="add", text="a", note="b", pos=True), dict(op="add", text=1, note="b"), dict(op="edit", id="1", note="b"),
               dict(op="done", ids="1"), dict(op="done", ids=[]), dict(op="done", ids=[True]), dict(op="send", ids="all"), dict(op="del", id=0),
               dict(op="drop"), dict(op="done", ids=list(range(1, st.MAX_ITEMS + 2)))]
        for b in bad:
            self.assertEqual(self.op(**b)[0], 400, b)
        for raw in ("[]", "not json", '{"doc": 1, "op": "add"}', "x" * 17000):
            self.assertEqual(self.post(raw)[0], 400, raw[:20])
        self.assertEqual(st.load("#8 x.html"), [])


@unittest.skipUnless(shutil.which("node"), "没装 node")
class TestPure(unittest.TestCase):
    def run_js(self, expr):
        r = subprocess.run(["node", "-e", pure.JS + f"console.log(JSON.stringify({expr}))"], capture_output=True, text=True, timeout=20)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    def test_find_ignores_whitespace_across_pieces(self):
        pcs = json.dumps(["标题\n", "  正文 第一\n句。", "尾巴"])
        self.assertEqual(self.run_js(f'anFind(anIndex({pcs}),"正文第一 句",0)'), {"si": 1, "so": 2, "ei": 1, "eo": 9})
        self.assertEqual(self.run_js(f'anFind(anIndex({pcs}),"标题 正文",0)'), {"si": 0, "so": 0, "ei": 1, "eo": 4})
        self.assertIsNone(self.run_js(f'anFind(anIndex({pcs}),"不存在",0)'))

    def test_find_repeated_text_picks_nearest_pos(self):
        pcs = json.dumps(["甲乙丙", "甲乙丁", "甲乙戊"])
        self.assertEqual(self.run_js(f'anFind(anIndex({pcs}),"甲乙",0).si'), 0)
        self.assertEqual(self.run_js(f'anFind(anIndex({pcs}),"甲乙",4).si'), 1)
        self.assertEqual(self.run_js(f'anFind(anIndex({pcs}),"甲乙",99).si'), 2)

    def test_message_format_and_truncation(self):
        items = [{"id": 1, "text": "短原文", "note": "改成 B"}, {"id": 3, "text": "长" * 130, "note": "第一行\n第二行"}]
        m = self.run_js(f'anMsg("#7 方案.html",{json.dumps(items, ensure_ascii=False)},"/x/annot.py")')
        self.assertTrue(m.startswith("【讲解页批注】#7 方案.html（共 2 条）\n1. 原文：「短原文」\n   意见：改成 B\n3. 原文：「" + "长" * 120 + "…」\n   意见：第一行\n   第二行\n"), m)
        self.assertTrue(m.endswith("请按批注修改讲解页/方案，改完出新版，并跑 `python3 /x/annot.py done \"#7 方案.html\" <改了的编号>` 标完成（编号就是上面的序号，全改完可写 all）。"))
        self.assertNotIn("长" * 121, m)

    def test_exactly_120_not_truncated(self):
        self.assertEqual(self.run_js('anClip("a".repeat(120),120).length'), 120)
        self.assertEqual(self.run_js('anClip("a  b\\nc",120)'), "a b c")


if __name__ == "__main__":
    unittest.main()
