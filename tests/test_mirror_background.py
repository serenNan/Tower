"""长命令识别、只读缓存与转后台路由；herdr 全部 mock。"""
import concurrent.futures
import threading
import unittest
from unittest import mock

from tests import test_mirror_remote as R
import tower_app.features.web.core.mirror_approve as appr
import tower_app.features.web.chat.mirror_background as bg
import tower_plugins.ai_claude.background as cbg

PANE = {"id": "w1:p1", "agent": "claude", "status": "在跑"}
SCREEN = "● Running python3 long.py… · 1m 53s\n  ⎿ $ python3 long.py --full\n    second line\n    (ctrl+b to run in background)\n"


class TestFooter(unittest.TestCase):
    def test_counts_from_terminal_footer(self):
        screen = "hello 3 agents in chat\n" + "─" * 20 + "\n❯ \n" + "─" * 20 + "\n  [Sonnet 5.5] │ Tower\n  ⏵⏵ bypass permissions on · 1 shell · ← 3 agents"
        self.assertEqual(cbg.footer_counts(screen), {"shells": 1, "agents": 3})
        self.assertEqual(cbg.footer_counts("  ⏵⏵ bypass permissions on · 2 shells"), {"shells": 2, "agents": 0})
        self.assertEqual(cbg.footer_counts("  ⏵⏵ bypass permissions on · ← 1 agent"), {"shells": 0, "agents": 1})

    def test_chat_text_and_missing_screen_do_not_count(self):
        self.assertIsNone(cbg.footer_counts("我们有 3 agents 在跑\n" + "\n" * 8 + "❯ \n  ⏵⏵ bypass permissions on"))
        self.assertIsNone(cbg.footer_counts(None))
        self.assertIsNone(cbg.footer_counts(""))


class TestBackgroundParse(unittest.TestCase):
    def test_complete_command_first_line_beats_truncated_header(self):
        self.assertEqual(cbg.parse(SCREEN), {"command": "python3 long.py --full", "elapsed": "1m 53s"})

    def test_new_terminal_format_time_ellipsis_and_trailing_elapsed(self):
        """新版终端：「Running 1 shell command · 4m 20s…」时长带省略号、命令行末尾带「(4m 20s)」，没有前导圆点。"""
        screen = ('  Running 1 shell command · 4m 20s…\n'
                  '  ⎿  $ python3 -m unittest discover -s tests -t . -p "test_mirror*.py" 2>&1 | tail -4 (4m 20s)\n'
                  '     (ctrl+b to run in background)\n')
        self.assertEqual(cbg.parse(screen), {"command": 'python3 -m unittest discover -s tests -t . -p "test_mirror*.py" 2>&1 | tail -4',
                                            "elapsed": "4m 20s"})
        self.assertEqual(cbg.parse("Running 2 shell commands · 1h 2m 3s...\n(ctrl+b to run in background)")["elapsed"], "1h 2m 3s")

    def test_header_fallback_and_duration_formats(self):
        for elapsed in ("2s", "1.5s", "1m", "1h 2m 3s", "2h", "01:53", "1:02:03"):
            screen = f"● Running npm test… · {elapsed}\n(ctrl+b to run in background)"
            self.assertEqual(cbg.parse(screen), {"command": "npm test", "elapsed": elapsed})

    def test_ansi_and_multiline_command(self):
        screen = "\x1b[32m" + SCREEN.replace("python3 long.py --full", "echo '<hello> & done'") + "\x1b[0m"
        self.assertEqual(cbg.parse(screen)["command"], "echo '<hello> & done'")
        self.assertEqual(cbg.parse("● Running first\n second · 2s\n(ctrl+b to run in background)"), None)

    def test_completed_block_after_hint_is_not_active(self):
        for tail in ("● Done\n❯ ", "⏺ Read(file)\n  ⎿ result", "\n● Bash(next)\n  ⎿ done"):
            self.assertIsNone(cbg.parse(SCREEN + tail), tail)

    def test_footer_input_after_hint_keeps_active_command(self):
        self.assertEqual(cbg.parse(SCREEN + "─" * 30 + "\n❯ draft\n" + "─" * 30),
                         {"command": "python3 long.py --full", "elapsed": "1m 53s"})

    def test_missing_or_stale_prompt_is_not_running(self):
        for screen in (None, "", SCREEN.split("(ctrl+b")[0], "(ctrl+b to run in background)",
                       "(ctrl+b to run in background)\n● Running x… · 2s", SCREEN.replace("1m 53s", "yesterday"),
                       "● Running old… · 2s\n● Read(file)\n(ctrl+b to run in background)",
                       SCREEN + "● Running new… · 2s\n", SCREEN.replace("Running", "Finished")):
            self.assertIsNone(cbg.parse(screen), screen)


class TestBackgroundState(unittest.TestCase):
    def test_only_working_claude_reads_cached_screen(self):
        with mock.patch.object(appr, "read_screen", return_value=SCREEN) as read:
            self.assertEqual(bg.state(PANE), {"command": "python3 long.py --full", "elapsed": "1m 53s"})
            read.assert_called_once_with("w1:p1", cached=True)
            read.reset_mock()
            for pane in ({**PANE, "agent": "codex"}, {**PANE, "status": "空闲"}, None):
                self.assertIsNone(bg.state(pane))
            read.assert_not_called()


