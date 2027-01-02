"""实际 tasks.py prepare/撤销/再次停放，herdr 仅临时可执行器。"""
import os
import unittest
from unittest.mock import patch
from tests import test_park_full_chain as full
from tests.test_park_receipt import meta, PARK_ID
import tower_plugins.parking.park_chain as park_chain
import tower_plugins.parking.park_confirmation as park_confirmation
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps
import tower_plugins.parking.park_submit as park_submit


class RollbackTest(unittest.TestCase):
    setUp = full.FullChainTest.setUp
    tearDown = full.FullChainTest.tearDown
    add = full.FullChainTest.add
    tasks = full.FullChainTest.tasks
    data = full.FullChainTest.data

    def test_timeout_unprepares_and_retry_prepares_again(self):
        tid = self.add()
        record = meta()
        record['task']['id'] = tid
        record['origin'].update(cwd=str(self.tmp), transcript=str(self.rec))
        park_service.create(record, '交接目标与下一步均已明确')
        body = park_submit.body_path(PARK_ID)
        body.write_text('交接目标与下一步均已明确')
        os.environ['HERDR_PANE_ID'] = 'w3J:p1'
        result = park_submit.submit(PARK_ID, str(body))
        self.assertEqual(result['verdict'], 'ok', result)
        os.environ['HERDR_PANE_ID'] = 'w3J:p0'
        result = park_confirmation.confirm(PARK_ID, record['generation'], result['body_sha256'])
        self.assertEqual(result['verdict'], 'ok', result)
        with patch.object(park_chain, '_recheck', side_effect=park_chain.Refused('idle 超时')):
            result = park_chain.continue_park(PARK_ID)
        self.assertEqual(result['status'], 'failed', result)
        self.assertEqual(ps.read_job(PARK_ID)['stage'], 'verify')
        self.assertFalse(ps.read_job(PARK_ID)['prepared'])
        row = self.data()['tasks'][0]
        self.assertEqual(row['pane'], 'w3J:p1')
        self.assertNotIn('parked', row)
        result = park_chain.continue_park(PARK_ID)
        self.assertEqual(result['status'], 'parked', result)
        self.assertEqual(self.data()['tasks'], [])
