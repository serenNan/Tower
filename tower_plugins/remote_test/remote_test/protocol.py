"""Versioned result envelopes. SSH exit codes alone never establish success."""
import json
import re
import time
import uuid

VERSION = 2
MAX_ENVELOPE = 256 * 1024
CONTROLS = {'timeout', 'cancelled', 'gui_lost', 'client_lost', 'resource_limit',
            'limit_apply_failed'}
REFUSALS = {'busy', 'disabled', 'offline', 'source_changed', 'reservation_expired',
            'unregistered_project', 'unsupported_environment', 'invalid_request',
            'request_conflict', 'result_expired', 'git_mode_no_sources',
            'untracked_rejected', 'bundle_base_missing'}
TEST_RESULTS = {'passed', 'passed_with_skips', 'passed_partial', 'no_tests_passed', 'test_failed'}
ERRORS = {'report_invalid', 'identity_mismatch', 'runner_error', 'transport_unknown'}
QUERIES = {'accepted', 'status', 'ready', 'stopped', 'stop_requested', 'no_record'}
CODES = CONTROLS | REFUSALS | TEST_RESULTS | ERRORS | QUERIES
DIGESTS = ('content_digest', 'identity_digest', 'archive_digest')


class ProtocolError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def new_request_id():
    return f'{time.time_ns() // 1_000_000:013d}-{uuid.uuid4().hex}'


def request_timestamp(request_id):
    if not isinstance(request_id, str) or not re.fullmatch(r'\d{13}-[0-9a-f]{32}', request_id):
        raise ProtocolError('invalid_request', 'Invalid request id')
    return int(request_id[:13]) / 1000


def envelope(request_id, code, *, ran=False, phase='finished', **fields):
    if not isinstance(code, str) or code not in CODES or type(ran) not in (bool, type(None)):
        raise ProtocolError('report_invalid', 'Invalid result code or ran value')
    if code == 'passed' and ran is not True:
        raise ProtocolError('report_invalid', 'A pass requires confirmed execution')
    if code in REFUSALS and ran is not False:
        raise ProtocolError('report_invalid', 'A refused submission must not claim execution')
    if code in TEST_RESULTS and ran is not True:
        raise ProtocolError('report_invalid', 'A pytest result requires confirmed execution')
    if code == 'transport_unknown' and ran is not None:
        raise ProtocolError('report_invalid', 'Unknown transport requires ran=null')
    if {'schema_version', 'ok', 'terminal'} & fields.keys():
        raise ProtocolError('report_invalid', 'Reserved envelope fields')
    return {'schema_version': VERSION, 'request_id': request_id, 'code': code,
            'phase': phase, 'ran': ran, 'ok': code == 'passed',
            'terminal': code not in QUERIES | {'transport_unknown'}, **fields}


def validate(value, expected=None):
    if not isinstance(value, dict) or value.get('schema_version') != VERSION:
        raise ProtocolError('report_invalid', 'Missing or incompatible protocol version')
    required = {'request_id', 'code', 'phase', 'ran', 'ok', 'terminal'}
    if not required <= value.keys():
        raise ProtocolError('report_invalid', 'Incomplete envelope')
    reference = envelope(value['request_id'], value['code'], ran=value['ran'], phase=value['phase'])
    if any(type(value[k]) is not bool or value[k] != reference[k] for k in ('ok', 'terminal')):
        raise ProtocolError('report_invalid', 'Inconsistent envelope flags')
    if not isinstance(value['request_id'], str) or not isinstance(value['phase'], str):
        raise ProtocolError('report_invalid', 'Invalid request or phase')
    if len(json.dumps(value, ensure_ascii=False).encode()) > MAX_ENVELOPE:
        raise ProtocolError('report_invalid', 'Envelope exceeds 256 KiB')
    for key, target in (expected or {}).items():
        if key in ('request_id', *DIGESTS) and value.get(key) != target:
            raise ProtocolError('identity_mismatch', f'Result does not match {key}')
    if value['code'] == 'passed' and not all(value.get(k) for k in DIGESTS):
        raise ProtocolError('report_invalid', 'Passed envelope lacks input identity')
    if value['code'] == 'passed' and any(not isinstance(value[k], str) or
                                       not re.fullmatch(r'[0-9a-f]{64}', value[k]) for k in DIGESTS):
        raise ProtocolError('report_invalid', 'Invalid SHA256 input identity')
    return value


def exit_code(value):
    code = value['code']
    if code == 'passed':
        return 0
    if code in TEST_RESULTS:
        return 1
    if code in CONTROLS:
        return 125
    if code in REFUSALS:
        return 126
    return 127
