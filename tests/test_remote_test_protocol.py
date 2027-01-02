import unittest

from tower_app.remote_test import protocol


class ProtocolTests(unittest.TestCase):
    def test_only_confirmed_pass_can_be_ok(self):
        self.assertFalse(protocol.envelope('id', 'accepted')['ok'])
        with self.assertRaises(ValueError):
            protocol.envelope('id', 'passed', ran=False)
        self.assertTrue(protocol.envelope('id', 'passed', ran=True)['ok'])

    def test_identity_and_schema_are_required(self):
        value = protocol.envelope('id', 'passed', ran=True,
                                  identity_digest='a' * 64, content_digest='b' * 64, archive_digest='c' * 64)
        self.assertIs(protocol.validate(value, {'request_id': 'id', 'identity_digest': 'a' * 64}), value)
        with self.assertRaises(protocol.ProtocolError) as caught:
            protocol.validate(value, {'identity_digest': 'different'})
        self.assertEqual(caught.exception.code, 'identity_mismatch')
        with self.assertRaises(protocol.ProtocolError):
            protocol.validate({'ok': True, 'code': 'passed'})

    def test_codes_and_ran_are_not_inferred_from_process_exit(self):
        for code, number in [('passed', 0), ('test_failed', 1), ('timeout', 125),
                             ('busy', 126), ('report_invalid', 127)]:
            value = protocol.envelope('id', code, ran=code not in {'busy'})
            self.assertEqual(protocol.exit_code(value), number)
        self.assertIsNone(protocol.envelope('id', 'transport_unknown', ran=None)['ran'])

    def test_oversized_or_inconsistent_envelope_is_rejected(self):
        data = protocol.envelope('id', 'busy', reason='x' * protocol.MAX_ENVELOPE)
        with self.assertRaises(protocol.ProtocolError):
            protocol.validate(data)
        with self.assertRaises(protocol.ProtocolError):
            protocol.envelope('id', 'busy', ran=True)
        data = protocol.envelope('id', 'busy')
        data['ok'] = True
        with self.assertRaises(protocol.ProtocolError):
            protocol.validate(data)

    def test_request_ids_share_one_wire_format(self):
        value = protocol.new_request_id()
        self.assertGreater(protocol.request_timestamp(value), 0)
        with self.assertRaises(protocol.ProtocolError):
            protocol.request_timestamp('../arbitrary')
