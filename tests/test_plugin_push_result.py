"""后台任务推手机要拿到真结果；Windows 分担在没有看板搜索路径的进程里也要能用。"""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import tests.test_mirror_server  # noqa: F401 先把脚本目录放进搜索路径
import tower_plugins.notify.tg_bark as tg_bark
from tower_plugins.voice.talk import voice_review
from tests.feature_file import plugin
nightly_test = plugin('nightly', 'nightly_test')

ROOT = Path(__file__).resolve().parents[1]


class Push(unittest.TestCase):
    def test_only_a_real_delivery_counts(self):
        for push in (*([nightly_test.to_phone] if nightly_test else []), voice_review.to_phone):
            if nightly_test:
                self.enterContext(mock.patch.object(nightly_test, "PHONE_WAITS", ()))  # 不真等重试
            for got, want in ((True, True), (False, False), (None, False)):  # None：类别关了或没配
                with mock.patch.object(tg_bark, "notify", return_value=got) as sent:
                    self.assertIs(push("出错了"), want)
                self.assertEqual(sent.call_args.args[2], "nightly")
                self.assertEqual(sent.call_args.args[4], tg_bark.PATIENT_TIMEOUT)


class Offload(unittest.TestCase):
    def test_works_without_the_board_search_path(self):
        code = ("import tower_app.features.coordination.heavy_gate; from tower_app.features.web.core import mirror_plugins as m;"
                "from tower_plugins.remote_test import win_lane; win_lane.offload = lambda argv, **k: (['here'], {});"
                "print(m.ask('offload.run', ['x'], 'personal', False, print))")
        got = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.stdout.strip(), "(['here'], {})", got.stderr)


if __name__ == "__main__":
    unittest.main()
