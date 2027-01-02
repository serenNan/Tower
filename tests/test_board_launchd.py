"""tg_board_tick.sh 定时任务及其 launchd 配置的单测。
tick 脚本：真跑 sh 脚本，用 HUB_BOARD_PY / TG_BOARD_SH / HUB_CTX_GUARD_PY / TG_BOARD_LOG
四个环境变量注入假子脚本和隔离日志路径，全程零真实 hub_board.py / hub_ctx_guard.py 调用、
零真实 Telegram Bot API 调用、零真实 /compact。除了专门测守卫行为的用例外，其余用例一律
注入一个什么都不做的假 guard，避免误跑真实 hub_ctx_guard.py。
plist：把仓库里的模板按假 HOME/REPO 渲染后用系统 plutil 校验并解析（只读，不碰 ~/Library/LaunchAgents/）。
install/uninstall 脚本：只做 `sh -n` 语法检查，绝不真跑（不真装 launchd）。
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.plist_render_helper import FAKE_HOME, FAKE_REPO, _mod as _render_plist

REPO = Path(__file__).resolve().parents[1]
TICK = REPO / "skills/central-hub/scripts/tg_board_tick.sh"
INSTALL = REPO / "skills/central-hub/scripts/install_board_launchd.sh"
UNINSTALL = REPO / "skills/central-hub/scripts/uninstall_board_launchd.sh"
PLIST = REPO / "skills/central-hub/templates/com.tower.tg-board.plist"

FAKE_HUB_BOARD_OK = """#!/usr/bin/env python3
import sys
print("BOARD TEXT")
print("hub_board stderr line", file=sys.stderr)
"""

FAKE_HUB_BOARD_FAIL = """#!/usr/bin/env python3
import sys
print("hub_board boom", file=sys.stderr)
sys.exit(3)
"""

FAKE_TG_BOARD_OK = """#!/bin/sh
cat >/dev/null
echo "tg_board stdout: sent"
echo "tg_board stderr line" >&2
exit 0
"""

FAKE_TG_BOARD_FAIL = """#!/bin/sh
cat >/dev/null
echo "tg_board failing" >&2
exit 1
"""

# 什么都不做的假守卫：除非某条测试专门验证守卫行为，一律用这个，绝不误跑真实
# hub_ctx_guard.py（那个脚本可能真的去扫台账、真的想发 /compact）。
FAKE_GUARD_NOOP = """#!/usr/bin/env python3
print("ctx-guard: 扫 0 条, 压 0 条")
"""

FAKE_GUARD_OK = """#!/usr/bin/env python3
import sys
print("ctx-guard: 扫 2 条, 压 1 条")
print("guard stderr line", file=sys.stderr)
"""

FAKE_GUARD_FAIL = """#!/usr/bin/env python3
import sys
print("guard boom", file=sys.stderr)
sys.exit(9)
"""


def _write_script(path: Path, content: str):
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def run_tick(hub_board: Path, tg_board: Path, log: Path, guard: Path = None, td: Path = None):
    """guard 缺省时自动用 td 下的 noop 假守卫，避免误跑真实 hub_ctx_guard.py。"""
    if guard is None:
        guard = td / "guard_noop.py"
        _write_script(guard, FAKE_GUARD_NOOP)
    env = {
        "HUB_BOARD_PY": str(hub_board),
        "TG_BOARD_SH": str(tg_board),
        "HUB_CTX_GUARD_PY": str(guard),
        "TG_BOARD_LOG": str(log),
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
    }
    return subprocess.run(["sh", str(TICK)], capture_output=True, text=True, env=env, check=False)


class TestTickHappyPath(unittest.TestCase):
    def test_exit_zero_and_log_appended_with_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            log = td / "tg-board.log"
            _write_script(hub_board, FAKE_HUB_BOARD_OK)
            _write_script(tg_board, FAKE_TG_BOARD_OK)

            result = run_tick(hub_board, tg_board, log, td=td)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(log.exists())
            lines = log.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines, "日志应有内容")
            for line in lines:
                # 每行形如 "YYYY-MM-DD HH:MM:SS <内容>"
                self.assertRegex(line, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ")
            joined = "\n".join(lines)
            self.assertIn("hub_board stderr line", joined)
            self.assertIn("tg_board stdout: sent", joined)
            self.assertIn("tg_board stderr line", joined)

    def test_second_run_appends_not_overwrites(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            log = td / "tg-board.log"
            _write_script(hub_board, FAKE_HUB_BOARD_OK)
            _write_script(tg_board, FAKE_TG_BOARD_OK)

            run_tick(hub_board, tg_board, log, td=td)
            first_count = len(log.read_text(encoding="utf-8").splitlines())
            run_tick(hub_board, tg_board, log, td=td)
            second_count = len(log.read_text(encoding="utf-8").splitlines())

            self.assertEqual(second_count, first_count * 2)


class TestTickFailurePropagation(unittest.TestCase):
    def test_hub_board_failure_makes_tick_nonzero_and_skips_tg_board(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            log = td / "tg-board.log"
            _write_script(hub_board, FAKE_HUB_BOARD_FAIL)
            _write_script(tg_board, FAKE_TG_BOARD_OK)

            result = run_tick(hub_board, tg_board, log, td=td)

            self.assertNotEqual(result.returncode, 0)
            text = log.read_text(encoding="utf-8")
            self.assertIn("hub_board boom", text)
            # hub_board 失败后不应再喂给 tg_board，tg_board 的输出不该出现
            self.assertNotIn("tg_board stdout", text)

    def test_tg_board_failure_makes_tick_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            log = td / "tg-board.log"
            _write_script(hub_board, FAKE_HUB_BOARD_OK)
            _write_script(tg_board, FAKE_TG_BOARD_FAIL)

            result = run_tick(hub_board, tg_board, log, td=td)

            self.assertNotEqual(result.returncode, 0)
            text = log.read_text(encoding="utf-8")
            self.assertIn("tg_board failing", text)


class TestTickLogTruncation(unittest.TestCase):
    def test_log_trimmed_to_last_500_lines(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            log = td / "tg-board.log"
            _write_script(hub_board, FAKE_HUB_BOARD_OK)
            _write_script(tg_board, FAKE_TG_BOARD_OK)
            log.write_text("".join(f"preexisting-line-{i}\n" for i in range(600)), encoding="utf-8")

            result = run_tick(hub_board, tg_board, log, td=td)

            self.assertEqual(result.returncode, 0, result.stderr)
            lines = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 500)
            # 截掉的是最旧的行：600 条旧行 + 本次新写的行 > 500，最早的必然被截掉，
            # 保留的第一行仍应是某条旧行（时间戳前缀之后跟着 preexisting-line-）。
            self.assertRegex(lines[0], r"preexisting-line-\d+$")
            self.assertNotIn("preexisting-line-0\n", log.read_text(encoding="utf-8"))
            joined = "\n".join(lines)
            self.assertIn("tg_board stdout: sent", joined)


class TestTickCtxGuard(unittest.TestCase):
    """守卫是兜底功能：正常时输出进日志；失败时只记一行，绝不拖累 tick 的整体退出码。"""

    def test_guard_runs_and_its_output_is_logged_with_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            guard = td / "guard.py"
            log = td / "tg-board.log"
            _write_script(hub_board, FAKE_HUB_BOARD_OK)
            _write_script(tg_board, FAKE_TG_BOARD_OK)
            _write_script(guard, FAKE_GUARD_OK)

            result = run_tick(hub_board, tg_board, log, guard=guard, td=td)

            self.assertEqual(result.returncode, 0, result.stderr)
            lines = log.read_text(encoding="utf-8").splitlines()
            guard_lines = [l for l in lines if "ctx-guard" in l or "guard stderr line" in l]
            self.assertTrue(guard_lines, "守卫输出应进日志")
            for line in guard_lines:
                self.assertRegex(line, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ")
            joined = "\n".join(lines)
            self.assertIn("ctx-guard: 扫 2 条, 压 1 条", joined)
            self.assertIn("guard stderr line", joined)

    def test_guard_failure_does_not_flip_tick_exit_code(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            guard = td / "guard.py"
            log = td / "tg-board.log"
            _write_script(hub_board, FAKE_HUB_BOARD_OK)
            _write_script(tg_board, FAKE_TG_BOARD_OK)
            _write_script(guard, FAKE_GUARD_FAIL)

            result = run_tick(hub_board, tg_board, log, guard=guard, td=td)

            # 守卫非 0 退出，但看板两步都成功——tick 整体仍应 exit 0。
            self.assertEqual(result.returncode, 0, result.stderr)
            text = log.read_text(encoding="utf-8")
            self.assertIn("guard boom", text)
            self.assertIn("hub_ctx_guard 非 0 退出", text)
            # 看板照常刷新，不受守卫失败影响
            self.assertIn("tg_board stdout: sent", text)

    def test_board_runs_before_guard(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            order = td / "order.txt"
            hub_board = td / "hub_board.py"
            tg_board = td / "tg_board.sh"
            guard = td / "guard.py"
            log = td / "tg-board.log"
            _write_script(hub_board, f"""#!/usr/bin/env python3
