"""会话页「在 Lite 打开 worktree」按钮与正文路径去链接化：真会话页断言按钮位置、请求体只带 pane、Markdown/代码不被替换。"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests import test_mirror_server as T  # noqa: E402
import tower_app.features.web.chat.mirror_chat_view as view  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_app.features.sessions.launch.mirror_ui_worktree as wt  # noqa: E402


class TestWorktreeButton(T.TestSessionsPage):
    def setUp(self):
        super().setUp()
        self.f = next(self.tmp.rglob("s1.jsonl"))

    def add(self, text, ts="t2"):
        with open(self.f, "a") as fh:
            fh.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}, "timestamp": ts}) + "\n")

    def test_button_sits_in_header_acts_with_current_pane(self):
        self.add("看 tower_app/index.html:12")
        code, page, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertEqual(code, 200)
        head = page.split('<div class="head', 1)[1].split('<div class="cw"', 1)[0]
        acts = head.split('<div class="acts">', 1)[1]
        self.assertEqual(acts.count('class="pill ico wt-btn"'), 1)  # 只在顶栏动作区，且只有一枚
        self.assertEqual(page.count('class="pill ico wt-btn"'), 1)
        self.assertIn('data-pane="w1:p1"', acts)
        self.assertIn('aria-label="在 Lite 打开本会话 worktree"', acts)

    def test_readonly_page_has_no_button(self):
        pane = {"id": "w1:p1", "name": "#1 只读", "status": "空闲", "readonly": True}
        data = {"msgs": [], "matdot": False, "hasdoc": False, "docbody": None, "ring": None,
                "git": None, "bgrun": None, "subs": [], "mat": "", "codex": "", "park": None}
        self.assertNotIn("wt-btn", view.render(pane, "T", data))
        self.assertNotIn("wt-btn", view.render({**pane, "readonly": False}, "", data))  # 无 token 也不出

    def test_runtime_posts_only_pane_id(self):
        js = wt.JS
        self.assertIn('fetch("/open-worktree"', js)
        self.assertIn('"X-Board-Token"', js)
        body = re.search(r"body:JSON\.stringify\((\{[^)]*\})\)", js)
        self.assertIsNotNone(body)
        self.assertEqual(body.group(1), "{pane:p}")  # 只发 pane，不传 cwd / App 路径 / 文件路径
        for bad in ("cwd", "app", "path", "exe"):
            self.assertNotIn(bad + ":", js)
        self.assertIn("dataset.pid", js)  # pane 取当前会话，切会话后自动对
        self.assertIn("wttip", wt.CSS)  # 成功/失败都有提示条
        self.assertIn('wtTip.className="wttip"', js)

    def test_styles_and_runtime_are_injected(self):
        self.assertIn(".wt-btn{", ui.CSS)
        self.assertIn(".wttip{", ui.CSS)
        self.assertIn(wt.JS, ui.JS)
        _, page, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertIn(".wt-btn{", page.partition("</head>")[0])
        self.assertIn('closest(".wt-btn")', page)

    def test_body_paths_are_no_longer_clickable(self):
        self.add("看 tower_app/index.html:12 和 [点这里](src/a.md#L12) 与 [站点](https://example.com/a.py)")
        self.add("改 `src/a.md:3`\n\n```\na/b.py:1\n```", ts="t3")
        code, page, _ = self.req("GET", "/s/w1%3Ap1")
        self.assertEqual(code, 200)
        self.assertNotIn('class="flink"', page)
        self.assertNotIn("filelink-runtime", page)
        self.assertNotIn("data-dest", page)
        self.assertIn("看 tower_app/index.html:12 和 点这里 与 ", page)  # 路径留文字、本地链接只留标签
        self.assertIn('<a href="https://example.com/a.py" target="_blank"', page)  # 普通链接照旧
        self.assertIn("<code>src/a.md:3</code>", page)  # 行内代码原样
        self.assertIn("a/b.py:1", page)  # 代码块原样（包在 <pre> 里，不逐字符断言以免版式差异）


if __name__ == "__main__":
    unittest.main()
