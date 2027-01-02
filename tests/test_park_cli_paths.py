"""停放提交/继续时发给 agent 的命令里，park_receipt_cli.py 的路径必须真实存在（模块搬进 features 后相对路径曾失效）。"""
import os
import shlex
from tests.park_self_fixture import SelfFixture, ps, PARK_ID


def _scripts(command):
    return [t for t in shlex.split(command) if t.endswith('park_receipt_cli.py')]


class ReceiptCliPathTest(SelfFixture):
    def test_continue_command_script_exists(self):
        import tower_plugins.parking.park_submit as park_submit
        found = _scripts(park_submit.continue_command(PARK_ID, '1', 'abc'))
        self.assertEqual(len(found), 1)
        self.assertTrue(os.path.exists(found[0]), found[0])

    def test_prompt_submit_command_script_exists(self):
        import tower_plugins.parking.park_prompt as park_prompt
        ps.write(self.meta, '未提交')
        found = [t for line in park_prompt.text(PARK_ID).splitlines() for t in _scripts_in(line)]
        self.assertTrue(found)
        for path in found:
            self.assertTrue(os.path.exists(path), path)


def _scripts_in(line):
    try:
        return _scripts(line)
    except ValueError:
        return [t.strip('`"\'，。；') for t in line.split() if t.strip('`"\'，。；').endswith('park_receipt_cli.py')]
