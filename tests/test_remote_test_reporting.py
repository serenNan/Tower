import unittest

from tower_app.remote_test import reporting


def report():
    return {'schema_version': 2, 'request_id': 'id', 'session_finished': True, 'target': 't.py',
            'exit_code': 0, 'expected': ['t.py::a'], 'selected': ['t.py::a'],
            'deselected': [], 'started': ['t.py::a'], 'collection_errors': [],
            'items': {'t.py::a': {p: {'outcome': 'passed'} for p in ('setup', 'call', 'teardown')}}}


class ReportingTests(unittest.TestCase):
    def test_success_for_other_target_is_not_a_pass(self):
        data = report()
        self.assertEqual(reporting.classify(data, 0, target='other.py')['code'], 'report_invalid')
        data['target'] = 'other.py'
        self.assertEqual(reporting.classify(data, 0)['code'], 'report_invalid')
    def test_full_pass_and_fake_exit_are_distinct(self):
        self.assertEqual(reporting.classify(report(), 0)['code'], 'passed')
        self.assertEqual(reporting.classify(None, 0)['code'], 'report_invalid')
        data = report()
        data['items']['t.py::a']['call']['outcome'] = 'failed'
        self.assertEqual(reporting.classify(data, 0)['code'], 'report_invalid')
        data['exit_code'] = 1
        self.assertEqual(reporting.classify(data, 1)['code'], 'test_failed')

    def test_skip_deselect_and_missing_stages_are_never_green(self):
        data = report()
        data['items']['t.py::a'] = {'setup': {'outcome': 'skipped'}, 'teardown': {'outcome': 'passed'}}
        self.assertEqual(reporting.classify(data, 0)['code'], 'no_tests_passed')
        data = report()
        data['expected'].append('t.py::b')
        data['deselected'].append('t.py::b')
        self.assertEqual(reporting.classify(data, 0)['code'], 'passed_partial')
        data['deselected'] = []
        self.assertEqual(reporting.classify(data, 0)['code'], 'report_invalid')
        data = report()
        del data['items']['t.py::a']['teardown']
        self.assertNotEqual(reporting.classify(data, 0)['code'], 'passed')

    def test_empty_collection_is_non_green(self):
        data = report()
        for key in ('expected', 'selected', 'started'):
            data[key] = []
        data['items'] = {}
        data['exit_code'] = 5
        self.assertEqual(reporting.classify(data, 5)['code'], 'no_tests_passed')
