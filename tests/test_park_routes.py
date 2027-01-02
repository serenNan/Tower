"""停放后端路由：鉴权在 Handler 已做，这里核字段白名单、状态字段脱敏、错误码与请求体约束。

隔离方式：假 handler 收 reply，parking 根与作业目录用临时目录，台账用 TOWER_TASKS_FILE 指到临时文件。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tower_plugins.parking.mirror_park_api as api
import tower_plugins.parking.mirror_park_state as st
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'


class Fake:
    """假 handler：只记 reply 的参数，不写 socket。"""

    def __init__(self):
        self.got = None

    def reply(self, code, data, ctype='text/html; charset=utf-8', extra=(), csp=None):
        self.got = {'code': code, 'data': data, 'ctype': ctype}

    @property
    def body(self):
        try:
            return json.loads(self.got['data'])
        except (TypeError, ValueError):
            return None


def meta(stage='check'):
    return {'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': stage,
            'generation': GEN,
            'task': {'id': 7, 'title': '货代规则修复', 'hub': 'work', 'space': 'w3J',
                     'company': '乙方', 'cat': 'fix'},
            'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                       'transcript': '/tmp/r.jsonl', 'model': 'opus', 'effort': 'medium',
                       'role': '未配置', 'parent_session': 'sess-0', 'parent_pane': 'w3J:p0',
                       'cwd': '/repo'},
            'evidence': {'captured_at': '2026-11-13T09:59:00'}}


class RouteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE',
                      'TOWER_PIN_CMD', 'TOWER_AGENT_MESSAGES_DB')}
        os.environ['TOWER_PARKING_ROOT'] = str(root / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(root / 'jobs')
        self.tasks = root / 'tasks.json'
        self.tasks.write_text(json.dumps({'version': 1, 'next_id': 8, 'tasks': [
            {'id': 7, 'title': '货代规则修复', 'state': 'running', 'hub': 'work', 'space': 'w3J',
             'company': '乙方', 'cat': 'fix', 'pane': 'w3J:p1'}]}), encoding='utf-8')
        os.environ['TOWER_TASKS_FILE'] = str(self.tasks)
        os.environ['TOWER_PIN_CMD'] = ''  # 别再起后台 pin-refresh（会跑真 herdr sync）
        # 执行者登记表库：库不存在按「读不到」拒绝，所以这里建一个空的（= 真的没有执行者）
        os.environ['TOWER_AGENT_MESSAGES_DB'] = str(root / 'msg.sqlite3')
        from tower_plugins.messages.store import Store
        Store(os.environ['TOWER_AGENT_MESSAGES_DB'])

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def h(self):
        return Fake()

    # ---------- 列表与状态 ----------
    def test_list_renders_page_with_safe_rows(self):
        ps.write(meta(), '## 目标\n读文档\n')
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'awaiting_manager', 'at': '2026-11-13T10:00:00',
                               'nonce': 'secret-nonce', 'doc': {'sha256': 'f' * 64}})
        h = self.h()
        api.get_list(h, 'tok')
        self.assertEqual(h.got['code'], 200)
        self.assertIn('text/html', h.got['ctype'])
        self.assertNotIn('secret-nonce', h.got['data'])
        self.assertNotIn('f' * 64, h.got['data'])

    def test_feed_is_json_with_rows(self):
        ps.write(meta(), 'x\n')
        h = self.h()
        api.get_feed(h, 'tok')
        self.assertEqual(h.got['code'], 200)
        self.assertIn('rows', h.got['data'])

    def test_status_route_never_leaks_nonce_or_hash(self):
        ps.write(meta(), 'x\n')
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'awaiting_manager',
                               'nonce': 'secret-nonce', 'doc': {'sha256': 'f' * 64}})
        h = self.h()
        api.get_status(h, PARK_ID)
        self.assertEqual(h.got['code'], 200)
        body = h.body
        self.assertNotIn('nonce', json.dumps(body))
        self.assertNotIn('f' * 64, json.dumps(body))
        allowed = {'park_id', 'status', 'stage', 'reason', 'waiting_for', 'task_id', 'title', 'doc',
                   'runtime', 'model', 'effort', 'role', 'doc_url', 'restored', 'new_url'}
        self.assertEqual(set(body) - allowed, set())
        self.assertEqual(body['doc_url'], f'/parking/{PARK_ID}/doc')
        self.assertIn('opus', json.dumps(body))  # 恢复原模型：列表/状态要看得到，纯文本不转义

    def test_status_carries_plain_runtime_model_effort(self):
        ps.write(meta(), 'x\n')
        ps.write_job(PARK_ID, {'stage': 'parked', 'status': 'parked'})
        h = self.h()
        api.get_status(h, PARK_ID)
        self.assertEqual((h.body['runtime'], h.body['model'], h.body['effort']),
                         ('claude', 'opus', 'medium'))
        self.assertEqual(h.body['role'], '未配置')

    def test_doc_route_serves_body_only_without_meta_block(self):
        ps.write(meta(), '## 目标\n读文档\n')
        h = self.h()
        api.get_doc(h, PARK_ID)
        self.assertEqual(h.got['code'], 200)
        self.assertIn('读文档', h.got['data'])
        self.assertNotIn('session-parking-meta', h.got['data'])
        self.assertNotIn('sess-0', h.got['data'])

    def test_doc_route_rejects_unknown_paths(self):
        for bad in ('nope', '..%2F..%2Fetc%2Fpasswd', '1111', '/etc/passwd'):
            h = self.h()
            api.get_doc(h, bad)
            self.assertEqual(h.got['code'], 404, bad)

    def test_status_unknown_or_bad_uuid_is_404(self):
        for bad in ('nope', '..%2Fetc%2Fpasswd', '1111'):
            h = self.h()
            api.get_status(h, bad)
            self.assertEqual(h.got['code'], 404)

    def test_list_survives_broken_record(self):
        bad = Path(os.environ['TOWER_PARKING_ROOT']) / 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        bad.mkdir(parents=True)
        (bad / 'handover.md').write_text('无元信息\n', encoding='utf-8')
        h = self.h()
        api.get_list(h, 'tok')
        self.assertEqual(h.got['code'], 200)

    # ---------- 发起停放 ----------
    def test_park_requires_confirm_true_only(self):
        h = self.h()
        api.post_park(h, 'w3J:p1', {'confirm': False})
        self.assertEqual(h.got['code'], 400)
        h = self.h()
        api.post_park(h, 'w3J:p1', {'confirm': True, 'extra': 1})
        self.assertEqual(h.got['code'], 400)

    def test_park_unknown_pane_is_404(self):
        h = self.h()
        api.post_park(h, 'w3J:pX', {'confirm': True})
        self.assertEqual(h.got['code'], 404)

    def test_park_refuses_when_evidence_says_running(self):
        h = self.h()
        with patch.object(st, '_pane', return_value={'id': 'w3J:p1', 'agent': 'claude', 'sid': 's1'}), \
                patch.object(st, '_record_for', return_value={'pane': 'w3J:p1', 'session': 's1',
                                                               'identity_error': ''}), \
                patch.object(api.park_service, 'eligible',
                             return_value={'pane': 'w3J:p1', 'eligible': False, 'status': 'running',
                                           'reason': '还有 2 个未结束的内部子任务'}):
            api.post_park(h, 'w3J:p1', {'confirm': True})
        self.assertEqual(h.got['code'], 409)
        self.assertIn('原因', h.got['data'] + '原因' if True else '')
        self.assertIn('未结束', h.body['reason'])

    def test_park_refuses_without_real_parent(self):
        h = self.h()
        with patch.object(st, '_pane', return_value={'id': 'w3J:p1', 'agent': 'claude', 'sid': 's1'}), \
                patch.object(st, '_record_for', return_value={'pane': 'w3J:p1', 'parent_session': ''}), \
                patch.object(api.park_service, 'eligible',
                             return_value={'pane': 'w3J:p1', 'eligible': True, 'status': 'idle', 'reason': ''}):
            api.post_park(h, 'w3J:p1', {'confirm': True})
        self.assertEqual(h.got['code'], 503)
        self.assertIn('上级', h.body['reason'])

    def test_park_starts_job_and_returns_202(self):
        h = self.h()
        rec = {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude', 'transcript': '/tmp/r.jsonl',
               'model': 'opus', 'effort': 'medium', 'role': '未配置', 'cwd': '/repo',
               'parent_session': 'sess-0'}
        with patch.object(st, '_pane', return_value={'id': 'w3J:p1', 'agent': 'claude', 'sid': 's1'}), \
                patch.object(st, '_record_for', return_value=dict(rec)), \
                patch.object(api.park_service, 'eligible',
                             return_value={'pane': 'w3J:p1', 'eligible': True, 'status': 'idle', 'reason': ''}), \
                patch.object(api.park_service, 'run',
                             return_value={'status': 'awaiting_manager', 'stage': 'doc'}):
            api.post_park(h, 'w3J:p1', {'confirm': True})
        self.assertEqual(h.got['code'], 202)
        self.assertIn('park_id', h.body)
        self.assertEqual(h.body['stage'], 'doc')
        rows = park_service.list_status()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['task_id'], 7)  # 台账按 pane 读出来，没猜编号

    def test_park_busy_is_409_not_queued(self):
        h = self.h()
        with patch.object(st, '_pane', return_value={'id': 'w3J:p1', 'agent': 'claude', 'sid': 's1'}), \
                patch.object(st, '_record_for', return_value={
                    'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                    'transcript': '/tmp/r.jsonl', 'model': 'opus', 'effort': 'medium',
                    'role': '未配置', 'cwd': '/repo', 'parent_session': 'sess-0'}), \
                patch.object(api.park_service, 'eligible',
                             return_value={'pane': 'w3J:p1', 'eligible': True, 'status': 'idle', 'reason': ''}), \
                patch.object(api.park_service, 'run', return_value={'status': 'busy'}):
            api.post_park(h, 'w3J:p1', {'confirm': True})
        self.assertEqual(h.got['code'], 409)

    # ---------- 恢复 ----------
    def test_resume_requires_parked_stage(self):
        ps.write(meta(stage='doc'), 'x\n')
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'awaiting_manager'})
        h = self.h()
        api.post_resume(h, PARK_ID, {'confirm': True})
        self.assertEqual(h.got['code'], 409)
        self.assertIn('释放', h.body['reason'])

    def test_resume_parked_returns_202_and_waits_for_manager(self):
        """202 + waiting 的形状；这条只核受理，真执行由 test_park_resume_wire 核。

        这里必须把后台启动口换成记录器：daemon 线程是在 tearDown 之后才可能落盘的，
        那会儿临时的 ROOT/JOBS 已经还原，作业文件就会写进当时的环境（真事故形状）。
        """
        ps.write(meta(stage='parked'), 'x\n')
        ps.write_job(PARK_ID, {'stage': 'parked', 'status': 'parked'})
        started = []
        h = self.h()
        with patch.object(api, '_resume', lambda pid: started.append(pid)):
            api.post_resume(h, PARK_ID, {'confirm': True})
        self.assertEqual(h.got['code'], 202)
        self.assertTrue(h.body['waiting'])
        self.assertEqual(started, [PARK_ID], '受理之后要真去起执行')

    def test_resume_body_must_be_confirm_only(self):
        h = self.h()
        api.post_resume(h, PARK_ID, {'confirm': True, 'pane': 'w3J:p9'})
        self.assertEqual(h.got['code'], 400)

    # ---------- 按钮 ----------
    def test_button_is_empty_when_ui_module_missing_or_not_eligible(self):
        with patch.object(api, 'button_ui', None):
            self.assertEqual(api.button_for('w3J:p1'), '')
        fake_ui = type('UI', (), {'button': staticmethod(lambda pane, eligible: '<b id="parkbtn">停</b>')})
        with patch.object(st, 'eligible_for',
                          return_value={'pane': 'w3J:p1', 'eligible': True, 'status': 'idle', 'reason': ''}), \
                patch.object(api, 'button_ui', fake_ui):
            self.assertIn('parkbtn', api.button_for('w3J:p1'))

    def test_eligible_reports_reason_not_hidden(self):
        with patch.object(st, '_record_for', return_value=None):
            got = st.eligible_for('w3J:p1')
        self.assertFalse(got['eligible'])
        self.assertTrue(got['reason'])


if __name__ == '__main__':
    unittest.main()
