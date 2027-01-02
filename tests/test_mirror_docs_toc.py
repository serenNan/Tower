"""阅读视图自动目录的纯函数 mkToc / activeAt：用 node 直接跑 JS 源码（没有 node 就跳过）。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.docs.mirror_docs_toc as toc  # noqa: E402


def run(expr):
    r = subprocess.run(["node", "-e", toc.JS + f"console.log(JSON.stringify({expr}))"], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "没装 node")
class TestToc(unittest.TestCase):
    def test_fewer_than_three_no_toc(self):
        self.assertEqual(run('mkToc([{l:1,t:"a",id:""},{l:2,t:"b",id:""}])'), [])
        self.assertEqual(run('mkToc([{l:1,t:"a",id:""},{l:2,t:"  ",id:""},{l:2,t:"",id:""},{l:2,t:"b",id:""}])'), [])  # 空标题不算

    def test_ids_levels_and_stable_numbering(self):
        r = run('mkToc([{l:1,t:"标题",id:""},{l:2,t:"原因",id:"why"},{l:2,t:"x",id:""},{l:3,t:"y",id:""}])')
        self.assertEqual([(x["l"], x["id"]) for x in r], [(1, "toc-0"), (2, "why"), (2, "toc-2"), (3, "toc-3")])  # 序号是原标题序号，有 id 的不动

    def test_truncate_and_whitespace(self):
        r = run('mkToc([{l:1,t:"a\\n  b",id:""},{l:2,t:"' + "长" * 60 + '",id:""},{l:2,t:"c",id:""}])')
        self.assertEqual(r[0]["t"], "a b")
        self.assertEqual(len(r[1]["t"]), 40)
        self.assertTrue(r[1]["t"].endswith("…"))

    def test_active_at(self):
        self.assertEqual(run("activeAt([-300,-50,200,500],90)"), 1)
        self.assertEqual(run("activeAt([100,500],90)"), 0)  # 都还没到：第一个
        self.assertEqual(run("activeAt([-9,-8,-7],90)"), 2)


@unittest.skipUnless(shutil.which("node"), "没装 node")
class TestTocTree(unittest.TestCase):
    def test_title_root_h2_groups_h3_children(self):
        r = run('tocTree([{l:1},{l:2},{l:2},{l:3},{l:3},{l:2}])')
        self.assertEqual(r, {"root": 0, "groups": [{"j": 1, "k": []}, {"j": 2, "k": [3, 4]}, {"j": 5, "k": []}]})  # 文档标题单独一条，二级是一级节，三级折进去

    def test_no_title_h2_top(self):
        r = run('tocTree([{l:1},{l:2},{l:3},{l:1},{l:2}])')  # 多个 h1 就没有「文档标题」
        self.assertEqual(r["root"], -1)
        self.assertEqual(r["groups"], [{"j": 0, "k": [1, 2]}, {"j": 3, "k": [4]}])

    def test_orphan_child_becomes_group(self):
        self.assertEqual(run('tocTree([{l:1},{l:3},{l:2}])')["groups"][0], {"j": 1, "k": []})  # 没有上级的子节不丢


class TestTocUi(unittest.TestCase):
    def test_default_collapsed_remembered_and_hierarchical(self):
        import tower_plugins.docs.mirror_docs_js as js
        import tower_plugins.docs.mirror_docs_ui as ui
        import tower_app.features.web.chat.mirror_keys as keys
        self.assertIn('(tocOpen()?"":" cl")', js.JS)  # 默认带折叠类，只有记过「展开」才不带
        self.assertIn('localStorage.getItem("tn-toc")==="1"', js.JS)
        self.assertIn('localStorage.setItem("tn-toc"', js.JS)
        self.assertIn('class="tcw"', js.JS)  # 带子节的一级节前有 ▸
        self.assertIn(".tcg.open>.tcc{display:block}", ui.CSS)
        self.assertIn(".toc.cl .tcl", ui.CSS)
        self.assertIn("window.tnToc=tocTog", js.JS)
        self.assertIn(("toc", "⌘ ⇧ T", "展开/收起讲解页的目录列（读讲解页时）", True), keys.KEYS)


if __name__ == "__main__":
    unittest.main()
