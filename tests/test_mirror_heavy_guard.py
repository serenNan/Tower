"""重活自动降级：没走排队工具的测试、Office 转换、无头浏览器及其子进程自动降到后台优先级；不碰别的进程，同一进程只降一次。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.web.core import mirror_heavy_guard as g

ME = os.getuid()
PS = "\n".join([
    f"100 1 {ME} /opt/homebrew/bin/python3 -m pytest -q -n 8 --dist worksteal",
    f"101 100 {ME} /opt/homebrew/Python -u -c import sys;exec(eval(sys.stdin.readline()))",
    f"102 101 {ME} /Applications/LibreOffice.app/Contents/MacOS/soffice --headless --convert-to pdf",
    f"200 1 {ME} /Applications/wpsoffice.app/Contents/MacOS/wpsoffice",
    f"201 1 {ME} /Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    f"202 1 {ME} /Users/x/.local/bin/claude --model opus",
    f"300 1 0 /usr/bin/python3 -m pytest",
    f"400 1 {ME} /x/.venv/lib/python3.14/site-packages/playwright/driver/node cli.js run-driver",
    f"500 1 {ME} /opt/homebrew/bin/python3 -m unittest discover -s tests -t .",
    f"600 1 {ME} node /x/node_modules/.bin/vitest run",
    f"700 1 {ME} /Applications/Visual Studio Code.app/x/copilot-runtime --headless --stdio",
    f"701 1 {ME} /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --headless=new --remote-debugging-port=9222",
])


class PickTest(unittest.TestCase):
    def test_heavy_roots_and_their_children(self):
        self.assertEqual(g.pick(g.parse(PS), ME, me=999), {100, 101, 102, 400, 500, 701})

    def test_never_touches_self_or_other_users(self):
        got = g.pick(g.parse(PS), ME, me=100)
        self.assertNotIn(100, got)
        self.assertNotIn(300, g.pick(g.parse(PS), ME, me=999))


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = tmp / "heavy-guard.log"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_HEAVY_GUARD_LOG": str(self.log)}))
        self.calls = []

    def run_fake(self, cmd, **_):
        if cmd[0] == "ps":
            return subprocess.CompletedProcess(cmd, 0, self.ps, "")
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1 if cmd[-1] == "102" else 0, "", "boom")

    def test_each_process_lowered_once_and_failures_logged(self):
        guard = g.Guard(run=self.run_fake, me=999)
        self.ps = PS
        guard.scan()
        self.assertEqual(sorted(int(c[-1]) for c in self.calls), [100, 101, 102, 400, 500, 701])
        self.assertEqual(self.calls[0][:3], ["taskpolicy", "-b", "-p"])
        self.calls.clear()
        guard.scan()
        self.assertEqual(self.calls, [])
        text = self.log.read_text()
        self.assertIn("102", text)
        self.assertIn("rc=1", text)
        self.assertIn("boom", text)

    def test_garbled_ps_output_still_scanned(self):
        """回放：某个进程的命令行里有截断的汉字（0xe5），过去整个线程因解码错误退出。"""
        def run(cmd, **kw):
            if cmd[0] == "ps":
                code = f"import sys; sys.stdout.buffer.write(b'100 1 {ME} python3 -m pytest \\xe5\\n')"
                return subprocess.run([sys.executable, "-c", code], **kw)
            self.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        g.Guard(run=run, me=999).scan()
        self.assertEqual([c[-1] for c in self.calls], ["100"])

    def test_loop_survives_unexpected_error(self):
        """一轮里出任何错都只记日志，下一轮照常扫。"""
        guard = mock.Mock(run_id="r1")
        guard.scan.side_effect = [ValueError("坏数据"), None]
        with mock.patch.object(g, "_wake", mock.Mock(**{"wait.side_effect": [None, SystemExit]})), self.assertRaises(SystemExit):
            g._loop(guard)
        self.assertEqual(guard.scan.call_count, 2)
        self.assertIn("ValueError", self.log.read_text())

    def test_gone_pids_are_forgotten(self):
        guard = g.Guard(run=self.run_fake, me=999)
        self.ps = PS
        guard.scan()
        self.ps = ""
        guard.scan()
        self.assertEqual(guard.state, {})

    ORPHAN = f"800 1 {ME} /Applications/LibreOffice.app/Contents/MacOS/soffice --headless --convert-to txt:Text --outdir /x a.doc"

    def killed(self):
        return [c[-1] for c in self.calls if c[0] == "kill"]

    def test_orphan_office_convert_killed_after_limit(self):
        guard, now = g.Guard(run=self.run_fake, me=999, clock=lambda: now[0]), [0]
        self.ps = self.ORPHAN
        guard.scan()
        now[0] = g.ORPHAN_LIMIT - 1
        guard.scan()
        self.assertEqual(self.killed(), [])
        now[0] = g.ORPHAN_LIMIT
        guard.scan()
        self.assertEqual([c for c in self.calls if c[0] == "kill"], [["kill", "-9", "800"]])
        self.assertIn("kill -9 800 rc=0", self.log.read_text())

    def test_orphan_clock_restarts_when_pid_reused(self):
        guard, now = g.Guard(run=self.run_fake, me=999, clock=lambda: now[0]), [0]
        self.ps = self.ORPHAN
        guard.scan()
        self.ps = self.ORPHAN.replace("a.doc", "b.doc")
        now[0] = g.ORPHAN_LIMIT
        guard.scan()
        self.assertEqual(self.killed(), [])

    def test_never_kills_documents_others_or_supervised(self):
        soffice = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
        guard, now = g.Guard(run=self.run_fake, me=999, clock=lambda: now[0]), [0]
        self.ps = "\n".join([
            f"801 1 {ME} {soffice}",  # 用户正开着的窗口
            f"802 1 {ME} {soffice} /Users/x/合同.docx",
            f"803 1 {ME} {soffice} --headless --accept=socket,host=localhost,port=2002",  # 常驻服务
            f"804 900 {ME} {soffice} --headless --convert-to pdf a.doc",  # 还有父进程管着
            f"805 1 0 {soffice} --headless --convert-to pdf a.doc",  # 别的用户
            f"806 1 {ME} /bin/zsh -c {soffice} --headless --convert-to pdf a.doc",  # 只是命令里提到
        ])
        guard.scan()
        now[0] = g.ORPHAN_LIMIT * 10
        guard.scan()
        self.assertEqual(self.killed(), [])

    CHROME = (f"900 1 {ME} /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --disable-sync --headless --mute-audio"
              " --user-data-dir=/var/folders/x/T/playwright_chromiumdev_profile-8w57Fq --remote-debugging-pipe --no-startup-window")

    def chrome_after(self, ps, *seconds, pipe="p900\nf3\nn->(none)\nf4\nn->(none)\n"):
        """头一次看到后，在 seconds 各时刻再扫一轮；pipe 是 lsof 对控制通道的回答。"""
        def run(cmd, **_):
            if cmd[0] == "lsof":
                return subprocess.CompletedProcess(cmd, 0 if pipe else 1, pipe, "")
            return self.run_fake(cmd)
        guard, now = g.Guard(run=run, me=999, clock=lambda: now[0]), [0]
        self.ps = ps
        guard.scan()
        for now[0] in seconds:
            guard.scan()
        return [c[1:] for c in self.calls if c[0] == "kill"]

    def test_orphan_daily_chrome_closed(self):
        """回放：测试脚本到点被掐断，无窗口的日常 Chrome 没人关，点程序坞图标只会切到它，用户打不开 Chrome。"""
        self.assertEqual(self.chrome_after(self.CHROME, g.CHROME_LIMIT - 1), [])
        self.assertEqual(self.chrome_after(self.CHROME, g.CHROME_LIMIT), [["-TERM", "900"]])
        self.assertIn("kill -TERM 900 rc=0", self.log.read_text())

    def test_stubborn_orphan_chrome_killed_hard(self):
        start = g.CHROME_LIMIT
        self.assertEqual(self.chrome_after(self.CHROME, start, start + 5, start + g.CHROME_GRACE), [["-TERM", "900"], ["-9", "900"]])

    def test_first_signal_is_always_gentle(self):
        """扫描停过很久再恢复，也先 TERM，不直接强杀。"""
        self.assertEqual(self.chrome_after(self.CHROME, g.CHROME_LIMIT * 100), [["-TERM", "900"]])

    def test_never_closes_chrome_in_use(self):
        exe = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        for ps in (f"901 1 {ME} {exe}",  # 用户的日常 Chrome
                   f"902 1 {ME} {exe} --user-data-dir=/Users/x/.local/share/app-profile/chrome --no-first-run",  # 独立资料夹 Chrome
                   self.CHROME.replace(" --headless", ""),  # 开着窗口的自动化
                   self.CHROME.replace("900 1 ", "900 77 "),  # 测试还在跑，有父进程
                   self.CHROME.replace(f" {ME} ", " 0 "),  # 别的用户
                   self.CHROME.replace("/var/folders/x/T/playwright_chromiumdev_profile-8w57Fq", "/Users/x/profile"),
                   self.CHROME.replace(exe, f"/bin/zsh -c {exe}")):  # 只是命令里提到
            self.assertEqual(self.chrome_after(ps, g.CHROME_LIMIT * 10), [], ps)

    def test_chrome_kept_unless_control_pipe_is_closed(self):
        for pipe in ("p900\nf3\nn->0x1\nf4\nn->0x2\n", "p900\nf3\nn->(none)\nf4\nn->0x2\n", "p900\nf3\nn->(none)\n", ""):
            self.assertEqual(self.chrome_after(self.CHROME, g.CHROME_LIMIT * 10, pipe=pipe), [], pipe)

    def test_switch_off_by_env(self):
        with mock.patch.dict(os.environ, {"TOWER_HEAVY_GUARD": "0"}):
            self.assertFalse(g.start())


if __name__ == "__main__":
    unittest.main()
