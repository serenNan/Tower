"""无编号来源的真实文件/假 herdr 全链：无台账写入、恢复仍核 ACK。"""
import os
import unittest
from pathlib import Path
from unittest import mock
from tests import test_park_full_chain as full
import tower_plugins.parking.park_chain as park_chain
import tower_plugins.parking.park_confirmation as park_confirmation
import tower_plugins.parking.park_resume_chain as park_resume_chain
import tower_plugins.parking.park_submit as park_submit
import tower_plugins.parking.park_store as ps


class ResumeTitleTest(unittest.TestCase):
    def context(self, task_id=None):
        return {'rec': {'task_id': task_id, 'title': '常驻台原标题'}, 'space': 'w3J',
                'park_id': full.PARK_ID, 'cwd': '/tmp', 'rgen': 'rgen', 'gen': full.GEN,
                'meta': {'task': {'numberless': task_id is None}}, 'runtime': 'claude',
                'tail': [], 'marker': 'marker', 'pane': 'w3J:pNEW', 'task_id': task_id}

    def test_numberless_window_uses_original_title_without_fake_number(self):
        with mock.patch.object(park_resume_chain, '_reuse_pane', return_value=''), \
                mock.patch.object(park_resume_chain, '_new_pane', return_value='w3J:pNEW') as create, \
                mock.patch.object(ps, 'read_job', return_value={'resume': {}}), \
                mock.patch.object(park_resume_chain.park_service, 'mark'):
            park_resume_chain._window(self.context())
        create.assert_called_once_with('w3J', '/tmp', '常驻台原标题')

    def test_numbered_window_keeps_number_prefix(self):
        with mock.patch.object(park_resume_chain, '_reuse_pane', return_value=''), \
                mock.patch.object(park_resume_chain, '_new_pane', return_value='w3J:pNEW') as create, \
                mock.patch.object(park_resume_chain, '_tasks'):
            park_resume_chain._window(self.context(7))
        create.assert_called_once_with('w3J', '/tmp', '#7 常驻台原标题')

    def test_numberless_launch_prompt_and_timeout_have_no_fake_number(self):
        with mock.patch.object(park_resume_chain, '_start'), \
                mock.patch.object(park_resume_chain, '_prompt') as prompt, \
                mock.patch.object(ps, 'record_dir', return_value=Path('/tmp/parking')), \
                mock.patch.object(park_resume_chain.park_service, 'mark'), \
                mock.patch.object(park_resume_chain, '_session_of', return_value='new'), \
                mock.patch.object(park_resume_chain, '_transcript_of', return_value=None), \
                mock.patch.object(park_resume_chain.park_ack, 'wait_ack', return_value=False):
            with self.assertRaises(park_resume_chain.Refused) as error:
                park_resume_chain._launch(self.context())
        self.assertNotIn('#None', prompt.call_args.args[1])
        self.assertIn('无编号', prompt.call_args.args[1])
        self.assertNotIn('#None', str(error.exception))


class NumberlessChainTest(unittest.TestCase):
    setUp = full.FullChainTest.setUp
    tearDown = full.FullChainTest.tearDown

    def test_park_and_resume_without_task_number(self):
        park_id, generation = full.PARK_ID, full.GEN
        record = {'id': park_id, 'created': '2026-11-14T10:00:00', 'stage': 'doc',
                  'generation': generation, 'receipt_version': 2, 'schema': 1, 'approval_kind': 'user',
                  'task': {'id': None, 'numberless': True, 'title': '常驻台原标题', 'hub': 'personal', 'space': 'w3J'},
                  'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                             'model': 'opus', 'effort': 'medium', 'role': '未配置',
                             'cwd': str(self.tmp), 'transcript': str(self.rec)},
                  'evidence': {'captured_at': '2026-11-14T10:00:00'}}
        ps.write(record, '未提交')
        body = park_submit.body_path(park_id)
        body.parent.mkdir(exist_ok=True)
        body.write_text('目标：完成。下一步：等待用户确认。')
        before = self.ledger.read_bytes()
        os.environ['HERDR_PANE_ID'] = 'w3J:p1'
        submitted = park_submit.submit(park_id, str(body))
        self.assertEqual(submitted['verdict'], 'ok', submitted)
        self.assertEqual(park_confirmation.confirm(park_id, generation, submitted['body_sha256'], user=True)['verdict'], 'ok')
        os.environ['HERDR_PANE_ID'] = 'w3J:p0'
        self.assertEqual(park_chain.continue_park(park_id)['status'], 'parked')
        self.assertEqual(self.ledger.read_bytes(), before)
        result = park_resume_chain.resume_park(park_id)
        self.assertEqual(result['verdict'], 'ok', result)
        self.assertIsNone(result['task_id'])
        self.assertEqual(ps.read_job(park_id)['status'], 'restored')
        self.assertEqual(self.ledger.read_bytes(), before)
