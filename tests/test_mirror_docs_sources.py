"""讲解页来源的小字标识，以及真实会话 cwd 的透传。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.docs.mirror_docs_js as js
import tower_plugins.docs.mirror_docs_view as view
import tower_app.features.web.chat.mirror_panel as panel
import tower_plugins.docs.panel_part as panel_part
import tower_app.features.web.home.mirror_priority as priority


def document(**extra):
    return dict(key="tower/wt/方案.html", url="/f/tower/wt/方案.html", title="同名方案", kind="方案",
                mt=1, old=False, unread=False, col="tower", rel="方案.html", **extra)


class TestDataSources(unittest.TestCase):
    def test_replaced_marker_does_not_cross_sources(self):
        docs = [dict(title="方案", source="worktree feat", old=False), dict(title="方案（旧版）", old=True)]
        self.assertEqual(view._mark_replaced(docs)[0]["rep"], "")

    def test_slim_preserves_source_and_accepts_legacy_document(self):
        self.assertEqual(view._slim(document(source="worktree feat"))["source"], "worktree feat")
        self.assertEqual(view._slim(document())["source"], "")

    def test_panel_marks_current_other_and_old_pages_and_escapes_source(self):
        docs = [document(source='worktree <当前>'), document(source="worktree 另一份"),
                {**document(source="worktree 旧版"), "old": True}]
        body = panel_part._docs(docs)
        for label in ("worktree &lt;当前&gt;", "worktree 另一份", "worktree 旧版"):
            self.assertIn(label, body)
        self.assertNotIn("<当前>", body)
        self.assertNotIn("worktree", panel_part._docs([document()]))

    def test_panel_passes_real_cwd_to_material_lookup(self):
        pane = dict(name="#7 x", cwd="/repo/.claude/worktrees/feat")
        with mock.patch.object(panel.mat, "for_pane", return_value=[]) as lookup:
            panel.render(pane, None)
        lookup.assert_called_once_with(pane["name"], None, cwd=pane["cwd"], pane=pane)

    def test_priority_and_docs_line_pass_real_cwd(self):
        cwd = "/repo/.claude/worktrees/feat"
        task = dict(id=7, repo="/repo")
        adjusted = {**task, "repo": cwd}
        pane = dict(id="w1:p7", name="#7 x", status="空闲", cwd=cwd)
        with mock.patch.object(priority, "mat", create=True) as materials, \
                mock.patch.object(priority.dix, "doc_url", return_value="/f/wt") as lookup:
            materials.context_task.return_value = adjusted
            item = priority._item(pane, task, None, 1)
        lookup.assert_called_once_with(adjusted, 1)
        materials.context_task.assert_called_once_with(task, cwd)
        self.assertEqual(item["cwd"], cwd)
        with mock.patch.object(view.mat, "for_pane", return_value=[]) as lookup:
            view._line(item, task, [], {})
        lookup.assert_called_once_with(pane["name"], task, [], {}, cwd=cwd, pane=item)


@unittest.skipUnless(shutil.which("node"), "没装 node")
class TestRenderedSources(unittest.TestCase):
    def test_all_document_surfaces_show_source_and_same_name_pages_remain_distinct(self):
        a, b = document(source="worktree <甲>"), document(source="worktree 乙")
        b["key"] = "tower/wt2/方案.html"
        session = dict(id="w1:p7", name="#7 x", kind="you", tier=1, wait="1 分钟", co="", docs=[a, b])
        data = dict(now=1, live=[session], hist=dict(closed=[], plain=[]), arch=[], cab=[])
        setup = ('var location={search:""},document={getElementById:function(){return{textContent:'
                 + json.dumps(json.dumps(data, ensure_ascii=False)) + '}}},matchMedia=function(){return{matches:false}};')
        source = "var D=" + js.JS.split("var D=", 1)[1].split("function url(", 1)[0]
        action = ('st.sid="w1:p7";st.sheet="docs";'
                  'console.log(JSON.stringify([row(D.live[0]),li(D.live[0].docs[0]),reader(ctx()),sheet(ctx())]));')
        result = subprocess.run(["node", "-e", setup + source + action], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        bodies = json.loads(result.stdout)
        for name, body in zip(("会话行", "历史行", "阅读页", "文件切换清单"), bodies):
            with self.subTest(surface=name):
                self.assertIn("worktree &lt;甲&gt;", body)
                self.assertNotIn("worktree <甲>", body)
        for body in bodies[-2:]:
            self.assertIn("worktree 乙", body)
        meta = bodies[-2].split('<div class="meta">', 1)[1].split('</div>', 1)[0]
        self.assertIn("worktree &lt;甲&gt;", meta)


if __name__ == "__main__":
    unittest.main()
