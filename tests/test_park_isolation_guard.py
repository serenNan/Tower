"""停放侧写入测试的隔离守卫：所有会写停放文件的 fixture 都必须把三条路径绑到临时根。

真事故：tests/test_park_receipt.py 只绑了 TOWER_PARKING_ROOT，ps.write_job 于是落到真仓库
.local/parking-jobs，留下 11111111-….json 和 .lock。这里用边界守卫防回归——守卫在
park_store._root_of 出口拒绝真实仓库目录，一旦有 fixture 漏绑就当场报错，绝不往真实路径上试写。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/central-hub/scripts'))
sys.path.insert(0, str(ROOT))

import tower_plugins.parking.park_store as ps

REAL = Path(ps.repo_root())
FORBIDDEN = (REAL / '.local' / 'parking', REAL / '.local' / 'parking-jobs')
ENV_KEYS = ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE')

# 会写停放文档/作业文件的 fixture（逐个跑 setUp 核落点）；这些必须把 ROOT+JOBS 绑到临时根
WRITING_FIXTURES = (
    ('tests.test_park_receipt', 'ReceiptTest'),
    ('tests.test_park_receipt_cli', 'ReceiptCliTest'),
    ('tests.test_park_routes', 'RouteTest'),
    ('tests.test_park_service', 'ServiceTest'),
    ('tests.test_park_store', 'ParkStoreTest'),
    ('tests.test_park_chain', 'ChainTest'),
    ('tests.test_park_chain_steps', 'ChainTest'),
    ('tests.test_park_full_chain', 'FullChainTest'),
    ('tests.test_park_p1_red', 'Env'),
    ('tests.test_park_p2_red', 'Base'),
    ('tests.test_park_resume_wire', 'PostResumeTest'),
)

# 在 setUpClass 里 seed 的 fixture（class 级作用域）：逐 setUp 守卫够不到它，
# 因为它的临时根和 seed 都在 setUpClass，setUp 里才访问 self.srv → AttributeError。
CLASS_FIXTURES = (
    ('tests.test_park_tool_isolation', 'TestIsolationScope'),
)

# 只经 tasks.py 写台账（不碰停放文档/作业）：只需 TOWER_TASKS_FILE 落临时根
LEDGER_FIXTURES = (
    ('tests.test_park_prepare', 'ParkPrepareTest'),
    ('tests.test_park_release', 'ParkReleaseTest'),
    ('tests.test_park_release_requeued', 'ParkResolvedTest'),
    ('tests.test_park_confirm', 'ParkConfirmTests'),
    ('tests.test_park_report', 'ParkReportTest'),
    ('tests.test_tasks_park', 'ParkTests'),
)


def _is_forbidden(path):
    real = Path(os.path.realpath(str(path)))
    return any(real == f or str(real).startswith(str(f) + os.sep) for f in FORBIDDEN)


class _RefuseRealRoot:
    """守卫：park_store 真要去真实仓库目录就抛错（不是先写再核，而是根本不许读到那个路径）。"""

    def __init__(self):
        self.hits = []
        self._real = ps._root_of

    def __call__(self, name, default):
        got = self._real(name, default)
        self.hits.append(str(got))
        if _is_forbidden(got):
            raise AssertionError(f'写入测试要把 {name} 落到真实仓库目录：{got}')
        return got


class IsolationGuardTest(unittest.TestCase):
    def setUp(self):
        self._old = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_guard_refuses_real_root_when_fixture_forgets_jobs(self):
        """反例：只绑 ROOT 不绑 JOBS（真事故发生时的形状）——守卫必须在写之前拦住。"""
        tmp = tempfile.TemporaryDirectory(prefix='park-guard-')
        self.addCleanup(tmp.cleanup)
        os.environ['TOWER_PARKING_ROOT'] = str(Path(tmp.name) / 'parking')
        before = _real_snapshot()
        guard = _RefuseRealRoot()
        with mock.patch.object(ps, '_root_of', guard):
            with self.assertRaises(AssertionError) as e:
                ps.write_job('11111111-2222-3333-4444-555555555555', {'stage': 'prepare'})
        self.assertIn('parking-jobs', str(e.exception))
        self.assertEqual(_real_snapshot(), before, '守卫没拦住就动了真实目录')

    def test_every_writing_fixture_binds_all_three_paths_to_temp(self):
        guard = _RefuseRealRoot()
        before = _real_snapshot()
        with mock.patch.object(ps, '_root_of', guard):
            for module, cls in WRITING_FIXTURES:
                mod = __import__(module, fromlist=[cls])
                case = getattr(mod, cls)('runTest')
                case.setUp()
                try:
                    tmp = getattr(getattr(case, '_tmp', None) or getattr(case, '_tmpdir', None), 'name', None)
                    self.assertTrue(tmp, f'{module}.{cls} 没有临时根，判不了落点')
                    for key in ENV_KEYS[:2]:
                        got = os.environ.get(key)
                        self.assertTrue(got, f'{module}.{cls} 没绑 {key}')
                        self.assertTrue(str(got).startswith(tmp), f'{module}.{cls} 的 {key} 跑到临时根外：{got}')
                    self.assertFalse(_is_forbidden(ps.root()), f'{module}.{cls} 记录根落到真实目录')
                    self.assertFalse(_is_forbidden(ps.jobs_root()), f'{module}.{cls} 作业根落到真实目录')
                finally:
                    case.tearDown()
                    case.doCleanups()
                self.assertFalse([h for h in guard.hits if _is_forbidden(h)],
                                 f'{module}.{cls} 曾访问真实仓库停放目录')
        self.assertEqual(_real_snapshot(), before, '跑完全部写入 fixture，真实目录不许有任何变化')

    def test_class_level_fixture_binds_all_three_paths_to_temp(self):
        """class 级 fixture（setUpClass 里 seed 的那种）也要核：逐 setUp 的守卫覆盖不到它。

        反例：只要 setUpClass 漏绑 TOWER_PARKING_JOBS，seed 的落点自证就会在这里抛
        RuntimeError，这条当场变红——不用等真写进仓库才发现。
        """
        guard = _RefuseRealRoot()
        before = _real_snapshot()
        with mock.patch.object(ps, '_root_of', guard):
            for module, cls in CLASS_FIXTURES:
                mod = __import__(module, fromlist=[cls])
                case = getattr(mod, cls)
                started = False
                case.setUpClass()
                started = True
                try:
                    tmp = getattr(case, 'tmp', None)
                    self.assertTrue(tmp, f'{module}.{cls} 没有临时根，判不了落点')
                    for key in ENV_KEYS[:2]:
                        got = os.environ.get(key)
                        self.assertTrue(got, f'{module}.{cls} 没绑 {key}')
                        self.assertTrue(str(got).startswith(str(tmp)),
                                        f'{module}.{cls} 的 {key} 跑到临时根外：{got}')
                    self.assertFalse(_is_forbidden(ps.root()), f'{module}.{cls} 记录根落到真实目录')
                    self.assertFalse(_is_forbidden(ps.jobs_root()), f'{module}.{cls} 作业根落到真实目录')
                finally:
                    if started:
                        case.tearDownClass()
                self.assertFalse([h for h in guard.hits if _is_forbidden(h)],
                                 f'{module}.{cls} 曾访问真实仓库停放目录')
        self.assertEqual(_real_snapshot(), before, '跑完 class 级 fixture，真实目录不许有任何变化')

    def test_ledger_only_fixtures_bind_tasks_to_temp(self):
        """只写台账的 fixture：TOWER_TASKS_FILE 必须落临时根（真台账 764 条，绝不能被写测试碰）。"""
        real_ledger = Path(str(REAL / '.local' / 'tasks.json'))
        for module, cls in LEDGER_FIXTURES:
            mod = __import__(module, fromlist=[cls])
            case = getattr(mod, cls)('runTest')
            case.setUp()
            try:
                got = os.environ.get('TOWER_TASKS_FILE')
                self.assertTrue(got, f'{module}.{cls} 没绑 TOWER_TASKS_FILE')
                self.assertNotEqual(os.path.realpath(got), os.path.realpath(str(real_ledger)),
                                    f'{module}.{cls} 的台账指到真台账了：{got}')
            finally:
                case.tearDown()
                case.doCleanups()


def _real_snapshot():
    """真实仓库停放目录的指纹（目录名/文件大小/mtime）：只读，用来证明守卫没往里落东西。

    上游审计保留的真实残留不删，所以这里只比前后一致，不比具体内容。
    """
    out = {}
    for d in FORBIDDEN:
        try:
            out[str(d)] = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in d.iterdir())
        except OSError:
            out[str(d)] = None
    return out


if __name__ == '__main__':
    unittest.main()
