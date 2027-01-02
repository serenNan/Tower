"""提交正文的身份、字节边界、路径和可重试一致性。"""
from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID, GEN


class SubmitTest(SelfFixture):
    def test_valid_and_idempotent(self):
        self.assertEqual(self.submit()['verdict'], 'ok')
        before = ps.read_job(PARK_ID)
        self.assertEqual(before['doc']['by'], 'sess-1')
        self.assertEqual(before['doc']['generation'], GEN)
        self.assertNotIn('confirmation', before)
        self.assertEqual(self.submit()['verdict'], 'ok')
        self.assertEqual(before, ps.read_job(PARK_ID))
        self.assertEqual(ps.load(PARK_ID)[0]['task']['title'], self.meta['task']['title'])

    def test_invalid_body(self):
        for raw in (b'  \n', b'\xff', b'x' * 65537,
                    '（上级待定稿）'.encode(), b'<!-- session-parking-meta\n{}\n-->'):
            with self.subTest(raw=raw[:30]):
                self.body.write_bytes(raw)
                self.assertEqual(self.submit()['verdict'], 'refuse')
        self.body.write_bytes(b'x' * 65536)
        self.assertEqual(self.submit()['verdict'], 'ok')

    def test_path_identity_generation_and_stage(self):
        import tower_plugins.parking.park_submit as park_submit
        other = self.tmp / 'other.md'
        other.write_text('正文')
        self.assertEqual(park_submit.submit(PARK_ID, str(other))['verdict'], 'refuse')
        self.body.unlink()
        self.body.symlink_to(other)
        self.assertEqual(self.submit()['verdict'], 'refuse')
        self.body.unlink()
        self.body.write_text('正文')
        with patch('tower_app.features.sessions.session_live.pane_agent', return_value={'session': 'other'}):
            self.assertEqual(self.submit()['verdict'], 'refuse')
        with patch.dict('os.environ', {'HERDR_PANE_ID': 'w3J:p9'}):
            self.assertEqual(self.submit()['verdict'], 'refuse')
        self.assertEqual(park_submit.submit(PARK_ID, str(self.body), generation='old')['verdict'], 'refuse')
        ps.set_stage(PARK_ID, 'prepare')
        self.assertEqual(self.submit()['verdict'], 'refuse')

    def test_replacement_invalidates_confirmation(self):
        self.submit()
        ps.write_job(PARK_ID, dict(ps.read_job(PARK_ID), confirmation={'by': 'parent'}))
        self.body.write_text('正文已修改，等用户确认')
        self.assertEqual(self.submit()['verdict'], 'ok')
        self.assertNotIn('confirmation', ps.read_job(PARK_ID))

    def test_doc_write_without_receipt_cannot_verify_and_retry_repairs(self):
        import tower_plugins.parking.park_chain as park_chain
        with patch.object(ps, 'write_job', side_effect=OSError('disk full')):
            self.assertEqual(self.submit()['verdict'], 'refuse')
        with self.assertRaises(park_chain.Refused):
            park_chain.verify_step({})(PARK_ID)
        self.assertEqual(self.submit()['verdict'], 'ok')
