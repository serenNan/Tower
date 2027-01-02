"""统一失败日志：外部命令、网页请求、被接住的异常都要留一行；不带参数值和正文，不刷屏，写不了也不影响业务。"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.core import fail_log  # noqa: E402


class FailLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_LOG_DIR": str(self.dir), "TOWER_PREVIEW": ""}))
        self.enterContext(mock.patch.object(fail_log, "_seen", {}))
        self.enterContext(mock.patch.object(fail_log, "_service", "测试服务"))
        self.enterContext(mock.patch.object(subprocess, "run", subprocess.run))  # watch() 换掉的，用完还原

    def text(self):
        p = self.dir / "failures.log"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def sh(self, code, **kw):
        return subprocess.run([sys.executable, "-c", code], **kw)

    def test_failed_command_leaves_place_code_and_stderr(self):
        fail_log.watch()
        subprocess.run(["git", "-C", "/没有这个目录", "status"], capture_output=True)
        line = self.text()
        self.assertIn("测试服务[", line)
        self.assertIn("tests/test_fail_log.py:", line)
        self.assertIn("命令 git status 退出码 128：cannot change to\n", line)

    def test_result_and_exception_still_reach_the_caller(self):
        fail_log.watch()
        self.assertEqual(self.sh("print('好')", capture_output=True, text=True).stdout, "好\n")
        with self.assertRaises(subprocess.CalledProcessError):
            self.sh("import sys; sys.exit(4)", check=True)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.sh("import time; time.sleep(9)", timeout=0.2)
        with self.assertRaises(FileNotFoundError):
            subprocess.run(["没有这个命令"])
        with self.assertRaises(subprocess.CalledProcessError):
            subprocess.check_output([sys.executable, "-c", "import sys; sys.exit(5)"])
        for want in ("退出码 4", "超时 0.2 秒", "起不来 FileNotFoundError", "退出码 5"):
            self.assertIn(want, self.text())
        self.assertEqual(self.text().count("tests/test_fail_log.py:"), 4)

    def test_one_failure_is_not_logged_twice(self):
        fail_log.watch()
        try:
            subprocess.run(["没有这个命令"])
        except Exception:
            fail_log.note()
        self.assertEqual(self.text().count("\n"), 1)

    def test_plain_no_answer_and_success_are_not_failures(self):
        fail_log.watch()
        self.sh("import sys; sys.exit(1)", capture_output=True)
        self.sh("pass")
        self.assertEqual(self.text(), "")

    def test_branch_never_pushed_is_not_a_failure(self):
        """看板每轮都问「比远端多几个提交」，没推送过的分支 git 回 128，属于正常回答。"""
        line = "fatal: no upstream configured for branch 'secretword'\n"
        for err in (line, line.encode()):
            fail_log._command(["git", "rev-list", "x"], 128, err)
            fail_log._command(["git", "-C", "/x", "rev-parse", "x"], 128, err)
        self.assertEqual(self.text(), "")
        # 换个命令、换个退出码、还夹着别的错，都是真失败
        fail_log._command(["git", "push"], 128, line)
        fail_log._command(["git", "rev-list", "x"], 129, line)
        fail_log._command(["git", "rev-list", "x"], 128, line + "fatal: permission denied\n")
        fail_log._command(["git", "rev-parse", "x"], 128, "error: index.lock\n" + line)
        self.assertEqual([ln.split("命令 ")[1] for ln in self.text().splitlines()],
                         ["git push 退出码 128：no upstream configured", "git rev-list 退出码 129：no upstream configured",
                          "git rev-list 退出码 128：permission denied", "git rev-parse 退出码 128：index.lock"])

    def test_argument_values_never_reach_the_log(self):
        outside = self.dir / "secretword.py"
        outside.touch()
        cases = {
            ("herdr", "pane", "send-text", "w3J:p1", "客户电话"): "herdr pane send-text",
            ("herdr", "agent", "prompt", "hunter", "yes"): "herdr agent prompt",
            ("herdr", "notify", "secretword"): "herdr notify",
            ("herdr", "pane", "secretword"): "herdr pane _",
            ("git", "-C", "/a/b", "rev-parse", "--show-toplevel"): "git rev-parse",
            ("git", "--git-dir", "secretword", "--work-tree=/x", "status"): "git status",
            ("git", "--new-option", "secretword", "status"): "git _",
            ("git", "commit", "-m", "secretword"): "git commit",
            ("/usr/bin/security", "find", "-w", "secretword"): "security",
            ("claude", "-p", "secretword"): "claude",
            (sys.executable, "-c", "secretword"): os.path.basename(sys.executable),
            ("python3", "secretword.py"): "python3",
            ("python3", str(Path(fail_log.ROOT) / "tower_app/tasks.py"), "note", "secretword"): "python3 tasks.py",
            ("python3", "-m", "tower_app.tasks", "note", "secretword"): "python3 tasks.py",
            ("python3", str(outside)): "python3",  # 仓库外真有这个文件，名字也不写
            ("python3", os.path.relpath(outside, fail_log.ROOT)): "python3",
            "echo secretword | cat": "shell 命令",
        }
        for argv, want in cases.items():
            with self.subTest(argv=argv):
                self.assertEqual(fail_log._program(argv), want)

    def test_stderr_is_never_copied(self):
        cases = {
            "error: pathspec 'secretword' did not match any file(s)": "did not match any",
            "fatal: ambiguous argument secretword": "ambiguous argument",
            "cannot deliver secretword 客户电话": "有报错 30 字，内容不记",
            "token=abcd1234 failed": "有报错 21 字，内容不记",
            '{"error":{"code":"pane_not_found","message":"secretword"}}': "pane_not_found",
            '{"error":{"code":"secretword","message":"x"}}': "有报错 45 字，内容不记",
            'Traceback (most recent call last):\n  File "a.py"\n\x1b[1;35mValueError\x1b[0m: 第一行\nsecretword': "ValueError",
        }
        for err, want in cases.items():
            for raw in (err, err.encode()):
                with self.subTest(err=raw):
                    self.assertEqual(fail_log._stderr(raw), want)

    def test_exception_text_is_never_copied(self):
        class Odd(TypeError):
            pass
        cases = [(RuntimeError("secretword"), "RuntimeError"), (TypeError("secretword"), "TypeError"), (Odd("secretword"), "Odd"),
                 (OSError("secretword"), "OSError"), (OSError(28, "secretword", "secretword"), "OSError: " + os.strerror(28)),
                 (sqlite3.OperationalError("secretword"), "OperationalError"),
                 (json.JSONDecodeError("secretword", "secretword", 3), "JSONDecodeError: 第 1 行第 4 列"),
                 (subprocess.CalledProcessError(2, ["x", "secretword"]), "CalledProcessError")]
        for exc, want in cases:
            with self.subTest(exc=type(exc).__name__), mock.patch.object(fail_log, "_seen", {}):
                (self.dir / "failures.log").unlink(missing_ok=True)
                try:
                    raise exc
                except Exception:
                    fail_log.note()
                self.assertIn(f"test_exception_text_is_never_copied {want} ← ", self.text())
                self.assertNotIn("secretword", self.text())

    def test_different_exit_codes_are_not_folded(self):
        for code in (2, 128, 2):
            fail_log._command(["git", "status"], code, "")
        self.assertEqual([ln.rsplit(" ", 1)[1] for ln in self.text().splitlines()], ["2", "128"])

    def test_swallowed_exception_shows_both_places(self):
        def broken():
            return undefined_name  # noqa: F821
        try:
            broken()
        except Exception:
            fail_log.note("算额度")
        line = self.text()
        self.assertIn("算额度 NameError", line)
        self.assertIn("test_swallowed_exception_shows_both_places", line)
        self.assertRegex(line, r"← tests/test_fail_log\.py:\d+ broken")
        fail_log.note()  # 不在 except 里：什么都不记
        self.assertEqual(self.text(), line)

    def test_same_failure_is_folded_and_counted(self):
        def once():
            try:
                raise ValueError("端口 8792 没开")
            except ValueError:
                fail_log.note()
        with mock.patch.object(fail_log.time, "monotonic", return_value=1000.0) as clock:
            for _ in range(5):
                once()
            self.assertEqual(self.text().count("\n"), 1)
            clock.return_value += fail_log.GAP
            once()
        self.assertEqual(self.text().count("\n"), 2)
        self.assertIn("之前还有 4 次", self.text())

    def test_http_keeps_our_own_wording_only(self):
        import mirror_server  # noqa: F401  提示语要在已加载的源码里找得到
        from tower_app.features.web.chat import mirror_send  # noqa: F401
        from tower_plugins.machine import mirror_perf_actions  # noqa: F401
        sig = "9f" * 32
        busy = "会话在等确认，先到 Mac 上处理"
        cases = [
            (("POST", "/s/w3J:p1/send", 409, json.dumps({"error": busy}).encode()), f"POST /s/w3J:p1/send 409 {busy}"),
            (("POST", "/s/w3J%3Ap1/send", 409, json.dumps({"error": busy})), f"POST /s/w3J:p1/send 409 {busy}"),  # 用户点的每次都记
            (("GET", f"/s/w3J:p1/{sig}/%E6%8A%A5%E4%BB%B7.xlsx?sig={sig}", 403, "bad token"), "GET /s/w3J:p1/_/_ 403 bad token"),
            (("GET", "/share/secretword/m", 503, "secretword"), "GET /share/_ 503"),
            (("GET", "/s/secretword", 500, "<html>secretword</html>"), "GET /s/_ 500"),
            (("POST", "/todo", 400, json.dumps({"error": "客户电话 secretword"})), "POST /todo 400"),
            (("POST", "/todo", 400, json.dumps({"error": "不支持的操作：客户电话"})), "POST /todo 400 不支持的操作"),
            (("POST", "/todo", 400, json.dumps({"error": "Command '['herdr', 'agent', '客户电话']' timed out"})), "POST /todo 400"),
            (("POST", "/todo", 400, "[1]"), "POST /todo 400"),
        ]
        for args, _ in cases:
            fail_log.http(*args)
        fail_log.http("GET", "/x", 404, "not found")
        fail_log.http("GET", "/b", 200, "ok")
        self.assertEqual([ln.split("] ", 1)[1] for ln in self.text().splitlines()], [want for _, want in cases])

    def test_wording_is_recognized_once_its_code_is_loaded(self):
        """功能用到才加载：加载前没认出来的提示语和页面路径，加载后要能认出来，不能一直记成没认出。"""
        (self.dir / "later.py").write_text('PAGE, WHY = "/later-page", "晚加载的提示"\n', encoding="utf-8")
        later = types.ModuleType("later_loaded")
        later.__file__ = str(self.dir / "later.py")
        with mock.patch.object(fail_log, "ROOT", str(self.dir) + os.sep), mock.patch.object(fail_log, "_src", {}):
            with mock.patch.dict(sys.modules, early_loaded=types.ModuleType("early_loaded")):
                fail_log.http("POST", "/later-page", 403, "晚加载的提示")
            with mock.patch.dict(sys.modules, later_loaded=later):  # 走一个来一个，模块总数没变也要重认
                fail_log.http("POST", "/later-page", 403, "晚加载的提示")
        self.assertEqual([ln.split("] ", 1)[1] for ln in self.text().splitlines()], ["POST /_ 403", "POST /later-page 403 晚加载的提示"])

    def test_file_is_bounded(self):
        with mock.patch.object(fail_log, "MAX", 200):
            for n in range(30):
                fail_log._write(f"处{chr(65 + n)}", "x" * 40)
        self.assertLess((self.dir / "failures.log").stat().st_size, 400)
        self.assertEqual({p.name for p in self.dir.iterdir()}, {"failures.log", "failures.log.1", "failures.log.lock"})

    def test_late_rotation_does_not_clobber_the_old_copy(self):
        """两个进程都看到「超了」：后拿到锁的那个必须重新看大小，不然会把刚存的旧档冲掉。"""
        p = self.dir / "failures.log"
        p.write_text("旧" * 200, encoding="utf-8")
        real = fail_log.fcntl.flock

        def someone_else_first(f, op):
            real(f, op)
            p.replace(self.dir / "failures.log.1")
            p.write_text("新\n", encoding="utf-8")
        with mock.patch.object(fail_log, "MAX", 100), mock.patch.object(fail_log.fcntl, "flock", someone_else_first):
            fail_log._rotate(p)
        self.assertEqual(p.read_text(encoding="utf-8"), "新\n")
        self.assertTrue((self.dir / "failures.log.1").read_text(encoding="utf-8").startswith("旧"))

    def test_file_vanishing_while_checking_size_still_writes(self):
        real = Path.stat
        self.dir.joinpath("failures.log").write_text("旧\n", encoding="utf-8")

        def gone(p, **kw):
            if p.name == "failures.log":
                raise FileNotFoundError(2, "刚被换走")
            return real(p, **kw)
        with mock.patch.object(Path, "stat", gone):
            fail_log._write("处A", "错")
        self.assertIn("处A 错", self.text())

    def test_processes_rotating_together_lose_nothing(self):
        code = ("import sys; from tower_app.features.web.core import fail_log; fail_log.MAX = 10000\n"
                "for n in range(60): fail_log._write(f'处{sys.argv[1]}-{n:03d}', '错' * 20, every=True)")
        ps = [subprocess.Popen([sys.executable, "-c", code, c], cwd=fail_log.ROOT) for c in "abc"]
        self.assertEqual([p.wait(60) for p in ps], [0, 0, 0])
        lines = [ln for f in ("failures.log.1", "failures.log") for ln in (self.dir / f).read_text(encoding="utf-8").splitlines()]
        self.assertTrue(all(ln.endswith("错" * 20) for ln in lines))
        self.assertEqual(sorted(ln.split("处")[1][:5] for ln in lines), [f"{c}-{n:03d}" for c in "abc" for n in range(60)])

    def test_unwritable_log_never_breaks_business(self):
        os.environ["TOWER_LOG_DIR"] = str(self.dir / "没有这个目录")
        fail_log.watch()
        self.assertEqual(self.sh("import sys; sys.exit(3)").returncode, 3)

    def test_failure_not_written_is_tried_again(self):
        p, later = self.dir / "failures.log", self.dir / "放一边"
        p.mkdir()  # 占住位置，写不进去
        fail_log.http("GET", "/b", 500, "")
        p.rename(later)
        fail_log.http("GET", "/b", 500, "")
        fail_log.http("GET", "/b", 500, "")
        self.assertEqual(self.text().count("\n"), 1)

    def test_logger_bug_never_reaches_the_except_block(self):
        with mock.patch.object(fail_log, "path", side_effect=ImportError("半途导入")):
            try:
                raise ValueError("业务错")
            except ValueError:
                fail_log.note()
            fail_log.http("POST", "/x", 500, "错")
            fail_log.watch()
            self.assertEqual(self.sh("import sys; sys.exit('坏了')", stderr=subprocess.PIPE).returncode, 1)

    def test_preview_copy_writes_nothing(self):
        os.environ["TOWER_PREVIEW"] = "1"
        fail_log.http("POST", "/todo", 403, "preview")
        self.assertEqual(self.text(), "")

    def test_threads_do_not_lose_or_mix_lines(self):
        ts = [threading.Thread(target=fail_log._write, args=(f"处{chr(65 + n)}", "错")) for n in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(ln.split("] ")[1] for ln in self.text().splitlines()),
                         sorted(f"处{chr(65 + n)} 错" for n in range(20)))


class EntryPointsTest(unittest.TestCase):
    """入口有的被钩子、launchd 按文件路径单独拉起：换个目录、没有 PYTHONPATH 也得走到留痕那一步，否则整条钩子哑掉。"""
    ROOT = Path(__file__).resolve().parents[1]

    def entries(self):
        """能按路径直接跑的：自己会找仓库根的，或除了留痕没有别的包内顶层导入的。"""
        for pattern in ("*.py", "bin/*.py", "tower_plugins/**/*.py", "skills/central-hub/scripts/*.py", "tools/workbuddy/*.py", "tower_app/**/*.py"):
            for p in sorted(self.ROOT.glob(pattern)):
                text = p.read_text(encoding="utf-8")
                if "import fail_log" not in text or "__main__" not in text:
                    continue
                if re.search(r"^from \.", text, re.M):
                    continue  # 包内相对导入，只能 python -m 跑
                packaged = re.search(r"^(?:from tower_app(?!\.features\.web\.core import fail_log\s*(?:#.*)?$)|import tower_app)", text, re.M)
                if p.parent == self.ROOT or "sys.path" in text or not packaged:
                    yield p

    def test_scripts_still_start_by_path(self):
        entries = list(self.entries())
        self.assertGreater(len(entries), 30)
        # 跑到入口块里接上留痕为止：watch 一被叫到就退出，不执行真正的业务
        probe = ("import builtins, os, runpy, sys; p = sys.argv[1]; sys.path[0] = os.path.dirname(p); sys.argv = [p]\n"
                 "real = builtins.__import__\n"
                 "def hook(name, *a, **k):\n"
                 "    m = real(name, *a, **k)\n"
                 "    f = sys.modules.get('tower_app.features.web.core.fail_log')\n"
                 "    if f and hasattr(f, 'watch'): f.watch = lambda *x: os._exit(0)\n"
                 "    return m\n"
                 "builtins.__import__ = hook\n"
                 "main = 'fail_log.watch(' in open(p, encoding='utf-8').read()\n"
                 "runpy.run_path(p, run_name='__main__' if main else 'probe')\n"
                 "sys.exit('没走到接留痕那一步' if main else 0)")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "HERDR_PANE_ID")}
        with ThreadPoolExecutor(4) as pool:  # 每个脚本一个进程，才不会互相借到路径
            got = list(pool.map(lambda p: subprocess.run([sys.executable, "-W", "ignore", "-c", probe, str(p)], cwd="/", env=env,
                                                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60), entries))
        self.assertEqual([(p.name, r.stderr[-300:]) for p, r in zip(entries, got) if r.returncode], [])

    def test_message_services_are_wired_the_way_hosts_start_them(self):
        """各家宿主用 python -c 导入 main 来启动（写法取自安装清单），不走入口块。"""
        items = json.loads((self.ROOT / "tower_app/features/sessions/setup/setup_items.json").read_text(encoding="utf-8"))["items"]
        real = next(i["server"]["args"][1] for i in items if "server" in i)
        self.assertIn("from tower_app.tower_mcp import main", real)
        for module in ("tower_mcp", "agent_message_mcp", "goal_mcp", "todo_mcp"):  # 后三个是旧写法，已开的会话还在用
            code = real.replace("{repo}", str(self.ROOT)).replace("tower_mcp", module)
            probe = (f"import os, sys; sys.path.insert(0, {str(self.ROOT)!r}); from tower_app.features.web.core import fail_log; "
                     "fail_log.watch = lambda *a: os._exit(42); " + code)
            with self.subTest(module=module):
                r = subprocess.run([sys.executable, "-W", "ignore", "-c", probe], cwd="/", stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 42, r.stderr[-300:])

    def test_command_line_entries_are_wired(self):
        for name in ("bin/msg.py", "bin/ctx.py", "bin/status.py", "tower_app/tasks.py",
                     "skills/central-hub/scripts/mirror_server.py", "skills/central-hub/scripts/auto_notify.py"):
            with self.subTest(name=name):
                self.assertIn("fail_log.watch(", (self.ROOT / name).read_text(encoding="utf-8").split("__main__")[-1])


if __name__ == "__main__":
    unittest.main()
