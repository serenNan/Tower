"""总管派活（hub）与会话互发消息（messages）旧路径薄转接全量回归测试。

覆盖：
1. 插件在场时，21 个旧路径转接逐个起真实子进程运行，与搬迁前（merge-base）行为一致；
2. 插件目录缺失或仅剩 __pycache__ 时：
   - 不因 is_dir() 误判抛错；
   - 要结果的命令（发消息/开线/关线/合并/台账等）往 stderr 说明「××插件没装/没打开，什么都没做」并退 1；
   - 钩子与定时任务安静退 0；
   - 纯库模块直接运行安静退 0。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# (路径, 插件id, 类别: cli|hook|lib, 实测子进程参数, stdin, 期望退出码, stdout/stderr 必须包含的片段)
SHIM_CASES = [
    ("bin/msg.py", "messages", "cli", ["--help"], "", 0, "usage"),
    ("tower_app/agent_message_cli.py", "messages", "cli", ["--help"], "", 0, "usage"),
    ("tower_app/agent_message_mcp.py", "messages", "cli", ["--help"], "", 0, "usage"),
    ("skills/central-hub/scripts/agent_message_bridge.py", "messages", "cli", ["--help"], "", 1, "仅支持 snapshot 或 send"),
    ("skills/central-hub/scripts/agent_message_notify_send.py", "messages", "hook", ["--help"], "", 1, "Expecting value"),
    ("tower_app/tasks.py", "hub", "cli", ["--help"], "", 0, "usage"),
    ("skills/central-hub/scripts/dispatch_roles.py", "hub", "cli", ["--help"], "", 0, "usage"),
    ("skills/central-hub/scripts/open_line.py", "hub", "cli", ["--help"], "", 0, "usage"),
    ("skills/central-hub/scripts/close_line.py", "hub", "cli", ["--help"], "", 0, "usage"),
    ("skills/central-hub/scripts/close_line_adapter.py", "hub", "lib", [], "", 0, ""),
    ("skills/central-hub/scripts/merge_small.py", "hub", "cli", ["--help"], "", 0, "usage"),
    ("skills/central-hub/scripts/hub_awaiting.py", "hub", "hook", ["--file", "{TASKS}"], "", 0, "没有等你的"),
    ("skills/central-hub/scripts/hub_board.py", "hub", "hook", [], "", 0, "当前无会话"),
    ("skills/central-hub/scripts/hub_ctx_guard.py", "hub", "hook", ["--dry-run"], "", 0, "ctx-guard"),
    ("skills/central-hub/scripts/hub_done.py", "hub", "cli", [], "", 1, "用法"),
    ("skills/central-hub/scripts/resident_restart.py", "hub", "hook", ["--help"], "", 0, "usage"),
    ("tower_app/features/coordination/direct_lane.py", "hub", "lib", [], "", 0, ""),
    ("tower_app/features/coordination/spawn_child.py", "hub", "cli", ["--help"], "", 0, "usage"),
]


class TestShimParity(unittest.TestCase):
    def _isolated_env(self, tmp: Path):
        tasks = tmp / "tasks.json"
        tasks.write_text(json.dumps({"next_id": 1, "tasks": []}), encoding="utf-8")
        meta = tmp / "session-meta.json"
        meta.write_text(json.dumps({"migrated": True, "panes": {}, "sids": {}}), encoding="utf-8")
        features = tmp / "features.json"
        features.write_text("{}", encoding="utf-8")
        env = dict(os.environ)
        env.update({
            "TOWER_TASKS_FILE": str(tasks),
            "TOWER_SESSION_META_FILE": str(meta),
            "TOWER_FEATURES_FILE": str(features),
            "TOWER_AGENT_MESSAGES_DB": str(tmp / "messages.sqlite3"),
            "TOWER_DISPATCH_ROLES_FILE": str(tmp / "dispatch-roles.json"),
            "TOWER_TG_CHAT": "",
            "TOWER_PIN_CMD": "",
            "PYTHON_COLORS": "0",
        })
        return env, tasks

    def test_no_shim_uses_is_dir(self):
        for rel, _, _, _, _, _, _ in SHIM_CASES:
            text = (REPO / rel).read_text(encoding="utf-8")
            self.assertNotIn("is_dir()", text, f"{rel} 仍在用 is_dir() 判断插件目录")

    def test_all_shims_run_with_plugin_present(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        env, tasks = self._isolated_env(tmp)
        for rel, _, _, raw_args, stdin_text, expect_rc, expect_substr in SHIM_CASES:
            args = [a.replace("{TASKS}", str(tasks)) for a in raw_args]
            with self.subTest(shim=rel):
                proc = subprocess.run(
                    [sys.executable, str(REPO / rel), *args],
                    cwd=REPO, env=env, input=stdin_text, capture_output=True, text=True, timeout=20,
                )
                combined = proc.stdout + proc.stderr
                self.assertNotIn("AttributeError", proc.stderr, f"{rel}: {proc.stderr}")
                self.assertNotIn("TypeError", proc.stderr, f"{rel}: {proc.stderr}")
                self.assertEqual(proc.returncode, expect_rc, f"{rel}: rc={proc.returncode} out={proc.stdout!r} err={proc.stderr!r}")
                if expect_substr:
                    self.assertIn(expect_substr.lower(), combined.lower(), f"{rel}: missing {expect_substr!r} in {combined!r}")

    def test_shims_when_plugin_has_only_pycache(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = tmp / "repo"
        root.mkdir()
        # 复制薄转接所在目录结构，并在 tower_plugins/<id>/ 下只留 __pycache__
        (root / "bin").mkdir()
        shutil.copy2(REPO / "bin/msg.py", root / "bin/msg.py")
        shutil.copytree(REPO / "tower_app", root / "tower_app", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "skills", root / "skills", ignore=shutil.ignore_patterns("__pycache__"))
        (root / "tower_plugins").mkdir()
        (root / "tower_plugins" / "__init__.py").write_text("", encoding="utf-8")
        for pid in ("messages", "hub"):
            (root / "tower_plugins" / pid / "__pycache__").mkdir(parents=True)
            (root / "tower_plugins" / pid / "__pycache__" / "stale.pyc").write_bytes(b"")

        env, tasks = self._isolated_env(tmp)
        env.pop("PYTHONPATH", None)
        for rel, pid, kind, raw_args, stdin_text, _, _ in SHIM_CASES:
            args = [a.replace("{TASKS}", str(tasks)) for a in raw_args]
            with self.subTest(shim=rel, kind=kind):
                proc = subprocess.run(
                    [sys.executable, str(root / rel), *args],
                    cwd=root, env=env, input=stdin_text, capture_output=True, text=True, timeout=20,
                )
                self.assertNotIn("Traceback", proc.stderr, f"{rel}: {proc.stderr}")
                if kind == "cli":
                    self.assertEqual(proc.returncode, 1, f"{rel}: expected rc=1, got {proc.returncode}, stderr={proc.stderr!r}")
                    self.assertIn("没装/没打开，什么都没做", proc.stderr, f"{rel}: stderr={proc.stderr!r}")
                else:
                    self.assertEqual(proc.returncode, 0, f"{rel}: expected rc=0, got {proc.returncode}, stderr={proc.stderr!r}")

    def test_board_scripts_respect_hub_disabled_switch(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        env, _ = self._isolated_env(tmp)
        (tmp / "features.json").write_text('{"hub": false}', encoding="utf-8")
        # 故意把 tasks.json 指向不存在的路径：若没查开关就会读台账报 rc=2 或动真实资源
        env["TOWER_TASKS_FILE"] = str(tmp / "nonexistent-tasks.json")
        for rel in (
            "skills/central-hub/scripts/resident_restart.py",
            "skills/central-hub/scripts/hub_board.py",
            "skills/central-hub/scripts/hub_ctx_guard.py",
            "skills/central-hub/scripts/hub_awaiting.py",
        ):
            with self.subTest(script=rel):
                proc = subprocess.run(
                    [sys.executable, str(REPO / rel)],
                    cwd=REPO, env=env, capture_output=True, text=True, timeout=20,
                )
                self.assertEqual((proc.returncode, proc.stdout.strip()), (0, ""), f"{rel}: err={proc.stderr!r}")
        done = subprocess.run(
            [sys.executable, str(REPO / "skills/central-hub/scripts/hub_done.py"), "1"],
            cwd=REPO, env=env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("没打开，什么都没做", done.stderr)


if __name__ == "__main__":
    unittest.main()
