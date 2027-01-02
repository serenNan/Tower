import sys, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_status_line as sl
import tower_plugins.quota.mirror_quota as mq
import tower_plugins.ai_opencode.records as mo
from tower_plugins.ai_opencode import tool


class TOpen(unittest.TestCase):
    def test_reads_combined_credits(self):
        wb = {'remaining': 7025.610000369999, 'total': 9086, 'available': True, 'stale': False}
        with mock.patch.object(mq,'snapshot', return_value={'workbuddy': wb}), \
             mock.patch.object(mo,'card', return_value={'model': 'm1'}):
            st = tool.status({'sid': 'ses_x', 'agent': 'opencode'})
        self.assertEqual(st['model'], 'm1')
        self.assertEqual(st['runtime'], 'opencode')
        self.assertEqual(st['credits'], {'remaining': 7025.610000369999, 'total': 9086})
        self.assertEqual(sl._credits_value(st['credits']), '剩余 7025.61/9086')

    def test_stale_value_not_shown(self):
        for wb in ({'remaining': 7025.61, 'total': 9086, 'available': False, 'stale': True},
                   {'remaining': 7025.61, 'total': 9086, 'available': None}):
            with self.subTest(wb=wb), \
                 mock.patch.object(mq,'snapshot', return_value={'workbuddy': wb}), \
                 mock.patch.object(mo,'card', return_value=None):
                self.assertNotIn('credits', tool.status({'sid': 'ses_x', 'agent': 'opencode'}))

    def test_render_path_does_not_fetch(self):
        with mock.patch.object(mq,'snapshot', return_value={'workbuddy': {}}), \
             mock.patch.object(mq,'refresh_workbuddy') as r, \
             mock.patch.object(mo,'card', return_value=None):
            tool.status({'sid': 'ses_x', 'agent': 'opencode'})
        r.assert_not_called()

    def test_missing_credits_unknown(self):
        for wb in ({}, {'remaining': None, 'total': None}, {'remaining': 1, 'total': 0}):
            with self.subTest(wb=wb), \
                 mock.patch.object(mq,'snapshot', return_value={'workbuddy': wb}), \
                 mock.patch.object(mo,'card', return_value=None):
                st = tool.status({'sid': 'ses_x', 'agent': 'opencode'})
                self.assertNotIn('credits', st)
                self.assertEqual(st['model'], None)


    def test_snapshot_error_never_raises(self):
        with mock.patch.object(mq,'snapshot', side_effect=RuntimeError('x')), \
             mock.patch.object(mo,'card', side_effect=RuntimeError('y')):
            st = tool.status({'sid': 'ses_x', 'agent': 'opencode'})
        self.assertEqual(st['runtime'], 'opencode')
        self.assertNotIn('credits', st)


if __name__ == '__main__':
    unittest.main()
