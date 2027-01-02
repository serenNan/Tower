"""禁止用日常 Chrome 跑无窗口测试（PreToolUse 拦截）。按 hook 的真实调用方式起子进程、stdin 喂 JSON。"""
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tower_app.features.sessions.rule_guards import chrome_guard

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "tower_app/features/sessions/rule_guards/chrome_guard.py"
PYTHON = shutil.which("python3") or "python3"
EXE = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
BAD = "const {chromium}=require(process.env.PW);const b=await chromium.launch({channel:'chrome',headless:true,args:['--mute-audio','--x='+f(1)]});"
GOOD = "const {chromium}=require(process.env.PW);const b=await chromium.launch({headless:true});"


def hook(payload):
    r = subprocess.run([PYTHON, str(HOOK)], input=payload if isinstance(payload, str) else json.dumps(payload),
                       capture_output=True, text=True, timeout=30, cwd="/")
    assert r.returncode == 0, r.stderr[-500:]
    return r.stdout.strip()


class ChromeGuardTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.dir / "bad.cjs").write_text(BAD)
        (self.dir / "good.cjs").write_text(GOOD)

    def blocked(self, command):
        return chrome_guard.blocked(command, str(self.dir))

    def test_replay_of_the_script_that_left_chrome_behind(self):
        """回放：变量拼路径、放在括号子 shell 里、外面套 perl 计时，当初就是这样起的。"""
        command = (f"S={self.dir}; sleep 12\n(sh launch.sh 18795 > $S/launch.txt 2>&1; PORT=$(grep -oE 'RUN_PORT=[0-9]+' $S/launch.txt"
                   " | cut -d= -f2); PW=$(sh find-playwright.sh 2>/dev/null) perl -e 'alarm 60; exec @ARGV' node $S/bad.cjs $PORT $S"
                   " $S/quiet.wav 2>&1 | sed 's/x//g' > $S/ui3.txt) &")
        out = json.loads(hook({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.dir)}))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("headless shell", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual(hook({"tool_name": "Bash", "tool_input": {"command": command.replace("bad.cjs", "good.cjs")},
                               "cwd": str(self.dir)}), "")

    def test_blocks_other_ways_to_start_it(self):
        for command in (f"timeout 30 '{EXE}' --headless --screenshot=/tmp/a.png about:blank", f"tower-test --solo -- '{EXE}' --headless about:blank",
                        f"cat > new.cjs <<'E'\n{BAD}\nE\nnode --check new.cjs && node new.cjs", "node bad.cjs", "node ./bad.cjs a b", "N=/opt/homebrew/bin/node; $N bad.cjs",
                        "PY=/x/.venv/bin/python\ncat > new.py <<'E'\nfrom playwright.sync_api import sync_playwright\n"
                        "b = p.chromium.launch(channel='chrome')\nE\n$PY new.py out", f"cd {self.dir} && node --no-warnings bad.cjs",
                        f"cat > new.cjs <<'E'\n{BAD}\nE\nnode new.cjs",
                        "python3 - <<'E'\nfrom playwright.sync_api import sync_playwright\nb = p.chromium.launch(channel=\"chrome\")\nE",
                        "python3 - <<'E'\nfrom playwright.sync_api import sync_playwright\nb = p.chromium.launch_persistent_context(d, channel='chrome', headless=True)\nE",
                        f"node -e \"const {{chromium}}=require('playwright');chromium.launch({{executablePath:'{EXE}'}})\"",
                        'node -e "const {chromium}=require(process.env.PW);chromium.launch({channel:\\"chrome\\"})"', 'python3 -c "from playwright.sync_api import sync_playwright;p.chromium.launch(channel=\\"chrome\\")"',
                        f"echo \"{BAD.replace(chr(39), chr(96))}\" >/dev/null; node bad.cjs", f"cat <<'E' | node -\n{BAD}\nE",
                        "echo \"$(node bad.cjs)\"", "echo start; node bad.cjs", "bash -c 'node bad.cjs'",
                        f"'{EXE}' --headless=new --screenshot=/tmp/a.png http://127.0.0.1:1/",
                        EXE.replace(" ", "\\ ") + " --headless --dump-dom about:blank"):
            self.assertTrue(self.blocked(command), command)

    def test_script_is_looked_up_where_the_command_runs_it(self):
        """同名脚本两个目录各一份：以 cd 之后的为准，既不误拦也不漏拦。"""
        for name, here, there in (("a.cjs", BAD, GOOD), ("b.cjs", GOOD, BAD)):
            (self.dir / "sub").mkdir(exist_ok=True)
            (self.dir / name).write_text(here)
            (self.dir / "sub" / name).write_text(there)
            self.assertEqual(self.blocked(f"node {name}"), here == BAD, name)
            self.assertEqual(self.blocked(f"cd sub && node {name}"), there == BAD, name)
            self.assertEqual(self.blocked(f"D={self.dir}/sub; cd $D; node {name}"), there == BAD, name)
            self.assertEqual(self.blocked(f"(cd sub && make $(ls)); node {name}"), here == BAD, name)
            self.assertEqual(self.blocked(f"(cd sub && make $(ls); node {name})"), there == BAD, name)

    def test_allows_everything_else(self):
        for command in (f"node --check - <<'E'\n{BAD}\nE", f"node --check --input-type=module <<'E'\n{BAD}\nE\nls", f"cat > new.cjs <<'E'\n{BAD}\nE\nnode --check new.cjs", "echo node bad.cjs", "echo 'run: node bad.cjs; done' && ls", "node -c bad.cjs", "node --check bad.cjs && ls",
                        f"echo \"node -e {BAD[:95]}\"", f"printf '%s' 'x; {EXE} --headless'", "git log --grep 'node bad.cjs'",
                        "grep -rn 'node bad.cjs' . | head -5", "rg 'node bad.cjs' | cut -c1-80 | head; ls",
                        "", "ls", "node good.cjs", "cat bad.cjs", "node --check bad.cjs", "node missing.cjs", f"grep -n \"{BAD[:85]}\" bad.cjs",
                        "python3 - <<'E'\nfrom playwright.sync_api import sync_playwright\nb = p.chromium.launch(channel='chrome', headless=False)\nE",
                        "python3 - <<'E'\nfrom playwright.sync_api import sync_playwright\nb = p.chromium.connect_over_cdp('http://127.0.0.1:9222')\nE",
                        "python3 - <<'E'\nfrom playwright.sync_api import sync_playwright\nb = p.chromium.launch(channel='msedge')\nprint(dict(channel='chrome'))\nE",
                        f"open -n '/Applications/Google Chrome.app'", f"'{EXE}' --version", f"pgrep -f '{EXE} --headless'"):
            self.assertFalse(self.blocked(command), command)

    def test_blocks_script_that_picks_chromium_off_a_module(self):
        (self.dir / "ui.mjs").write_text("const m=await import(pw);const chromium=m.chromium||m.default.chromium;\n"
                                         "const b=await chromium.launch({channel:'chrome'});")
        self.assertTrue(self.blocked("node ui.mjs"))

    def test_allows_fixing_old_code(self):
        """批量把旧启动代码改掉：代码只是字符串，没有启动浏览器。"""
        for old in ("chromium.launch({channel:'chrome',headless:true})", "p.chromium.launch(channel='chrome')"):
            for command in (f"python3 - <<'E'\np.write_text(s.replace(\"{old}\", 'x'))\nE", f"python3 -c 'print(1)'; sed -i '' \"s/{old}/x/\" a.cjs",
                            f"node - <<'E'\nfs.writeFileSync(f, s.replace(\"{old}\", 'x'))\nE"):
                self.assertFalse(self.blocked(command), command)
        self.assertFalse(self.blocked(f"python3 - <<'E'\nopen('a.cjs','w').write(\"\"\"{BAD}\"\"\")\nE"))

    def test_huge_command_does_not_stall(self):
        start = time.perf_counter()
        for command in ("(cd a; " * 5000 + "node x.cjs", "grep a | " * 20000, "(cd a; " * 1000 + "node x.cjs", "grep a | " * 5000):
            self.blocked(command)
        self.assertLess(time.perf_counter() - start, 2)

    def test_silent_on_other_tools_and_bad_input(self):
        self.assertEqual(hook({"tool_name": "Read", "tool_input": {"file_path": "bad.cjs"}}), "")
        self.assertEqual(hook("not json"), "")

    def test_preview_tool_does_not_fall_back_to_daily_chrome(self):
        for path in (REPO / "skills/verify-tower").rglob("*.*"):
            if path.suffix in (".mjs", ".sh"):
                self.assertNotRegex(path.read_text(), r"channel:\s*'chrome'", path.name)


if __name__ == "__main__":
    unittest.main()