class TestBackgroundAction(unittest.TestCase):
    def test_rechecks_inside_pane_lock_before_key(self):
        lock = mock.MagicMock()
        with mock.patch.object(cbg.mirror_draft, "pane_lock", return_value=lock) as get_lock, mock.patch.object(appr, "read_screen", return_value=SCREEN) as read, mock.patch.object(cbg.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            self.assertEqual(bg.background(PANE), (202, "已转后台"))
            get_lock.assert_called_once_with("w1:p1")
            lock.__enter__.assert_called_once()
            read.assert_called_once_with("w1:p1")
            run.assert_called_once_with(["herdr", "pane", "send-keys", "w1:p1", "ctrl+b"], capture_output=True, text=True, timeout=10)

    def test_rejects_missing_unsupported_and_ended(self):
        with mock.patch.object(appr, "read_screen", return_value="finished") as read, mock.patch.object(cbg.subprocess, "run") as run:
            self.assertEqual(bg.background(None)[0], 404)
            self.assertEqual(bg.background({**PANE, "agent": "codex"})[0], 403)
            self.assertEqual(bg.background({**PANE, "status": "空闲"}), (409, "命令已结束"))
            read.assert_not_called()
            self.assertEqual(bg.background(PANE), (409, "命令已结束"))
            run.assert_not_called()

    def test_success_invalidates_display_cache(self):
        appr._screen_cache["w1:p1"] = (0, SCREEN)
        self.addCleanup(appr._screen_cache.clear)
        with mock.patch.object(appr, "read_screen", return_value=SCREEN), mock.patch.object(cbg.subprocess, "run", return_value=mock.Mock(returncode=0)):
            self.assertEqual(bg.background(PANE)[0], 202)
        self.assertNotIn("w1:p1", appr._screen_cache)

    def test_herdr_failure(self):
        for result in (mock.Mock(returncode=1), OSError(), cbg.subprocess.TimeoutExpired("herdr", 10)):
            kw = {"side_effect": result} if isinstance(result, Exception) else {"return_value": result}
            with mock.patch.object(appr, "read_screen", return_value=SCREEN), mock.patch.object(cbg.subprocess, "run", **kw):
                self.assertEqual(bg.background(PANE)[0], 502)


class TestBackgroundScreenCache(unittest.TestCase):
    def setUp(self):
        appr._screen_cache.clear()
        self.addCleanup(appr._screen_cache.clear)

    def test_cached_read_reuses_fresh_and_expires(self):
        with mock.patch.object(appr.time, "monotonic", return_value=10) as clock, mock.patch.object(appr.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=SCREEN)) as run:
            self.assertEqual(appr.read_screen("cache:one"), SCREEN)
            self.assertEqual(appr.read_screen("cache:one", cached=True), SCREEN)
            self.assertEqual(run.call_count, 1)
            appr.read_screen("cache:one")
            self.assertEqual(run.call_count, 2)
            clock.return_value = 16
            appr.read_screen("cache:one", cached=True)
            self.assertEqual(run.call_count, 3)

    def test_cache_is_bounded_and_deduplicates_parallel_reads(self):
        entered, release = threading.Event(), threading.Event()
        def slow(*args, **kwargs):
            entered.set()
            release.wait(2)
            return mock.Mock(returncode=0, stdout=SCREEN)
        with mock.patch.object(appr.subprocess, "run", side_effect=slow) as run, concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(appr.read_screen, "cache:same", cached=True)
            self.assertTrue(entered.wait(1))
            two = pool.submit(appr.read_screen, "cache:same", cached=True)
            release.set()
            self.assertEqual(one.result(), two.result())
            self.assertEqual(run.call_count, 1)
        with mock.patch.object(appr.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="ok")):
            for n in range(150):
                appr.read_screen(f"cache:{n}", cached=True)
        self.assertLessEqual(len(appr._screen_cache), 128)


class TestBackgroundPost(R.Base):
    post = R.TestPost.post

    def setUp(self):
        super().setUp()
        self.csrf = R.srv.csrf(R.KEY)
        for patch in (mock.patch.object(R.srv.sess, "sessions", return_value=[("测试", [PANE])]),
                      mock.patch.object(appr, "read_screen", return_value=SCREEN),
                      mock.patch.object(cbg.subprocess, "run", return_value=mock.Mock(returncode=0))):
            obj = patch.start()
            self.addCleanup(patch.stop)
            self.run = obj
        self.path = "/s/w1%3Ap1/background"

    def test_valid_prompt_and_stale_prompt(self):
        self.assertEqual(self.post(self.path, ""), (202, "已转后台"))
        self.run.assert_called_once()
        with mock.patch.object(appr, "read_screen", return_value="done"):
            self.assertEqual(self.post(self.path, ""), (409, "命令已结束"))
        self.assertEqual(self.run.call_count, 1)

    def test_non_claude_and_csrf_and_body(self):
        with mock.patch.object(R.srv.sess, "sessions", return_value=[("测试", [{**PANE, "agent": "codex"}])]):
            self.assertEqual(self.post(self.path, "")[0], 403)
        for kwargs in ({"token": None}, {"token": "bad"}, {"origin": "http://evil.com"}):
            self.assertEqual(self.post(self.path, "", **kwargs)[0], 403)
        self.assertEqual(self.post(self.path, '{"key":"ctrl+b"}')[0], 400)
        self.assertEqual(self.post("/s/w9%3Ap9/background", "")[0], 404)
        self.run.assert_not_called()
