"""只读 HTTP：worktree 页面在目录、资料、方案及实时探针中一致。"""
import json
from urllib.parse import quote

from tests.test_mirror_nav import Pages, Q
import tower_plugins.docs.mirror_docs_view as view
import tower_app.features.web.home.mirror_docs_index as dix


class TestWorktreePages(Pages):
    def setUp(self):
        super().setUp()
        self.wt = self.repo / ".claude/worktrees/topic"
        self.wh = self.wt / ".local/handoff"
        self.wh.mkdir(parents=True)
        self.line(repo=str(self.wt))
        self.doc("#7 同名方案.html", age=10)
        (self.wh / "#7 同名方案.html").write_text("<h1>worktree 正文</h1>")
        self.key = "tower/@worktree/topic/#7 同名方案.html"
        self.url = "/f/tower/" + quote(self.key.split("/", 1)[1])
        dix._cache.clear()

    def test_directory_chat_panel_and_reader_agree(self):
        data = view.data()
        line = data["live"][0]
        self.assertEqual(line["docs"][0]["key"], self.key)
        self.assertEqual(line["docs"][0]["source"], "worktree topic")
        self.assertIn("tower/#7 同名方案.html", [d["key"] for d in data["hist"]["closed"]])
        body = self.req("GET", "/s/" + Q)[1]
        self.assertIn(self.url, body)
        self.assertIn("worktree topic", body)
        self.assertNotIn('id="docbtn" href="/docs/r?pane=' + Q + '&amp;from=%2Fs%2F' + Q.replace("%", "%25") + '" title="讲解页" hidden', body)
        self.assertIn(self.key, self.req("GET", "/docs/r?pane=" + Q)[1])

    def test_file_probe_and_reverse_chat_are_source_scoped(self):
        code, body, _ = self.req("GET", self.url)
        self.assertEqual(code, 200)
        self.assertIn("worktree 正文", body)
        self.assertIn('/s/' + Q, body)
        code, body, _ = self.req("GET", self.url.replace("/f/", "/v/", 1))
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["latest"], self.url)
