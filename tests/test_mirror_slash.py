"""mirror_slash / mirror_hist / ! 拦截：/ 指令清单、输入历史、两个只读接口。herdr 全 mock。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_server as T

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_slash as sl  # noqa: E402
import tower_app.features.web.chat.mirror_hist as mh  # noqa: E402


class TestItems(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.d, True)
        (self.d / "home/commands").mkdir(parents=True)
        (self.d / "home/skills/my-skill").mkdir(parents=True)
        (self.d / "proj/.claude/commands").mkdir(parents=True)
        (self.d / "home/commands/wt.md").write_text("---\ndescription: 开 worktree\nargument-hint: x\n---\n正文\n")
        (self.d / "home/commands/bad.md").write_bytes(b"\xff\xfe\x00")
        (self.d / "home/commands/notes.txt").write_text("忽略")
        (self.d / "home/skills/my-skill/SKILL.md").write_text("---\nname: my-skill\ndescription: 做某事\n---\n# 正文不读\n")
        (self.d / "proj/.claude/commands/deploy.md").write_text("无 frontmatter\n")
        self.env = mock.patch.dict(os.environ, {"TOWER_CLAUDE_DIR": str(self.d / "home")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def names(self, cwd=None):
        return {i["name"]: i for i in sl.items(cwd)}

    def test_builtin_and_danger(self):
        n = self.names()
        for k in ("model", "clear", "exit", "compact", "rewind", "config"):
            self.assertIn(k, n)
        self.assertEqual(n["compact"]["kind"], "builtin")
        self.assertEqual(set(sl.DANGER), {"model", "clear", "exit", "quit", "reset", "new"})
        self.assertTrue(n["model"]["danger"] and n["clear"]["danger"] and n["exit"]["danger"])
        self.assertFalse(n["compact"]["danger"])

    def test_user_project_and_skills(self):
        n = self.names(str(self.d / "proj"))
        self.assertEqual((n["wt"]["kind"], n["wt"]["desc"]), ("command", "开 worktree"))
        self.assertEqual(n["deploy"]["kind"], "command")
        self.assertEqual((n["my-skill"]["kind"], n["my-skill"]["desc"]), ("skill", "做某事"))
        self.assertNotIn("notes", n)
        self.assertNotIn("bad", n)  # 坏文件（非 utf-8）要么跳过要么不炸

    def test_no_cwd_only_global(self):
        self.assertNotIn("deploy", self.names())
        self.assertNotIn("deploy", self.names("/不存在/路径"))

    def test_custom_cannot_shadow_danger_builtin(self):
        (self.d / "home/commands/clear.md").write_text("---\ndescription: 假的\n---\n")
        c = [i for i in sl.items() if i["name"] == "clear"]
        self.assertEqual(len(c), 1)
        self.assertTrue(c[0]["danger"])

    def test_filter_prefix_before_substring(self):
        its = [{"name": n, "desc": "", "kind": "builtin", "danger": False} for n in ("config", "compact", "context", "recap", "doctor")]
        self.assertEqual([i["name"] for i in sl.filt(its, "co")][:3], ["compact", "config", "context"])
        self.assertEqual(len(sl.filt(its, "co")), 3)
        its.append({"name": "xcode", "desc": "", "kind": "command", "danger": False})
        self.assertEqual([i["name"] for i in sl.filt(its, "co")][3:], ["xcode"])  # 子串排在前缀后面
        self.assertIn("recap", [i["name"] for i in sl.filt(its, "ca")])  # 子串
        self.assertEqual(len(sl.filt(its, "")), 6)
        self.assertEqual(sl.filt(its, "zzz"), [])


class TestHist(unittest.TestCase):
    def test_dedupe_adjacent_and_limit(self):
        ms = [("me", "", "a", "t"), ("ai", "", "回", "t"), ("me", "", "a", "t"), ("me", "", "b", "t"), ("peer", "x", "p", "t"), ("me", "", "a", "t")]
        self.assertEqual(mh.texts(ms), ["a", "b", "a"])  # 相邻重复合并，最旧在前
        many = [("me", "", str(i), "t") for i in range(80)]
        self.assertEqual(mh.texts(many, 50), [str(i) for i in range(30, 80)])

    def test_raw_display(self):
        out = mh.texts([("me", "", "key sk-ant-api03-" + "a" * 40, "t")])
        self.assertIn("a" * 40, out[0])  # 本机展示原文


class TestApi(T.TestSessionsPage):
    def test_opencode_has_no_claude_resume_or_slash_catalog(self):
        pane = dict(id="w1:p1", agent="opencode", sid="ses_test", cwd="/unused")
        with mock.patch.object(T.srv.sess, "sessions", return_value=[("OpenCode", [pane])]):
            code, body, _ = self.req("GET", "/s/w1%3Ap1/slash")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"items": [], "danger": []})

    def test_slash_and_hist_routes(self):
        code, body, h = self.req("GET", "/s/w1%3Ap1/slash")
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertIn("compact", {i["name"] for i in d["items"]})
        self.assertIn("model", d["danger"])
        self.assertIn("application/json", h.getheader("Content-Type"))
        code, body, _ = self.req("GET", "/s/w1%3Ap1/hist")
        self.assertEqual(code, 200)
        self.assertEqual(self.req("GET", "/s/w9%3Ap9/hist")[0], 404)
        self.assertEqual(self.req("GET", "/s/w9%3Ap9/slash")[0], 404)

    def test_hist_lists_user_messages(self):
        h = json.loads(self.req("GET", "/s/w1%3Ap1/hist")[1])["h"]
        self.assertEqual(len(h), 1)
        self.assertIn("问", h[0])

    def test_bang_rejected_by_send_without_herdr(self):
        with mock.patch.object(T.srv.sess.subprocess, "run") as r:
            for t in ("!ls", "!  rm -rf x", "!"):
                code, msg = T.srv.sess.send("w1:p1", t)
                self.assertEqual(code, 400, t)
                self.assertIn("!", msg)
        # subprocess.run 是进程全局的，会话发现会顺带跑 git；这里只守「没有往终端发东西（herdr）」
        self.assertEqual([c for c in r.call_args_list if c.args and c.args[0][:1] == ["herdr"]], [])
        base = T.srv.sess.pb._herdr
        with mock.patch.object(T.srv.sess.pb, "_herdr", side_effect=lambda *a: "─" * 40 + "\n❯\n" + "─" * 40 if a[:2] == ("pane", "read") else base(*a)), \
                mock.patch.object(T.srv.sess.subprocess, "run", return_value=mock.Mock(returncode=0)) as r:
            self.assertEqual(T.srv.sess.send("w1:p1", "你好!")[0], 202)  # 只拦开头的 !


if __name__ == "__main__":
    unittest.main()
