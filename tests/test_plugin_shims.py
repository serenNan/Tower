"""旧路径转接：直接按老命令行跑，要落到跟原脚本一样的入口，参数一个不丢。"""
import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))


def run(name, *argv):
    with mock.patch.object(sys, "argv", [name, *argv]):
        try:
            runpy.run_path(str(SCRIPTS / name), run_name="__main__")
        except SystemExit as exc:
            return exc.code
    return 0


class ShimTests(unittest.TestCase):
    def setUp(self):
        self.on = self.enterContext(mock.patch("tower_app.features.web.core.mirror_features.enabled", return_value=True))
        self.enterContext(mock.patch("tower_app.features.web.core.fail_log.watch"))

    def test_topic_push_keeps_arguments(self):
        import tower_plugins.telegram.tg_topic_push as impl
        with mock.patch.object(impl, "_dispatch", return_value=None) as got:
            for argv in (["--pane", "w1:p1"], ["--runtime", "codex"], []):
                self.assertFalse(run("tg_topic_push.py", *argv))
                got.assert_called_with(argv)
            self.on.return_value = False
            got.reset_mock()
            self.assertFalse(run("tg_topic_push.py", "--pane", "w1:p1"))
            got.assert_not_called()

    def test_bark_cli_runs(self):
        import tower_plugins.notify.tg_bark as impl
        with mock.patch.object(impl, "notify") as got:
            self.assertFalse(run("tg_bark.py", "标题", "正文"))
            got.assert_called_once_with("标题", "正文")
            self.on.return_value = False
            self.assertFalse(run("tg_bark.py", "标题", "正文"))
            got.assert_called_once()


if __name__ == "__main__":
    unittest.main()
