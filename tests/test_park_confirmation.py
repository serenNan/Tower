"""提交与确认必须是不同身份、同代同正文。"""
import os
from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID, GEN
import tower_plugins.parking.park_chain as park_chain
import tower_plugins.parking.park_receipt as park_receipt


class ConfirmationTest(SelfFixture):
    def manager(self):
        patcher = patch('tower_app.features.sessions.session_live.pane_agent', return_value={'session': 'sess-0'})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ['HERDR_PANE_ID'] = 'w3J:p0'

    def test_ready_confirms_without_changing_author(self):
        self.submit()
        self.manager()
        got = park_receipt.ready(PARK_ID, GEN, 'doc', park_receipt.sha256_file(ps.load(PARK_ID)[2]), session='sess-0')
        self.assertEqual(got['verdict'], 'ok', got)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['doc']['by'], 'sess-1')
        self.assertEqual(job['confirmation']['by'], 'sess-0')
        self.assertEqual(park_chain.verify_step({})(PARK_ID), {'ok': True})

    def test_missing_confirmation_and_wrong_actor_do_not_close(self):
        self.submit()
        with self.assertRaises(park_chain.Refused):
            park_chain.verify_step({})(PARK_ID)
        self.assertEqual(park_receipt.ready(PARK_ID, GEN, 'doc', 'x', session='sess-0')['verdict'], 'refuse')
        self.assertNotIn('confirmation', ps.read_job(PARK_ID))

    def test_old_receipt_is_not_dual_receipt(self):
        ps.write_job(PARK_ID, {'doc': {'by': 'sess-0', 'sha256': 'x'}})
        with self.assertRaises(park_chain.Refused):
            park_chain.verify_step({})(PARK_ID)

    def test_changed_body_and_stale_confirmation_rejected(self):
        import tower_plugins.parking.park_confirmation as confirm
        self.submit()
        self.manager()
        doc = ps.read_job(PARK_ID)['doc']
        self.assertEqual(confirm.confirm(PARK_ID, GEN, 'wrong')['verdict'], 'refuse')
        self.assertEqual(confirm.confirm(PARK_ID, 'old', doc['body_sha256'])['verdict'], 'refuse')
        self.assertEqual(confirm.confirm(PARK_ID, GEN, doc['body_sha256'])['verdict'], 'ok')
        ps.write(ps.load(PARK_ID)[0], '被改过')
        with self.assertRaises(park_chain.Refused):
            park_chain.verify_step({})(PARK_ID)
