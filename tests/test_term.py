"""tower_app/term.py：_hd 把参数原样交给 herdr，并更新调用时间戳。不连真实 herdr。"""
import unittest
from unittest import mock

from tower_app import term


class HdTests(unittest.TestCase):
    def test_passes_args_and_timeout(self):
        with mock.patch.object(term.subprocess, "run") as run:
            r = term._hd("agent", "list", timeout=7)
        run.assert_called_once_with([term.HERDR, "agent", "list"],
                                    capture_output=True, text=True, timeout=7)
        self.assertIs(r, run.return_value)
        self.assertGreater(term._last_call[0], 0)


if __name__ == "__main__":
    unittest.main()
