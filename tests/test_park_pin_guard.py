"""停放侧测试的第二个隔离守卫：任何 tasks.py 子进程都不许起后台置顶刷新。

真事故形状（本轮实测）：`tasks.py add` 末尾 `_refresh_pin()` 在 TOWER_PIN_CMD 未设时会
Popen `pin-refresh`，那条链是 `hub_board.py` → `tasks.py sync`，而 sync 拿**真 herdr** 对账。
临时台账里刚分出来的新号在真 herdr 里当然没有对应 pane，于是当场被写成
`state=closed, closed_reason="pane gone"`，恢复链随即报「任务 #1 已关闭，不能当恢复目标」。
所以纪律不是「shell 前缀加 TOWER_PIN_CMD=」，而是写进 fixture：spawn 边界一律拒。

这里不为了复现真的去起 herdr/sync：守卫装在 `_refresh_pin` 的 Popen 出口，
断言两件事——(1) 每个会写台账的停放 fixture 都把 TOWER_PIN_CMD 固定成空串；
(2) 真把配置去掉时，Popen 会被守卫当场抓到（说明这条路径确实会 spawn），而不是静默跑起来。
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/central-hub/scripts'))
sys.path.insert(0, str(ROOT))

from tower_app import tasks

# 会经 tasks.py（进程内或子进程）写台账的停放 fixture
LEDGER_FIXTURES = (
    ('tests.test_park_p1_red', 'Env'),
    ('tests.test_park_p2_red', 'Base'),
    ('tests.test_park_chain', 'ChainTest'),
    ('tests.test_park_chain_steps', 'ChainTest'),
    ('tests.test_park_full_chain', 'FullChainTest'),
    ('tests.test_park_receipt', 'ReceiptTest'),
    ('tests.test_park_receipt_cli', 'ReceiptCliTest'),
    ('tests.test_park_resume_wire', 'PostResumeTest'),
    ('tests.test_park_routes', 'RouteTest'),
    ('tests.test_park_prepare', 'ParkPrepareTest'),
    ('tests.test_park_release', 'ParkReleaseTest'),
    ('tests.test_park_release_requeued', 'ParkResolvedTest'),
    ('tests.test_park_confirm', 'ParkConfirmTests'),
    ('tests.test_park_report', 'ParkReportTest'),
    ('tests.test_tasks_park', 'ParkTests'),
)

PANE = 'w3J:pGUARD'


class _SpawnSpy:
    """守卫：任何后台置顶刷新 Popen 都记下来并抛错——绝不真起进程（更不许真 herdr sync）。"""

    def __init__(self):
        self.spawns = []

    def __call__(self, cmd, **kw):
        self.spawns.append(list(cmd) if isinstance(cmd, (list, tuple)) else [str(cmd)])
        raise AssertionError(f'测试里起了后台置顶刷新：{self.spawns[-1]}')


class PinGuardTest(unittest.TestCase):
    def setUp(self):
        self._old_pin = os.environ.get('TOWER_PIN_CMD')

    def tearDown(self):
        if self._old_pin is None:
            os.environ.pop('TOWER_PIN_CMD', None)
        else:
            os.environ['TOWER_PIN_CMD'] = self._old_pin

    def test_every_ledger_fixture_pins_refresh_off(self):
        """正向纪律：每个写台账的停放 fixture 都必须在 setUp 里把 TOWER_PIN_CMD 固定成空串。"""
        for module, cls in LEDGER_FIXTURES:
            mod = __import__(module, fromlist=[cls])
            case = getattr(mod, cls)('runTest')
            case.setUp()
            try:
                self.assertEqual(os.environ.get('TOWER_PIN_CMD'), '',
                                 f'{module}.{cls} 没把 TOWER_PIN_CMD 固定成空串，'
                                 f'tasks 子进程会起后台 pin-refresh 跑真 sync')
            finally:
                case.tearDown()
                case.doCleanups()

    def test_spawn_is_caught_when_pin_config_removed(self):
        """反例：把禁用配置去掉 → 守卫必须在 Popen 处抓到（证明确实会 spawn），不真起进程。"""
        os.environ.pop('TOWER_PIN_CMD', None)
        spy = _SpawnSpy()
        with mock.patch.object(tasks.subprocess, 'Popen', spy):
            tasks._refresh_pin()
        self.assertEqual(len(spy.spawns), 1, '去掉禁用配置后没抓到 spawn，守卫口径失效')
        self.assertIn('pin-refresh', ' '.join(spy.spawns[0]))

    def test_no_background_refresh_with_pin_pinned_off(self):
        """正常路径：TOWER_PIN_CMD 为空串时整条链一次 spawn 都不该有（也就没有真 herdr sync）。"""
        os.environ['TOWER_PIN_CMD'] = ''
        spy = _SpawnSpy()
        with mock.patch.object(tasks.subprocess, 'Popen', spy):
            tasks._refresh_pin()
        self.assertEqual(spy.spawns, [], '禁用后仍起了后台置顶刷新')


if __name__ == '__main__':
    unittest.main()
