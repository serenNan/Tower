"""状态行补数：读屏结果、会话记录、额度缓存全部 mock。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_ctx as mirror_ctx
import tower_app.features.web.chat.mirror_status_fill as fill
import tower_app.features.web.chat.mirror_status_line as line

PANE = {'id': 'w1:p1', 'agent': 'claude'}
RECORD = (1000, 'claude-opus-5-5', 'medium', 0)
QUOTA = {'five': 12, 'seven': 75, 'five_at': None, 'seven_at': None, 'age': 60, 'stale': False}


class FillTest(unittest.TestCase):
    def run_fill(self, st, record=RECORD, quota=QUOTA, pane=PANE, path='t.jsonl'):
        from tower_plugins.quota import mirror_usage
        with mock.patch.object(mirror_ctx, 'latest', return_value=record), \
                mock.patch.object(mirror_usage, 'quota', return_value=quota):
            return fill.fill(st, pane, path)

    def test_screen_unreadable_all_four_come_from_record_and_cache(self):
        out = self.run_fill(dict(line.UNKNOWN, runtime='claude'))
        self.assertEqual(line.display(out), [('模型', 'Opus 5.5'), ('思考', 'medium'), ('5h', '已用12%'), ('周', '已用75%')])
        self.assertEqual(out['source'], 'record')

    def test_screen_values_win_and_effort_is_added(self):
        st = {'model': 'Fable 5.2', 'effort': None, 'five': {'pct': 3, 'kind': 'used'},
              'seven': {'pct': 4, 'kind': 'used'}, 'source': 'terminal', 'runtime': 'claude'}
        out = self.run_fill(st)
        self.assertEqual(line.display(out), [('模型', 'Fable 5.2'), ('思考', 'medium'), ('5h', '已用3%'), ('周', '已用4%')])
        self.assertEqual(out['source'], 'terminal')
        self.assertIsNone(st['effort'])

    def test_stale_or_missing_cache_and_empty_record_stay_unknown(self):
        for quota in (dict(QUOTA, stale=True), None):
            out = self.run_fill(dict(line.UNKNOWN), record=(None, '', '', None), quota=quota)
            self.assertEqual([v for _, v in line.display(out)], ['未知'] * 4)
            self.assertEqual(out['source'], 'unknown')

    def test_other_runtimes_are_untouched(self):
        st = dict(line.UNKNOWN, runtime='codex')
        self.assertIs(self.run_fill(st, pane={'id': 'w1:p2', 'agent': 'codex'}), st)

    def test_codex_truncated_footer_is_filled_from_its_record(self):
        turn = {'model': 'gpt-6.1-sol', 'effort': 'high'}
        limits = {'primary': {'used_percent': 59.0, 'window_minutes': 10080}}
        pane = {'id': 'w1:p2', 'agent': 'codex'}
        with mock.patch.object(mirror_ctx, '_codex_latest', return_value=(turn, {}, limits, None)):
            out = fill.fill(dict(line.UNKNOWN, runtime='codex'), pane, 'rollout.jsonl')
            seen = {'model': 'GPT-6.1-Sol', 'effort': 'low', 'five': None, 'seven': {'pct': 30, 'kind': 'used'},
                    'source': 'terminal', 'runtime': 'codex'}
            self.assertIs(fill.fill(seen, pane, 'rollout.jsonl'), seen)  # 读屏读得出的不动
        self.assertEqual(line.display(out), [('模型', 'GPT-6.1-Sol'), ('思考', 'high'), ('周', '已用59%')])
        self.assertEqual(out['source'], 'record')

    def test_shared_unknown_object_is_never_mutated(self):
        self.run_fill(line.UNKNOWN)
        self.assertEqual(line.UNKNOWN, {'model': None, 'effort': None, 'five': None, 'seven': None, 'source': 'unknown'})


class BoundsTest(unittest.TestCase):
    """codex 记录里的 used 与 claude 缓存同一个口径：非有限数/bool 给未知，越界夹到 0~100。"""

    def codex_fill(self, used):
        turn = {'model': 'gpt-6.1-sol', 'effort': 'high'}
        limits = {'primary': {'used_percent': used, 'window_minutes': 10080}}
        with mock.patch.object(mirror_ctx, '_codex_latest', return_value=(turn, {}, limits, None)):
            return fill.fill(dict(line.UNKNOWN, runtime='codex'), {'id': 'w1:p2', 'agent': 'codex'}, 'r.jsonl')

    def test_codex_bad_numbers_are_unknown(self):
        for used in (float('nan'), float('inf'), float('-inf'), True):
            with self.subTest(used=used):
                self.assertIsNone(self.codex_fill(used)['seven'])

    def test_codex_out_of_range_is_clamped(self):
        self.assertEqual(self.codex_fill(-5)['seven'], {'pct': 0, 'kind': 'used'})
        self.assertEqual(self.codex_fill(120)['seven'], {'pct': 100, 'kind': 'used'})

    def test_used_helper_matches_codex_and_claude(self):
        self.assertEqual(fill._used(59.4), {'pct': 59, 'kind': 'used'})
        self.assertIsNone(fill._used(float('nan')))
        self.assertIsNone(fill._used(True))
        self.assertEqual(fill._used(101), {'pct': 100, 'kind': 'used'})


if __name__ == '__main__':
    unittest.main()
