"""post_resume 必须真执行恢复闭环（不是只回 202 参数）。

真 HTTP 太慢且要真 herdr：这里直接调 mirror_park_api.post_resume，用真 CLI/真文件/真台账，
park_resume_chain 换成记录调用的假实现 —— 核的是「受理之后真的去执行了」以及失败会留原因。
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SD = Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))

import tower_plugins.parking.mirror_park_api as api
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'


class Reply:
    def __init__(self):
        self.code, self.body, self.ctype = None, '', ''

    def reply(self, code, body, ctype=''):
        self.code, self.body, self.ctype = code, body, ctype


class PostResumeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in
                     ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS', 'TOWER_TASKS_FILE',
                      'TOWER_PIN_CMD')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.tmp / 'parking')
        os.environ['TOWER_PARKING_JOBS'] = str(self.tmp / 'jobs')
        ledger = self.tmp / 'tasks.json'
        ledger.write_text(json.dumps({'next_id': 1, 'id_schema_version': 2,
                                      'task_ids': {'work': 1}, 'tasks': [], 'released': []}),
                          encoding='utf-8')
        os.environ['TOWER_TASKS_FILE'] = str(ledger)
        os.environ['TOWER_PIN_CMD'] = ''  # 子进程起后台置顶刷新会跑真 sync，关掉
        ps.write({'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'parked',
                  'generation': GEN,
                  'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'title': '货代规则修复'},
                  'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                             'model': 'opus', 'effort': 'medium', 'role': '未配置', 'cwd': str(self.tmp),
                             'transcript': '/tmp/r.jsonl',
                             'parent_session': 'sess-0'},
                  'evidence': {'captured_at': '2026-11-13T09:59:00'}},
                 '## 目标\n读文档\n')
        ps.write_job(PARK_ID, {'stage': 'parked', 'status': 'parked'})

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _fake(self, chain):
        """恢复线程在后台跑，patch 块退出后才 import；所以直接把模块塞进 sys.modules。"""
        import tower_plugins.parking as parking_pkg
        name = 'tower_plugins.parking.park_resume_chain'
        sys.modules[name] = chain
        self.addCleanup(sys.modules.pop, name, None)
        patcher = patch.object(parking_pkg, 'park_resume_chain', chain, create=True)  # import a.b.c as c 先取包属性
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_resume_is_actually_executed_not_only_accepted(self):
        calls = []

        class FakeChain:
            @staticmethod
            def resume_park(pid, gen=''):
                calls.append((pid, gen))
                park_service.mark(pid, status='restored')

        h = Reply()
        self._fake(FakeChain)
        api.post_resume(h, PARK_ID, {'confirm': True})
        deadline = time.time() + 5
        while (not calls or ps.read_job(PARK_ID).get('status') != 'restored') \
                and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(h.code, 202)
        self.assertEqual(calls, [(PARK_ID, '')])
        self.assertEqual(json.loads(h.body)['waiting'], True)
        self.assertEqual(ps.read_job(PARK_ID)['status'], 'restored')  # 真写了状态，不是只回 202

    def test_resume_failure_is_recorded_with_reason(self):
        class BoomChain:
            @staticmethod
            def resume_park(pid, gen=''):
                raise RuntimeError('新窗口建不出来')

        h = Reply()
        self._fake(BoomChain)
        api.post_resume(h, PARK_ID, {'confirm': True})
        deadline = time.time() + 5
        while ps.read_job(PARK_ID).get('status') != 'resume_failed' and time.time() < deadline:
            time.sleep(0.02)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'resume_failed')
        self.assertIn('新窗口', job['reason'])

    def test_resume_of_unparked_is_refused_without_running(self):
        ps.write({'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'release',
                  'generation': GEN,
                  'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'title': '货代规则修复'},
                  'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                             'model': 'opus', 'effort': 'medium', 'role': '未配置', 'cwd': str(self.tmp),
                             'transcript': '/tmp/r.jsonl',
                             'parent_session': 'sess-0'},
                  'evidence': {'captured_at': '2026-11-13T09:59:00'}}, '## 目标\n读文档\n')
        calls = []

        class FakeChain:
            @staticmethod
            def resume_park(pid, gen=''):
                calls.append(pid)

        h = Reply()
        self._fake(FakeChain)
        api.post_resume(h, PARK_ID, {'confirm': True})
        time.sleep(0.2)
        self.assertEqual(h.code, 409)
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