with open({str(order)!r}, "a") as f:
    f.write("board\\n")
print("BOARD TEXT")
""")
            _write_script(tg_board, "#!/bin/sh\ncat >/dev/null\necho tg_board_sent\n")
            _write_script(guard, f"""#!/usr/bin/env python3
with open({str(order)!r}, "a") as f:
    f.write("guard\\n")
print("ctx-guard: 扫 0 条, 压 0 条")
""")

            result = run_tick(hub_board, tg_board, log, guard=guard, td=td)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(order.read_text(encoding="utf-8").splitlines(), ["board", "guard"])


@unittest.skipUnless(shutil.which("plutil"), "plutil 仅 macOS 可用")
class TestPlistTemplate(unittest.TestCase):
    def _rendered(self):
        return _render_plist.render(PLIST.read_text(encoding="utf-8"), FAKE_HOME, FAKE_REPO)

    def test_plutil_lint_passes(self):
        result = subprocess.run(["plutil", "-lint", "-"], input=self._rendered(), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def _load(self):
        result = subprocess.run(["plutil", "-convert", "json", "-o", "-", "-"], input=self._rendered(),
                                 capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_label(self):
        self.assertEqual(self._load()["Label"], "com.tower.tg-board")

    def test_start_interval_is_60(self):
        self.assertEqual(self._load()["StartInterval"], 60)

    def test_run_at_load_is_true(self):
        self.assertIs(self._load()["RunAtLoad"], True)

    def test_path_includes_homebrew_and_local_bin(self):
        path = self._load()["EnvironmentVariables"]["PATH"]
        self.assertIn("/opt/homebrew/bin", path.split(":"))
        self.assertIn(f"{FAKE_HOME}/.local/bin", path.split(":"))

    def test_program_arguments_call_tick_script_by_absolute_path(self):
        args = self._load()["ProgramArguments"]
        self.assertIn(f"{FAKE_REPO}/skills/central-hub/scripts/tg_board_tick.sh",
                      args)


class TestInstallUninstallSyntaxOnly(unittest.TestCase):
    """只做语法检查，绝不真跑（不真装/卸 launchd）。"""

    def test_install_script_syntax(self):
        result = subprocess.run(["sh", "-n", str(INSTALL)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_uninstall_script_syntax(self):
        result = subprocess.run(["sh", "-n", str(UNINSTALL)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
