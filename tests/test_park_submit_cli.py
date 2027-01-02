import contextlib
import io
from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID


class SubmitCLITest(SelfFixture):
    def test_submit_cli(self):
        import park_receipt_cli as cli
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['submit', '--park-id', PARK_ID, '--body-file', str(self.body)]), 0)
        self.assertEqual(ps.read_job(PARK_ID)['doc']['by'], 'sess-1')

    def test_continue_must_confirm_before_running(self):
        import park_receipt_cli as cli
        self.submit()
        with patch('tower_plugins.parking.park_chain.continue_park') as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['continue', '--park-id', PARK_ID]), 1)
            run.assert_not_called()

    def test_bare_continue_cannot_silently_confirm_replaced_body(self):
        import park_receipt_cli as cli
        self.submit()
        self.body.write_text('新正文 B')
        self.submit()
        with patch('tower_plugins.parking.park_auth.current', return_value={'pane': 'w3J:p0', 'session': 'sess-0'}), patch('tower_plugins.parking.park_chain.continue_park') as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['continue', '--park-id', PARK_ID]), 1)
            run.assert_not_called()

    def test_continue_binds_report_digest(self):
        import park_receipt_cli as cli
        self.submit()
        digest = ps.read_job(PARK_ID)['doc']['body_sha256']
        with patch('tower_plugins.parking.park_auth.current', return_value={'pane': 'w3J:p0', 'session': 'sess-0'}), patch('tower_plugins.parking.park_chain.continue_park', return_value={'status': 'parked'}) as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['continue', '--park-id', PARK_ID, '--generation', 'gen000000001', '--body-sha256', digest]), 0)
            run.assert_called_once()
