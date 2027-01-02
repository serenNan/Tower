"""自行交接测试：所有持久化和外部身份都隔离。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.parking.park_store as ps
from tests.test_park_receipt import meta, PARK_ID, GEN


class SelfFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        env = {'TOWER_PARKING_ROOT': str(self.tmp / 'parking'),
               'TOWER_PARKING_JOBS': str(self.tmp / 'jobs'),
               'TOWER_TASKS_FILE': str(self.tmp / 'tasks.json'),
               'HERDR_PANE_ID': 'w3J:p1', 'TOWER_PIN_CMD': ''}
        self.env = patch.dict(os.environ, env)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.live = patch('tower_app.features.sessions.session_live.pane_agent', return_value={
            'session': 'sess-1', 'runtime': 'claude', 'cwd': '/repo/wt'})
        self.live.start()
        self.addCleanup(self.live.stop)
        self.meta = meta()
        self.meta['receipt_version'] = 2
        ps.write(self.meta, '交接正文尚未提交')
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'awaiting_child', 'receipt_version': 2})
        self.body = ps.jobs_root() / f'{PARK_ID}.body.md'
        self.body.write_text('## 目标\n完成交接\n## 下一步\n等待复核\n')

    def submit(self):
        import tower_plugins.parking.park_submit as park_submit
        return park_submit.submit(PARK_ID, str(self.body))


def submitted(park_id):
    """旧回执用例迁移为子作者已提交；外部身份只在该装配步骤替换。"""
    import tower_plugins.parking.park_submit as park_submit
    meta, body, _ = ps.load(park_id)
    path = park_submit.body_path(park_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    with patch('tower_plugins.parking.park_auth.source', return_value=meta['origin']['session']):
        result = park_submit.submit(park_id, str(path))
    if result['verdict'] != 'ok':
        raise AssertionError(result)
    return result
