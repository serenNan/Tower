"""总管越界记录：真动手才算，消息里提到不算；只对名单里的会话记；任何情况都不拦、不写整条命令。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_plugins.hub_gate import gate, hooks, policy  # noqa: E402

SID = "aaaaaaaa-1111-2222-3333-444444444444"
CWD = "/Users/x/Projects/Tower"
HOOK = ROOT / "tower_app/features/web/share/guard/hook.py"

OVER = (
    ("git push origin main 2>&1 | tail -4", policy.GIT), ("cd ~/p; git add a.md && git commit -q -m '规则'", policy.GIT),
    ("git -C /a/b merge x", policy.GIT), ("bash -lc 'git cherry-pick abc'", policy.GIT), ("python3 skills/central-hub/scripts/merge_small.py --repo a", policy.GIT),
    ("git reset --hard HEAD~1", policy.CODE), ("sed -i '' 's/a/b/' tower_app/x.py", policy.CODE), ("echo hi > tests/test_a.py", policy.CODE),
    ("cat > app/main.ts <<'E'\nlet a\nE", policy.CODE), ("echo x | tee -a run.sh", policy.CODE), ("cd /Users/x/Projects/app\necho 1 >> a.go", policy.CODE),
    ("python3 skills/central-hub/scripts/restart_mirror.py", policy.DEPLOY), ("launchctl kickstart -k gui/501/x", policy.DEPLOY),
    ("ssh -o BatchMode=yes u@h 'ls'", policy.REMOTE), ("rsync -a ./ u@h:/srv/", policy.REMOTE), ("FOO=1 timeout 5 scp a u@h:", policy.REMOTE),
    ("for h in a b; do ssh $h ls; done", policy.REMOTE), ("timeout -k 5 10 ssh h ls", policy.REMOTE), ("sudo -u me ssh h", policy.REMOTE),
    ("if git push; then echo ok; fi", policy.GIT), ("{ git commit -m x; }", policy.GIT), ("! git push", policy.GIT), ("env -i git push", policy.GIT),
    ("bash <<'E'\ncd a\ngit push\nE", policy.GIT), ('echo "$(git push 2>&1)"', policy.GIT), ("# don't\ngit push", policy.GIT), ("echo 'a\ngit push", policy.GIT),
    ("perl -pi -e 's/a/b/' x.py", policy.CODE), ("sed -i.bak -e 's/a/b/' x.py", policy.CODE),
)
FINE = (
    "python3 bin/msg.py say w1:p1 \"改完后 git commit；然后 git push && ssh 上去看\"", "git status; git log --oneline | head", "git diff > .local/a.py",
    "cat > .local/handoff/brief.md <<'E'\n请 git push\nssh 到机器\nE\npython3 open_line.py --brief-file x", "grep -rn 'git push' tests/", "echo 'x' > /tmp/a.py",
    "git merge --abort", "python3 skills/central-hub/scripts/merge_small.py --help", "python3 skills/central-hub/scripts/close_line.py --apply 3",
    "sed -n 1,20p a.py", "launchctl list | grep tower", "rsync -a a/ b/", "echo \"没配上的引号", "", "cat a.py 2>/dev/null", "perl -MList::Util -e 'print 1' a.py", "sed -i '' 's#a#/b/c.py#' notes.md", "echo '$(git push)'", "cat <<E\n$X\ngit push",
    "msg.py say a <<< 'git push'", "echo 规矩 >> skills/agent-hub/rules/hub.md",
)


class Judge(unittest.TestCase):
    def test_commands(self):
        for cmd, kind in OVER:
            self.assertEqual((policy.judge("Bash", {"command": cmd}, CWD) or ("",))[0], kind, cmd)
        for cmd in FINE:
            self.assertIsNone(policy.judge("Bash", {"command": cmd}, CWD), cmd)

    def test_log_never_gets_the_script(self):
        self.assertEqual(policy.judge("Bash", {"command": "sed -i '' 's#密码#/b/c.py#' app/a.py"}, CWD), (policy.CODE, "app/a.py"))

    def test_cut_inside_a_quote_is_not_guessed(self):
        self.assertIsNone(policy.judge("Bash", {"command": "msg.py say a '说明\ngit push\n" + "字" * 30000 + "'"}, CWD))

    def test_long_commands_stay_fast(self):
        for cmd in ("cat <<'E'\n" + "\n" * 200000, "a " * 200000, "$(" * 50000, "echo '" + "x\n" * 100000):
            start = time.perf_counter()
            policy.judge("Bash", {"command": cmd}, CWD)
            self.assertLess(time.perf_counter() - start, 1, cmd[:12])

    def test_file_tools(self):
        for path, hit in ((f"{CWD}/tests/test_a.py", True), ("ui/a.css", True), (f"{CWD}/.local/tasks.py", False), (f"{CWD}/skills/a/rules/hub.md", False),
                          ("/private/tmp/c/scratchpad/a.py", False), ("", False)):
            self.assertEqual(bool(policy.judge("Edit", {"file_path": path}, CWD)), hit, path)
        self.assertIsNone(policy.judge("Read", {"file_path": f"{CWD}/a.py"}, CWD))
        for odd in (None, [], {"command": None}, {"command": 3}):
            self.assertIsNone(policy.judge("Bash", odd, CWD))


class Hook(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_HUB_GATE_DIR": str(self.dir / "g"), "TOWER_SHARE_GUARD_DIR": str(self.dir / "s")}))
        os.environ.pop("TOWER_SHARE_GUARD_STICKY", None)

    def lines(self):
        f = self.dir / "g/gate.log"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def run_hook(self, event, *args):
        r = subprocess.run([sys.executable, str(HOOK), "tool", *args], input=json.dumps(event), capture_output=True, text=True, timeout=20, check=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))  # 没有输出就是放行

    def test_records_boss_only_and_never_blocks(self):
        event = {"session_id": SID, "cwd": CWD, "tool_name": "Bash", "tool_input": {"command": "git push origin 暗号"}}
        self.run_hook(event)
        self.assertEqual(self.lines(), [])
        hooks.write({SID: "个人总管"})
        self.run_hook(event)
        self.run_hook({"conversationId": SID, "cwd": CWD, "toolCall": {"name": "write_file", "args": {"Path": f"{CWD}/a/b.py"}}}, "--agent", "agy")
        self.assertEqual([x.split("\t")[1:] for x in self.lines()], [["个人总管", "Bash", "提交合并", "git push"], ["个人总管", "Write", "改代码", "b.py"]])

    def test_broken_gate_does_not_touch_the_guard(self):
        """记录这块坏成语法错误：访客轮照拒，普通会话照放。"""
        from tower_plugins.share.guard import hook
        event = {"session_id": SID, "cwd": str(self.dir), "tool_name": "WebFetch", "tool_input": {"url": "http://x"}}
        for error in (SyntaxError("x"), RuntimeError("x")):
            with mock.patch.object(gate, "check", side_effect=error):
                self.assertIsNone(hook.handle(["tool"], event))
                hook.state.arm(SID, str(self.dir), "", share="abcdef")
                out = hook.handle(["tool"], event)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
                hook.state.disarm(SID)
        with mock.patch.object(gate, "check") as check:
            hook.state.arm(SID, str(self.dir), "", share="abcdef")
            hook.handle(["tool"], event)
            check.assert_not_called()  # 访客轮不记

    def test_error_is_let_through(self):
        hooks.write({SID: "个人总管"})
        with mock.patch.object(policy, "judge", side_effect=RuntimeError("x")):
            self.assertIsNone(gate.check({"session_id": SID}))
        self.assertIn("RuntimeError", self.lines()[0])
        for bad in ({}, {"session_id": "../../etc"}, {"session_id": None}):
            self.assertIsNone(gate.check(bad))

    def test_roster_follows_live_bosses(self):
        panes = [{"name": "个人总管", "sid": SID}, {"name": "#3 别的线", "sid": "b" * 12}, {"name": "工作总管", "sid": ""}]
        with mock.patch.object(hooks.store, "load", return_value={"bots": {}, "gone": []}):
            self.assertEqual(hooks.bosses([("x", panes)]), {SID: "个人总管"})
        hooks.write({SID: "个人总管"})
        gate.log("留着")
        hooks.write({SID: "改了名的总管"})
        self.assertEqual((self.dir / "g" / SID).read_text(encoding="utf-8"), "改了名的总管")
        hooks.write({"c" * 12: "工作总管"})
        self.assertEqual(sorted(p.name for p in (self.dir / "g").iterdir()), ["c" * 12, "gate.log"])


if __name__ == "__main__":
    unittest.main()
