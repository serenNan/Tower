"""docs 子目录直开单测：/docs/r?doc=<栏目>/<子目录>/x.html 时把该讲解页挂到 direct 上，只在 /docs/r 与 /docs/m?full=1 出现，
不污染 /docs 列表池；非法/越界/非讲解页一律 None。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import shutil
import subprocess

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.core.mirror_docs as docs  # noqa: E402
import tower_plugins.docs.mirror_docs_view as view  # noqa: E402


class TestDirectDoc(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.h = self.d / "repo" / ".local" / "handoff"
        self.h.mkdir(parents=True)
        p = mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.h)}),
                                         "TOWER_DOCS_SEEN": str(self.d / "seen.json"),
                                         "TOWER_TASKS_FILE": str(self.d / "tasks.json")})
        p.start()
        self.addCleanup(p.stop)
        ps = mock.patch.object(view.sess, "sessions", return_value=[])  # 不碰真 herdr，也不往共享会话快照里写脏数据
        ps.start()
        self.addCleanup(ps.stop)
        self.sub = self.h / "健康跟练"
        self.sub.mkdir()
        f = self.sub / "跟练计划.html"
        f.write_text('<meta name="description" content="三组动作">')
        os.utime(f, (time.time() - 60, time.time() - 60))
        self.key = "tower/健康跟练/跟练计划.html"
        (self.h / "普通.md").write_text("# 普通笔记\n没标记\n")

    def dd(self, path="/docs/r", doc=None, full=False):
        body = view.get(path, "csrf", full, doc)[0]
        if path == "/docs/m":
            return json.loads(body)
        start = body.index('id="dd">') + len('id="dd">')
        return json.loads(body[start:body.index("</script>", start)])

    def test_direct_found_and_not_in_zone(self):
        d = self.dd(doc=self.key)
        self.assertEqual((d["direct"]["key"], d["direct"]["url"], d["direct"]["title"]),
                         (self.key, "/f/tower/" + quote("健康跟练/跟练计划.html"), "跟练计划"))
        self.assertEqual(d["direct"]["desc"], "三组动作")
        zone = view.zone_data()
        self.assertNotIn("direct", zone)
        self.assertEqual([f["key"] for c in zone["cab"] for f in c["files"]], [])  # 指定文件专区不受影响

    def test_direct_only_for_full_paths(self):
        self.assertIn("direct", self.dd("/docs/r", self.key))
        self.assertIn("direct", self.dd("/docs/m", self.key, full=True))
        zone = json.loads(view.get("/docs/m", "csrf")[0])
        self.assertNotIn("direct", zone)

    def test_illegal_docs_are_none(self):
        (self.h / "图.png").write_bytes(b"png")
        (self.h / "_内部.md").write_text("# 内部\n")
        for doc in ("tower/../secret.txt", "tower/图.png", "tower/_内部.md", "tower/不存在.html", "tower", "健康跟练/跟练计划.html", "pinned/x.html"):
            with self.subTest(doc=doc):
                self.assertIsNone(self.dd(doc=doc)["direct"])
                self.assertIsNone(view._direct_doc(doc, {}))

    def test_unmarked_markdown_opens_but_is_never_listed(self):
        d = self.dd(doc="tower/普通.md")
        self.assertEqual((d["direct"]["key"], d["direct"]["url"], d["direct"]["title"]), ("tower/普通.md", "/f/tower/" + quote("普通.md"), "普通"))
        self.assertNotIn("普通.md", json.dumps({k: v for k, v in d.items() if k != "direct"}, ensure_ascii=False))
        self.assertNotIn("普通.md", json.dumps(view.zone_data(), ensure_ascii=False))

    def test_unread_flag(self):
        self.assertTrue(view._direct_doc(self.key, {}).get("unread"))
        self.assertFalse(view._direct_doc(self.key, {self.key: time.time() + 3600}).get("unread"))


class TestRoutePassesDoc(unittest.TestCase):
    """_g_docs 读出 ?doc= 并传给 docs_view.get（前端回到页面刷新时靠它把 direct 刷回来）。"""

    def test_doc_and_full_forwarded(self):
        from types import SimpleNamespace
        from unittest import mock
        import tower_plugins.docs.web as docs_web
        h = SimpleNamespace(path="/docs/m?full=1&doc=tower%2F%E5%81%A5%E5%BA%B7%E8%B7%9F%E7%BB%83%2Fa.html", reply=mock.Mock())
        with mock.patch.object(docs_web.docs_view, "get", return_value=("{}", "application/json")) as g:
            docs_web.docs_get(h, "/docs/m", "tok")
        g.assert_called_once_with("/docs/m", "tok", True, "tower/健康跟练/a.html")  # parse_qs 已 unquote
        with mock.patch.object(docs_web.docs_view, "get", return_value=("{}", "application/json")) as g:
            h.path = "/docs/m"
            docs_web.docs_get(h, "/docs/m", "tok")
        g.assert_called_once_with("/docs/m", "tok", False, "")


class TestDocJs(unittest.TestCase):
    def test_pools_include_direct_and_refresh_keeps_key(self):
        import tower_plugins.docs.mirror_docs_js as js
        self.assertIn("D.direct?o.concat([D.direct]):o", js.JS)
        self.assertIn('&doc="+enc(st.key)', js.JS)

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_find_doc_hits_direct(self):
        import tower_plugins.docs.mirror_docs_js as js
        doc = dict(key="tower/健康跟练/跟练计划.html", url="/f/tower/x.html", title="跟练计划", kind="", mt=1, num="", unread=True, desc="")
        data = dict(now=1, annot_cli="", nrun=0, live=[], done=[], none=[], hist=dict(closed=[], plain=[]), arch=[], cab=[], pinned=[], direct=doc)
        source = "var D=" + js.JS.split("var D=", 1)[1].split("function row(", 1)[0]
        setup = ('var location={search:""},document={getElementById:function(){return{textContent:' + json.dumps(json.dumps(data, ensure_ascii=False))
                 + '}}},matchMedia=function(){return{matches:true}};')
        r = subprocess.run(["node", "-e", setup + source + 'st.key="tower/健康跟练/跟练计划.html";console.log(JSON.stringify([findDoc(st.key).title,ctx().docs.length]))'],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["跟练计划", 1])


if __name__ == "__main__":
    unittest.main()
