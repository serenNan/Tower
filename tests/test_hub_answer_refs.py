"""总管处答题带的附件：认得出、分得对是哪条的、不该给看的不给、认不出也不耽误列问题。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_app.features.web.chat import session_files
from tower_plugins.hub_answer import hooks, questions, refs


class Refs(unittest.TestCase):
    def setUp(self):
        self.dir = Path(os.path.realpath(self.enterContext(tempfile.TemporaryDirectory())))
        self.docs, self.up = self.dir / ".local/handoff", self.dir / ".local/uploads"
        for folder in (self.docs, self.up):
            folder.mkdir(parents=True)
        for name in ("新版 预览.html", "方案.md", "旁边的.md"):
            (self.docs / name).write_text("<!-- 讲解页 -->\n# x", encoding="utf-8")
        (self.up / "图.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 40)
        (self.dir / "k").write_text("签名用")
        (self.dir / "secret.key").write_text("k")
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.docs)}), "TOWER_UPLOAD_DIR": str(self.up), "TOWER_AW_DONE": str(self.dir / "done.json"),
            "TOWER_MIRROR_KEY_FILE": str(self.dir / "k"), "TOWER_BOTS_FILE": str(self.dir / "bots.json")}))
        self.enterContext(mock.patch.object(session_files, "_roots", lambda: {"uploads": self.up, "handoff": self.docs}))
        self.enterContext(mock.patch.object(questions, "last_reply", lambda pane: self.said))
        self.enterContext(mock.patch.dict(refs._seen, clear=True))
        self.pane = {"id": "w1:p2", "sid": "s2", "agent": "claude", "name": "#3 列表页", "hub": "personal", "status": "空闲", "cwd": str(self.dir / ".claude/worktrees/x")}

    def asks(self, said):
        self.said = said
        return questions.read(self.pane, links=True)["asks"]

    def names(self, items):
        return [(x["kind"], x["title"]) for x in items]

    def test_each_goes_with_its_question(self):
        """写在说明里的跟着那条；正文里的放最后一条；路径变成小卡后不再原样列。"""
        one, two = self.asks(f"看 {self.docs}/旁边的.md 和截图 {self.up}/图.png ，参考 https://example.com/a\n\nAWAITING:\n"
                             f"1. 你拍 样式：选 A/选 B\n   预览：{self.docs}/新版 预览.html\n   选 A：省地方\n2. 你拍 `{self.docs}/方案.md` 行不行：行/不行")
        self.assertEqual((self.names(one["refs"]), one["notes"]), ([("doc", "新版 预览")], ["选 A：省地方"]))
        self.assertEqual(self.names(two["refs"]), [("doc", "方案")])
        self.assertEqual(self.names(two["also"]), [("doc", "旁边的"), ("image", "图.png"), ("link", "example.com/a")])
        self.assertNotIn("also", one)
        self.assertTrue(one["refs"][0]["url"].startswith("/f/tower/") and one["refs"][0]["reader_url"].startswith("/docs/r?doc="))
        self.assertEqual(set(one["refs"][0]), set(refs.FIELDS))  # 本机真实路径不往页面带

    def test_short_paths_and_own_links(self):
        """相对写法、Tower 自己的本机网址，都换成站内能开的讲解页（手机打不开 127.0.0.1）。"""
        ask, = self.asks("见 http://127.0.0.1:8792/f/tower/%E6%96%B9%E6%A1%88.md\n\nAWAITING:\n1. 你拍 样式：行/不行\n   看 `.local/handoff/旁边的.md` 再定")
        self.assertEqual((self.names(ask["refs"]), self.names(ask["also"]), ask["notes"]), ([("doc", "旁边的")], [("doc", "方案")], ["看 《旁边的》 再定"]))

    def test_other_projects_pages(self):
        """不在 Tower 自己交付目录里的栏目也认。"""
        with mock.patch.object(session_files, "_roots", lambda: {}):
            ask, = self.asks(f"AWAITING:\n1. 你拍 样式：行/不行\n   看 {self.docs}/新版 预览.html 第二节、{self.docs}/方案.md")
        self.assertEqual(self.names(ask["refs"]), [("doc", "新版 预览"), ("doc", "方案")])

    def test_words_before_a_path_are_kept(self):
        """「预览：」可以省，「省地方：」「不要用旧版：」不能省；没做成小卡的地址原样留着。"""
        ask, = self.asks(f"AWAITING:\n1. 你拍 样式：甲/乙\n   甲：{self.docs}/方案.md\n   不要用旧版：{self.docs}/旁边的.md\n   可交互预览：{self.docs}/新版 预览.html\n   对照 [配置](/etc/foo.conf)")
        self.assertEqual(ask["notes"], ["甲：《方案》", "不要用旧版：《旁边的》", "对照 [配置](/etc/foo.conf)"])

    def test_more_than_fit_keep_their_address(self):
        ask, = self.asks("AWAITING:\n1. 你拍 样式：甲/乙\n" + "\n".join(f"   第{n}个 https://example.com/{n}" for n in range(8)))
        self.assertEqual((len(ask["refs"]), ask["left"], ask["notes"][-1]), (refs.EACH, 2, "第7个 https://example.com/7"))

    def test_another_project_never_gets_our_file(self):
        with mock.patch.object(refs.mirror_docs, "main_repo", lambda: self.dir):
            self.assertEqual(refs._expand("看 .local/handoff/方案.md", "/other/project"), "看 .local/handoff/方案.md")
            self.assertEqual(refs._expand("看 .local/handoff/方案.md", str(self.dir / "ios")), f"看 {self.docs}/方案.md")

    def test_nothing_new_is_opened_up(self):
        ask, = self.asks(f"密钥在 {self.dir}/secret.key ，还有 /etc/passwd 、{self.docs}/没有的.md 、file:///etc/hosts 、javascript:alert(1)\n\nAWAITING:\n1. 你拍 样式：行/不行\n   说明：{self.dir}/secret.key")
        self.assertEqual((ask["refs"], ask.get("also")), ([], None))
        self.assertEqual(ask["notes"], [f"说明：{self.dir}/secret.key"])  # 没做成小卡的原样留着

    def test_long_replies_and_caps(self):
        lines = "\n".join(f"第{n}行 " + "字" * 90 for n in range(100))
        ask, = self.asks(f"{lines}\n{self.docs}/方案.md\n" + "\n".join(f"https://example.com/{n}" for n in range(9)) + "\n\nAWAITING:\n1. 你拍 样式：行/不行")
        self.assertEqual((ask["also"][0]["title"], len(ask["also"]), ask["more"]), ("方案", refs.EACH, 4))

    def test_failure_still_lists_questions(self):
        with mock.patch.object(refs, "find", side_effect=RuntimeError("坏了")), mock.patch("builtins.print"):
            self.assertEqual(self.asks("AWAITING:\n1. 你拍 样式：行/不行")[0]["text"], "你拍 样式：行/不行")

    def test_only_listing_pays_for_it(self):
        self.said = f"AWAITING:\n1. 你拍 样式：行/不行\n   {self.docs}/方案.md"
        with mock.patch.object(refs, "find", side_effect=AssertionError):
            self.assertNotIn("refs", questions.read(self.pane, fresh=True, todo=True)["asks"][0])  # 送答案时不认附件
        ask, = hooks.asked(self.pane)["asks"]  # 右栏不画小卡：说明保持原文，路径不能收走
        self.assertNotIn("refs", ask)
        self.assertEqual(ask["notes"], [f"{self.docs}/方案.md"])

    def test_choice_box_carries_the_reply(self):
        self.said = f"看 {self.docs}/方案.md"
        card = {"id": "q", "q": "行吗？", "opts": [{"n": 1, "t": "行"}]}
        with mock.patch.object(questions, "_card", return_value=card):
            ask, = questions.read({**self.pane, "status": questions.appr.BLOCKED}, links=True)["asks"]
        self.assertEqual(self.names(ask["also"]), [("doc", "方案")])


if __name__ == "__main__":
    unittest.main()
