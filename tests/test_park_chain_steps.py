"""真实执行器（park_chain）：四步都接真台账/真 herdr，假的是 herdr 命令与 tasks.py 调用。

核的事：
- verify 只认「真上级定稿」且文档没被改过；
- prepare/close/release 只在窗口确认关了之后才动，自己所在的窗口不许自关；
- continue 从 verify 起步，走完才是 parked；任何一步拒绝都不越过。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SD = Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))

import tower_plugins.parking.park_chain as park_chain
import tower_plugins.parking.park_receipt as rc
import tower_plugins.parking.park_service as svc
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'
NOW = '2026-11-13T10:00:00'


def meta(transcript='/tmp/r.jsonl'):
    return {
        'schema': 1, 'id': PARK_ID, 'created': NOW, 'stage': 'check', 'generation': GEN,
        'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'company': '乙方', 'cat': 'fix',
                 'title': '货代规则修复'},
        'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude', 'model': 'opus',
                   'effort': 'medium', 'role': '未配置', 'cwd': '/repo/wt', 'branch': 'fix-x',
                   'worktree': '/repo/wt', 'terminal_id': 't1', 'workspace_id': 'w3J', 'tab_id': 'tab1',
                   'parent_pane': 'w3J:p0', 'parent_session': 'sess-0', 'transcript': transcript},
        'evidence': {'captured_at': NOW},
    }


def rec_rows(busy=False, background=False):
    """这条会话自己的记录：身份行 + 一个已完回合。

    busy=True 留一个未回的工具调用；background=True 留一个起了后台任务但还没收到完成通知的调用
    （工具已经返回 tool_result，未配对计数看不出来，只能靠后台判据抓住）。
    """
    rows = [{'type': 'assistant', 'sessionId': 'sess-1', 'cwd': '/repo/wt', 'effort': 'medium',
             'isSidechain': False,
             'message': {'role': 'assistant', 'model': 'opus',
                         'content': [{'type': 'text', 'text': '干完了'}]}}]
    if busy:
        rows.append({'type': 'assistant', 'sessionId': 'sess-1', 'cwd': '/repo/wt',
                     'isSidechain': False,
                     'message': {'role': 'assistant', 'content': [
                         {'type': 'tool_use', 'id': 'toolu_1', 'name': 'Bash',
                          'input': {'command': 'sleep 100'}}]}})
    if background:
        rows.append({'type': 'user', 'sessionId': 'sess-1', 'cwd': '/repo/wt', 'isSidechain': False,
                     'message': {'role': 'user', 'content': [
                         {'type': 'tool_result', 'tool_use_id': 'toolu_bg',
                          'content': [{'type': 'text',
                                       'text': 'Command running in background with ID: bg_77'}]}]}})
    return rows


class ChainTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'HERDR_PANE_ID', 'TOWER_PIN_CMD',
                      'TOWER_AGENT_MESSAGES_DB')}
        os.environ['TOWER_PARKING_ROOT'] = str(Path(self._tmp.name) / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(Path(self._tmp.name) / 'jobs')
        os.environ['TOWER_PIN_CMD'] = ''   # 后台置顶刷新会跑真 sync，这里一律关掉
        # 空的登记库 = 真的没有执行者；库不存在按「读不到」拒绝，所以这里必须建出来
        os.environ['TOWER_AGENT_MESSAGES_DB'] = str(Path(self._tmp.name) / 'msg.sqlite3')
        from tower_plugins.messages.store import Store
        Store(os.environ['TOWER_AGENT_MESSAGES_DB'])
        os.environ.pop('HERDR_PANE_ID', None)
        self.transcript = Path(self._tmp.name) / 'rec.jsonl'
        self.write_rows(rec_rows())
        ps.write(meta(str(self.transcript)), '## 目标\n读文档\n')
        self.doc = ps.record_dir(PARK_ID) / ps.DOC_NAME
        self.calls = []
        self.panes = {'w3J:p1'}
        self.live = {'session': 'sess-1', 'runtime': 'claude', 'cwd': '/repo/wt'}
        live = patch.object(park_chain.park_live, 'pane_agent', lambda pane: dict(self.live))
        live.start()
        self.addCleanup(live.stop)
        self.finalized = self._finalize()

    def write_rows(self, rows):
        self.transcript.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n',
                                   encoding='utf-8')

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _finalize(self):
        from tests.park_self_fixture import submitted
        submitted(PARK_ID)
        caller = patch('tower_plugins.parking.park_auth.current', return_value={'pane': 'w3J:p0', 'session': 'sess-0'})
        caller.start()
        self.addCleanup(caller.stop)
        # 只在等待边界替换时钟，真实证据检查保留；独立 WaitTest 覆盖轮询。
        def idle(_pid, check):
            if not check():
                raise ValueError('忙碌或后台任务未结束，等待 idle 超时')
        wait = patch('tower_plugins.parking.park_wait.idle', side_effect=idle)
        wait.start()
        self.addCleanup(wait.stop)
        got = rc.ready(PARK_ID, GEN, 'doc', rc.sha256_file(self.doc), session='sess-0')
        self.assertEqual(got['verdict'], 'ok', got)
        return got

    def fake_herdr(self, *argv, timeout=30):
        self.calls.append(['herdr', *argv])
        if tuple(argv[:2]) == ('pane', 'list'):
            return json.dumps({'result': {'panes': [{'pane_id': p} for p in sorted(self.panes)]}})
        if tuple(argv[:2]) == ('pane', 'close'):
            if argv[2] not in self.panes:
                raise AssertionError('关了不存在的窗口')
            self.panes.discard(argv[2])
            return '{}'
        raise AssertionError(f'未预期的 herdr 调用: {argv}')

    def fake_tasks(self, *argv, timeout=60):
        self.calls.append(['tasks', *argv])
        if argv[0] == 'park-prepare':
            return '{}'
        if argv[0] == 'park-release':
            released = ps.read_job(PARK_ID)
            released['released'] = True
            ps.write_job(PARK_ID, released)
            return '{}'
        raise AssertionError(f'未预期的 tasks 调用: {argv}')

    def run_chain(self):
        with patch.object(park_chain, '_herdr', self.fake_herdr), \
                patch.object(park_chain, '_tasks', self.fake_tasks), \
                patch.object(park_chain.park_live, 'pane_agent', lambda _p: dict(self.live)), \
                patch.object(park_chain, '_panes', lambda _ws='': set(self.panes)):
            return park_chain.continue_park(PARK_ID)

    # ---------- 正向 ----------
    def test_continue_walks_verify_prepare_close_release(self):
        got = self.run_chain()
        self.assertEqual(got['status'], 'parked', got)
        kinds = [c[1] if c[0] == 'tasks' else 'close' for c in self.calls]
        self.assertEqual(kinds, ['park-prepare', 'close', 'park-release'])  # 顺序固定，关窗在释放之前
        self.assertNotIn('w3J:p1', self.panes)
        self.assertTrue(self.doc.exists())  # 文档长期保留

    def test_prepare_always_hands_the_anchor_terminal_to_the_ledger(self):
        """锚点里有终端就必须一起传：台账那边靠它先核终端，再决定要不要跟 session。"""
        got = self.run_chain()
        self.assertEqual(got['status'], 'parked', got)
        argv = next(c for c in self.calls if c[0] == 'tasks' and c[1] == 'park-prepare')
        self.assertIn('--expect-terminal', argv)
        self.assertEqual(argv[argv.index('--expect-terminal') + 1], 't1')

    def test_done_without_ready_field_closes_and_releases(self):
        self.live.update(status='done')
        self.assertEqual(self.run_chain()['status'], 'parked')

    def test_busy_states_never_close(self):
        for status in ('working', 'blocked', 'unknown'):
            with self.subTest(status=status):
                self.live.update(status=status)
                got = self.run_chain()
                self.assertEqual(got['status'], 'awaiting_close', got)
                self.assertEqual(self.panes, {'w3J:p1'})
                self.assertFalse(any(c[:3] == ['herdr', 'pane', 'close'] for c in self.calls))

    def test_release_never_runs_when_close_not_verified(self):
        def stuck(*argv, timeout=30):  # 关了还在：复核必须失败
            self.calls.append(['herdr', *argv])
            if tuple(argv[:2]) == ('pane', 'list'):
                return json.dumps({'result': {'panes': [{'pane_id': 'w3J:p1'}]}})
            return '{}'
        with patch.object(park_chain, '_herdr', stuck), \
                patch.object(park_chain, '_tasks', self.fake_tasks), \
                patch.object(park_chain, '_panes', lambda _ws='': {'w3J:p1'}):
            got = park_chain.continue_park(PARK_ID)
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertNotIn('park-release', [c[1] for c in self.calls if c[0] == 'tasks'])

    # ---------- 拒绝分支 ----------
    def test_verify_refuses_when_doc_changed_after_finalize(self):
        self.doc.write_text(self.doc.read_text(encoding='utf-8') + '\n偷偷加一行\n', encoding='utf-8')
        got = self.run_chain()
        self.assertEqual(got['status'], 'failed')
        self.assertIn('哈希', got['reason'])
        self.assertEqual([c for c in self.calls if c[0] == 'herdr'], [])  # 校验没过就不碰窗口

    def test_verify_refuses_without_manager_receipt(self):
        ps.write_job(PARK_ID, {'doc': {}, 'status': 'awaiting_manager'})
        got = self.run_chain()
        self.assertEqual(got['status'], 'failed')
        self.assertIn('提交', got['reason'])

    def test_refuses_to_close_its_own_window(self):
        os.environ['HERDR_PANE_ID'] = 'w3J:p1'
        with patch.object(park_chain, '_herdr', self.fake_herdr), \
                patch.object(park_chain, '_tasks', self.fake_tasks), \
                patch.object(park_chain.park_live, 'pane_agent', lambda _p: dict(self.live)), \
                patch.object(park_chain, '_panes', lambda _ws='': set(self.panes)):
            got = park_chain.continue_park(PARK_ID)
        self.assertEqual(got['status'], 'awaiting_close')
        self.assertIn('自己关自己', got['reason'])
        self.assertEqual(self.panes, {'w3J:p1'})  # 没关

    def test_already_closed_window_is_not_an_error(self):
        self.panes.clear()
        got = self.run_chain()
        self.assertEqual(got['status'], 'parked', got)
        self.assertNotIn('close', [c[1] for c in self.calls if c[0] == 'herdr'])

    def test_tasks_failure_stops_before_closing_window(self):
        def boom(*argv, timeout=60):
            raise park_chain.Refused('台账不可写')
        with patch.object(park_chain, '_herdr', self.fake_herdr), \
                patch.object(park_chain, '_tasks', boom), \
                patch.object(park_chain.park_live, 'pane_agent', lambda _p: dict(self.live)), \
                patch.object(park_chain, '_panes', lambda _ws='': set(self.panes)):
            got = park_chain.continue_park(PARK_ID)
        self.assertEqual(got['status'], 'failed')
        self.assertIn('台账', got['reason'])
        self.assertEqual(self.panes, {'w3J:p1'})  # 号没保住就不关窗

    # ---------- 关窗/释放前的最终重核（独立审门槛 1） ----------
    def test_recheck_refuses_close_when_session_went_busy(self):
        """POST 时可停，等经理期间又接了个工具调用：关窗必须停，pane close 计数=0，号不释放。"""
        self.write_rows(rec_rows(busy=True))
        got = self.run_chain()
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertEqual(got['failed_at'], 'close')
        self.assertIn('忙', got['reason'])
        self.assertEqual([c for c in self.calls if c[:3] == ['herdr', 'pane', 'close']], [])
        self.assertNotIn('park-release', [c[1] for c in self.calls if c[0] == 'tasks'])
        self.assertEqual(self.panes, {'w3J:p1'})
        self.assertTrue(self.doc.exists(), '文档要保着，可原地重试')

    def test_recheck_refuses_close_when_session_switched_identity(self):
        rows = rec_rows()
        rows[0]['sessionId'] = 'sess-OTHER'
        self.write_rows(rows)
        got = self.run_chain()
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertIn('身份', got['reason'])
        self.assertEqual([c for c in self.calls if c[:3] == ['herdr', 'pane', 'close']], [])
        self.assertNotIn('park-release', [c[1] for c in self.calls if c[0] == 'tasks'])

    def test_recheck_refuses_close_when_live_pane_switched_session(self):
        self.live = {'session': 'sess-OTHER', 'runtime': 'claude', 'cwd': '/repo/wt'}
        got = self.run_chain()
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertIn('会话身份变了', got['reason'])
        self.assertEqual([c for c in self.calls if c[:3] == ['herdr', 'pane', 'close']], [])

    def test_recheck_refuses_close_when_background_task_still_running(self):
        """后台任务已经派出去、工具也回了结果，但没收到完成通知：关窗必须停。"""
        self.write_rows(rec_rows(background=True))
        got = self.run_chain()
        self.assertEqual(got['status'], 'awaiting_close', got)
        self.assertEqual(got['failed_at'], 'close')
        self.assertIn('后台', got['reason'])
        self.assertEqual([c for c in self.calls if c[:3] == ['herdr', 'pane', 'close']], [])
        self.assertNotIn('park-release', [c[1] for c in self.calls if c[0] == 'tasks'])
        self.assertEqual(self.panes, {'w3J:p1'}, '窗口不许关')
        self.assertTrue(self.doc.exists(), '文档要保着，可原地重试')

    def test_recheck_passes_when_anchor_unchanged(self):
        self.live = {'session': 'sess-1', 'runtime': 'claude', 'cwd': '/repo/wt'}
        got = self.run_chain()
        self.assertEqual(got['status'], 'parked', got)


if __name__ == '__main__':
    unittest.main()
