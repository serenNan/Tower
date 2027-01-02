"""派活分工配置：读写都落在临时文件，不碰真实 .local。"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import dispatch_roles as dr

PI = {"kind": "pi", "model": dr.DS_MODEL, "effort": ""}


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = dr.main(argv)
    return code, out.getvalue(), err.getvalue()


class DispatchRolesTest(unittest.TestCase):
    def setUp(self):
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sub" / "roles.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_DISPATCH_ROLES": str(self.file)}))

    def write(self, raw):
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text(raw if isinstance(raw, str) else json.dumps(raw))

    def test_default_has_two_scopes_following_current_practice(self):
        self.assertEqual(dr.load("personal"), {"lead": {"kind": "codex", "model": "gpt-6.1-sol", "effort": "medium"}, "worker": PI})
        self.assertEqual(dr.load("work"), {"lead": {"kind": "claude", "model": "opus", "effort": "medium"},
                                           "worker": {"kind": "codex", "model": "gpt-6.1-sol", "effort": "medium"}})

    def test_missing_or_broken_file_falls_back_to_default(self):
        self.assertEqual(dr._read(), dr.DEFAULT)
        for raw in ("{oops", "[1]", '{"personal":{"lead":5,"worker":[1]},"work":"x"}', '{"lead":["x"],"worker":{}}'):
            with self.subTest(raw=raw):
                self.write(raw)
                self.assertEqual(dr._read(), dr.DEFAULT)

    def test_new_format_fills_missing_fields_and_keeps_empty_strings(self):
        self.write({"personal": {"lead": {"kind": "opencode", "model": "", "effort": 3}, "worker": {"kind": ""}}})
        got = dr.load("personal")
        self.assertEqual(got["lead"], {"kind": "opencode", "model": "", "effort": dr.DEFAULT["personal"]["lead"]["effort"]})
        self.assertEqual(got["worker"], PI)  # 空 kind 当没写，回落默认

    def test_legacy_flat_format_only_fills_personal_in_memory(self):
        raw = '{"lead": "claude", "worker": "ds"}'
        self.write(raw)
        self.assertEqual(dr.load("personal"), {"lead": {"kind": "claude", "model": "opus", "effort": "medium"}, "worker": PI})
        self.assertEqual(dr.load("work"), dr.DEFAULT["work"])
        self.assertEqual(self.file.read_text(), raw)  # load 不写盘
        for old, kind in (("codex", "codex"), ("fable", "claude"), ("ds", "pi")):
            self.write({"lead": old, "worker": old})
            self.assertEqual(dr.load("personal")["lead"]["kind"], kind)
        self.write({"lead": "claude", "worker": "ds"})
        dr.save("personal", lead={"model": "sonnet"})  # 第一次 save 才落新格式
        data = json.loads(self.file.read_text())
        self.assertEqual(set(data), {"personal", "work"})
        self.assertEqual(data["personal"]["worker"]["kind"], "pi")  # 存 herdr 真 kind，不是 "ds"
        self.assertEqual(data["personal"]["lead"], {"kind": "claude", "model": "sonnet", "effort": "medium"})

    def test_save_free_text_changes_only_given_role_and_keeps_other_scope(self):
        dr.save("work", worker={"kind": "my-kind", "model": "中文 模型", "effort": ""})
        dr.save("personal", lead="ds")
        self.assertEqual(dr.load("work")["worker"], {"kind": "my-kind", "model": "中文 模型", "effort": ""})
        self.assertEqual(dr.load("work")["lead"], dr.DEFAULT["work"]["lead"])
        self.assertEqual(dr.load("personal")["lead"], PI)
        self.assertEqual(dr.load("personal")["worker"], PI)
        dr.save("work", lead="unknown-short")  # 未知简写当 kind，其余字段不动
        self.assertEqual(dr.load("work")["lead"], {"kind": "unknown-short", "model": "opus", "effort": "medium"})
        self.assertCountEqual([item.name for item in self.file.parent.iterdir()], ["roles.json", "roles.json.lock"])

    def test_save_rejects_bad_input_and_keeps_file(self):
        dr.save("work", lead={"model": "m1"})
        before = self.file.read_text()
        for scope, kw in (("work", dict(lead={"kind": ""})), ("work", dict(lead={"model": "x" * 151})),
                          ("work", dict(lead={"model": "a\nb"})), ("work", dict(worker={"effort": "a\x00"})),
                          ("work", dict(lead={"model": 5})), ("work", dict(lead={"bogus": "x"})),
                          ("work", dict(lead=["codex"])), ("nope", dict(lead="ds")),
                          ("work", dict(lead={"model": "中" * 51})),  # 153 字节：按 UTF-8 字节数算，不是字符数
                          ("work", dict(lead={"model": "ok"}, worker={"model": "x" * 151}))):
            with self.subTest(scope=scope, kw=kw), self.assertRaises(ValueError):
                dr.save(scope, **kw)
        self.assertEqual(self.file.read_text(), before)  # 含「前一项合法后一项非法」：整体不落盘
        dr.save("work", lead={"model": "y" * 150})  # 恰好 150 字节可存
        dr.save("work", lead={"model": "中" * 50})  # 恰好 150 字节（多字节）可存

    def test_save_field_single_cell(self):
        got = dr.save_field("personal", "worker", "effort", "high")
        self.assertEqual(got["worker"], dict(PI, effort="high"))
        self.assertEqual(got["lead"], dr.DEFAULT["personal"]["lead"])
        for args in (("personal", "worker", "kind", ""), ("personal", "x", "kind", "a"), ("personal", "lead", "x", "a"),
                     ("nope", "lead", "kind", "a"), ("personal", "lead", "model", None)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                dr.save_field(*args)

    def test_path_prefers_env_then_tower_repo_then_main_repo_from_worktree(self):
        self.assertEqual(dr.path(), self.file)
        with mock.patch.dict(os.environ, {"TOWER_REPO": "/r"}):
            self.assertEqual(dr.path(), self.file)  # TOWER_DISPATCH_ROLES 优先
            del os.environ["TOWER_DISPATCH_ROLES"]
            self.assertEqual(dr.path(), Path("/r/.local/dispatch-roles.json"))
            del os.environ["TOWER_REPO"]
            fake = "/m/Tower/.claude/worktrees/x/skills/central-hub/scripts/dispatch_roles.py"
            with mock.patch.object(dr, "__file__", fake):
                self.assertEqual(dr.path(), Path("/m/Tower/.local/dispatch-roles.json"))
            with mock.patch.object(dr, "__file__", "/m/Tower/skills/central-hub/scripts/dispatch_roles.py"):
                self.assertEqual(dr.path(), Path("/m/Tower/.local/dispatch-roles.json"))

    def test_describe_args_per_kind_and_empty_values(self):
        def line(kind, model, effort):
            roles = {r: {"kind": kind, "model": model, "effort": effort} for r in dr.ROLES}
            return dr.describe(roles).splitlines()[0]
        self.assertIn('-- -m gpt-6.1-sol -c \'model_reasoning_effort="medium"\'　台账 --runtime codex', line("codex", "gpt-6.1-sol", "medium"))
        self.assertIn("-- --model m1 --thinking high　台账 --runtime pi", line("pi", "m1", "high"))
        self.assertIn("-- --model opus --effort medium　台账 --runtime claude", line("claude", "opus", "medium"))
        self.assertTrue(line("pi", "", "").rstrip().endswith("台账 --runtime pi"))  # 全空：不拼 --
        self.assertNotIn(" -- ", line("pi", "", ""))
        self.assertNotIn("--thinking", line("pi", "m1", ""))
        self.assertNotIn("-c", line("codex", "m1", ""))
        warn = line("my-kind", "m", "e")
        self.assertIn("⚠ herdr 不支持该 kind，起会失败", warn)
        self.assertIn("--runtime my-kind", warn)
        self.assertIn("模型 m，档位 e", warn)

    def test_cli_prints_both_scopes_and_same_role_note(self):
        code, out, _ = run([])
        self.assertEqual(code, 0)
        self.assertIn("【个人分类】", out)
        self.assertIn("【工作分类】", out)
        self.assertIn("组长：codex", out)
        self.assertIn("--runtime pi", out)
        self.assertNotIn("不另起执行者", out)
        _, out, _ = run(["--hub", "work"])
        self.assertNotIn("个人分类", out)
        self.assertIn("组长：claude", out)
        _, out, _ = run(["set", "--lead", "ds"])  # 默认 personal，旧简写
        self.assertIn("不另起执行者", out)
        self.assertEqual(dr.load("personal")["lead"], PI)

    def test_cli_set_hub_and_field_flags(self):
        code, out, _ = run(["set", "--hub", "work", "--worker-kind", "opencode", "--worker-model", "g1", "--worker-effort", ""])
        self.assertEqual(code, 0)
        self.assertEqual(dr.load("work")["worker"], {"kind": "opencode", "model": "g1", "effort": ""})
        self.assertNotIn("个人分类", out)
        run(["set", "--hub", "work", "--lead", "fable", "--lead-effort", "high"])  # 简写后再被字段覆盖
        self.assertEqual(dr.load("work")["lead"], {"kind": "claude", "model": "fable", "effort": "high"})
        code, _, err = run(["set", "--lead-kind", ""])
        self.assertEqual(code, 2)
        self.assertIn("kind 不能为空", err)


if __name__ == "__main__":
    unittest.main()
