"""停放关主窗口时顺带收执行者（登记在源 pane 下的子 pane）。

只认 `msg.py set-pane-parent` 写进 `agent_pane_parents` 的登记关系，不按 tab/名字猜；
herdr 一律 mock，绝不真关任何窗口。
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SD = Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))

import tower_plugins.parking.park_chain as park_chain
import tower_app.features.sessions.session_children as park_children
import tower_plugins.parking.park_receipt as rc
import tower_plugins.parking.park_store as ps

from tests.test_park_chain_steps import GEN, PARK_ID, meta, rec_rows  # noqa: E402

PARK_PANE = 'w3J:p1'
KID_A, KID_B = 'w3J:p2', 'w3J:p3'


def root_record(record):
    """把证据记录补成 _blocking 会一路往下看的形状（没有上级也算可停）。"""
    return dict({'parent_reason': '', 'parent_session': '', 'identity_error': '',
                 'evidence_error': ''}, **record)


def anchors(pane):
    return json.dumps({'pane': pane, 'terminal_id': 't', 'workspace_id': 'w3J', 'tab_id': 'tab1',
                       'runtime': 'claude', 'session_id': 's'})


class ChildTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self._old = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'HERDR_PANE_ID',
                      'TOWER_PIN_CMD', 'TOWER_AGENT_MESSAGES_DB')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.dir / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(self.dir / 'jobs')
        os.environ['TOWER_PIN_CMD'] = ''
        os.environ['TOWER_AGENT_MESSAGES_DB'] = str(self.dir / 'msg.sqlite3')
        os.environ.pop('HERDR_PANE_ID', None)
        park_children._CACHE.clear()
        self.addCleanup(self._restore)
        self.transcript = self.dir / 'rec.jsonl'
        self.write_rows(rec_rows())
        ps.write(meta(str(self.transcript)), '## 目标\n读文档\n')
        self.doc = ps.record_dir(PARK_ID) / ps.DOC_NAME
        self.calls = []
        self.panes = {PARK_PANE}          # herdr 里活着的窗口
        self.status = {}                  # pane -> agent_status
        self.close_fails = set()          # 这些 pane 关了还在
        self.live_raises = False          # 只读状态读不到
        live = patch.object(park_chain.park_live, 'pane_agent',
                            lambda pane: {'session': 'sess-1', 'runtime': 'claude', 'cwd': '/repo/wt'}
                            if pane == PARK_PANE else {})
        live.start()
        self.addCleanup(live.stop)
        ro = patch.object(park_children.session_live, '_run', lambda *a, **k: self.fake_live_run(*a, **k))
        ro.start()
        self.addCleanup(ro.stop)
        ro2 = patch.object(park_chain.park_live, '_run', lambda *a, **k: self.fake_live_run(*a, **k))
        ro2.start()
        self.addCleanup(ro2.stop)
        self._finalize()

    def _restore(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def write_rows(self, rows):
        self.transcript.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n',
                                   encoding='utf-8')

    def _finalize(self):
        from tests.park_self_fixture import submitted
        submitted(PARK_ID)
        for target, val in (('park_auth.current', {'pane': 'w3J:p0', 'session': 'sess-0'}),):
            patcher = patch('tower_plugins.parking.park_auth.current', return_value=val)
            patcher.start()
            self.addCleanup(patcher.stop)
        wait = patch('tower_plugins.parking.park_wait.idle',
                     side_effect=lambda _pid, check: None if check() else (_ for _ in ()).throw(
                         ValueError('忙碌或后台任务未结束，等待 idle 超时')))
        wait.start()
        self.addCleanup(wait.stop)
        got = rc.ready(PARK_ID, GEN, 'doc', rc.sha256_file(self.doc), session='sess-0')
        self.assertEqual(got['verdict'], 'ok', got)

    def ensure_db(self):
        """建空的登记库（一条登记都没有 = 真的没有执行者）。库不存在按「读不到」算，不算没有。"""
        from tower_plugins.messages.store import Store
        Store(os.environ['TOWER_AGENT_MESSAGES_DB'])
        park_children._CACHE.clear()

    def register(self, *kids, parent=PARK_PANE, invalid=''):
        """按 Store 的形状登记父子（msg.py set-pane-parent 写的就是这张表）。"""
        from tower_plugins.messages.store import Store
        Store(os.environ['TOWER_AGENT_MESSAGES_DB'])
        con = sqlite3.connect(os.environ['TOWER_AGENT_MESSAGES_DB'])
        with con:
            for kid in kids:
                con.execute('INSERT OR REPLACE INTO agent_pane_parents VALUES(?,?,?,?,?,?,?)',
                            (kid, 'sess-0', anchors(kid), anchors(parent), 'sess-0',
                             '2026-11-13T10:00:00+00:00', invalid))
        con.close()

    def fake_herdr(self, *argv, timeout=30):
        self.calls.append(['herdr', *argv])
        if tuple(argv[:2]) == ('pane', 'list'):
            return json.dumps({'result': {'panes': [
                {'pane_id': p, 'agent_status': self.status.get(p, 'idle')} for p in sorted(self.panes)]}})
        if tuple(argv[:2]) == ('pane', 'close'):
            if argv[2] in self.close_fails:
                return '{}'
            self.panes.discard(argv[2])
            return '{}'
        raise AssertionError(f'未预期的 herdr 调用: {argv}')

    def fake_tasks(self, *argv, timeout=60):
        self.calls.append(['tasks', *argv])
        if argv[0] == 'park-prepare':
            return '{}'
        if argv[0] == 'park-release':
            job = ps.read_job(PARK_ID)
            job['released'] = True
            ps.write_job(PARK_ID, job)
            return '{}'
        raise AssertionError(f'未预期的 tasks 调用: {argv}')

    def run_chain(self):
        with patch.object(park_chain, '_herdr', self.fake_herdr), \
                patch.object(park_chain, '_tasks', self.fake_tasks), \
                patch.object(park_chain, '_panes', lambda _ws='': set(self.panes)):
            return park_chain.continue_park(PARK_ID)

    def closes(self):
        return [c[3] for c in self.calls if c[1:3] == ['pane', 'close']]

    def fake_live_run(self, *args, timeout=10):  # noqa: D401
        """park_live._run：只读 pane list，给 agent_status（关窗仍走 park_chain._herdr）。

        读不到的模拟走 patch park_live._run 抛错，不在这里返回坏 JSON。
        """
        if self.live_raises:
            raise RuntimeError('herdr 挂了')
        if args[:2] == ('pane', 'list'):
            return {'panes': [{'pane_id': p, 'agent_status': self.status.get(p, 'idle')}
                              for p in sorted(self.panes)]}
        raise AssertionError(f'未预期的 herdr（只读）调用: {args}')


class CloseChildrenTest(ChildTestBase):
    """关主窗口前先收执行者：顺序、拒绝、已不在、关不掉四种情形。"""

    def test_idle_children_are_closed_before_the_main_pane(self):
        self.register(KID_A, KID_B)
        self.panes |= {KID_A, KID_B}
        got = self.run_chain()
        self.assertEqual(got['status'], 'parked', got)
        self.assertEqual(self.closes(), [KID_A, KID_B, PARK_PANE])  # 执行者先关，主窗口最后
        self.assertEqual(self.panes, set())

    def test_one_busy_child_refuses_and_closes_nothing(self):
        self.register(KID_A, KID_B)
        self.panes |= {KID_A, KID_B}
        self.status[KID_B] = 'working'
        got = self.run_chain()
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertIn('执行者还在干活', got['reason'])
        self.assertIn(KID_B, got['reason'])
        self.assertEqual(self.closes(), [])
        self.assertEqual(self.panes, {PARK_PANE, KID_A, KID_B})

    def test_unknown_child_status_refuses(self):
        """读不到状态不猜空闲：宁可停在可重试状态。"""
        self.register(KID_A)
        self.panes |= {KID_A}
        self.live_raises = True
        got = self.run_chain()
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertIn('读不到执行者窗口状态', got['reason'])
        self.assertEqual(self.closes(), [])

    def test_child_already_gone_is_skipped(self):
        self.register(KID_A)
        got = self.run_chain()   # herdr 里没有 KID_A
        self.assertEqual(got['status'], 'parked', got)
        self.assertEqual(self.closes(), [PARK_PANE])

    def test_child_that_will_not_close_stops_before_main_pane(self):
        self.register(KID_A, KID_B)
        self.panes |= {KID_A, KID_B}
        self.close_fails.add(KID_A)
        got = self.run_chain()
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertIn(KID_A, got['reason'])
        self.assertEqual(self.closes(), [KID_A])       # 没继续关后面的
        self.assertIn(PARK_PANE, self.panes)

    def test_invalid_registration_is_ignored(self):
        """登记已失效（那一端已退出/锚点变了）：不当执行者，也不因此拒绝。"""
        self.register(KID_A, invalid='登记的一端已退出')
        self.panes |= {KID_A}
        got = self.run_chain()
        self.assertEqual(got['status'], 'parked', got)
        self.assertEqual(self.closes(), [PARK_PANE])

    def test_children_of_other_parents_are_left_alone(self):
        self.register(KID_A, parent='w3J:p9')
        self.panes |= {KID_A}
        got = self.run_chain()
        self.assertEqual(got['status'], 'parked', got)
        self.assertEqual(self.closes(), [PARK_PANE])


class BlockingTest(ChildTestBase):
    """按钮资格要提前给同样的提示：有执行者在干活就不能点。"""

    def record(self, pane=PARK_PANE):
        return {'pane': pane}

    def test_no_children_not_blocked(self):
        self.ensure_db()
        self.assertEqual(park_children.blocking(PARK_PANE), '')

    def test_missing_registry_blocks_instead_of_pretending_none(self):
        """库都没建就查不了：按「读不到执行者」拒绝，跟上级解析一个口径。"""
        os.environ.pop('TOWER_AGENT_MESSAGES_DB', None)
        os.environ['TOWER_AGENT_MESSAGES_DB'] = str(self.dir / 'absent.sqlite3')
        park_children._CACHE.clear()
        self.assertIn('登记表读不到', park_children.blocking(PARK_PANE))

    def test_children_raises_lookup_when_the_registry_is_missing(self):
        os.environ['TOWER_AGENT_MESSAGES_DB'] = str(self.dir / 'absent.sqlite3')
        with self.assertRaises(LookupError):
            park_children.children(PARK_PANE)

    def test_idle_children_not_blocked(self):
        self.register(KID_A)
        self.panes |= {KID_A}
        self.assertEqual(park_children.blocking(PARK_PANE), '')

    def test_busy_child_blocks_with_reason(self):
        self.register(KID_A)
        self.panes |= {KID_A}
        self.status[KID_A] = 'working'
        why = park_children.blocking(PARK_PANE)
        self.assertIn('执行者还在干活', why)
        self.assertIn(KID_A, why)

    def test_park_state_blocking_uses_the_same_reason(self):
        """会话页按钮资格走的是同一套判据：同一个原因写到 _blocking。"""
        import tower_plugins.parking.mirror_park_state as state
        self.register(KID_A)
        self.panes |= {KID_A}
        record = {'pane': PARK_PANE, 'model': 'opus', 'effort': 'medium', 'approval_kind': 'user'}
        self.assertEqual(state._blocking(root_record(record)), '')
        self.status[KID_A] = 'working'
        park_children._CACHE.clear()   # 2 秒缓存内按钮允许滞后，超出后才变
        why = state._blocking(root_record(record))
        self.assertIn('执行者还在干活', why)
        self.assertIn(KID_A, why)

    def test_blocking_is_cached_then_refreshed(self):  # noqa: D401
        self.register(KID_A)
        self.panes |= {KID_A}
        self.assertEqual(park_children.blocking(PARK_PANE), '')
        self.status[KID_A] = 'working'
        self.assertEqual(park_children.blocking(PARK_PANE), '')          # 2 秒内复用
        self.assertIn('执行者还在干活', park_children.blocking(PARK_PANE, fresh=True))
