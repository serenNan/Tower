import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tower_plugins.forecast import observer_calibration as calibration
from tower_plugins.forecast import observer_metrics, session_observer


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.dict(os.environ, TOWER_LOCAL_ENV=str(self.root / 'tower.env'), TOWER_PREVIEW='0'))
        calibration._CACHE.clear()

    def write_ends(self, values):
        with (self.root / 'observer-metrics.jsonl').open('a') as stream:
            for value in values:
                stream.write(json.dumps(dict(event='end', elapsed=value)) + '\n')
            stream.write('坏行\n' + json.dumps(dict(event='pred', elapsed=999, percent=50)) + '\n')

    def test_curve_rises_with_elapsed_and_caps_beyond_history(self):
        history = (10, 20, 40, 80, 160)
        self.assertEqual(calibration.estimate(0, history=history), (0, '1分钟内'))
        percent, eta = calibration.estimate(30, history=history)
        self.assertTrue(38 <= percent < 60, percent)  # 中位数曲线给 38，平滑曲线只往上补
        self.assertEqual(eta, '1分钟内')
        self.assertEqual(calibration.estimate(100, history=history), (95, ''))
        self.assertEqual(calibration.estimate(200, history=history), (95, ''))
        long = (100, 400, 900)
        self.assertEqual(calibration.estimate(50, history=long)[1], '5–10分钟')

    def test_mixed_short_and_long_history_keeps_rising(self):
        history = tuple(sorted([4, 6, 8, 12, 15, 18, 20, 21] * 25 + [60, 120, 213, 400, 651, 900, 1500, 2216] * 25))
        values = [calibration.estimate(second, history=history)[0] for second in range(1201)]
        self.assertEqual([second for second in range(1, 1201) if values[second] < values[second - 1]], [])
        for start, end in [(10, 30), (30, 60), (60, 120), (120, 300)]:
            self.assertGreater(values[end], values[start], (start, end))

    def test_todo_ratio_averages_with_curve_and_ignores_single_item(self):
        history = (10, 20, 40, 80, 160)
        plain = calibration.estimate(30, history=history)[0]
        for todo, ratio in [(dict(done=3, total=4), 75), (dict(done=9, total=4), 100), (dict(done=-9, total=4), 0)]:
            self.assertAlmostEqual(calibration.estimate(30, todo, history)[0], 0.75 * plain + 0.25 * ratio, delta=1)
        for todo in (dict(done=1, total=1), dict(done='1', total=2)):
            self.assertEqual(calibration.estimate(30, todo, history)[0], plain)

    def test_default_curve_never_drops_while_turn_runs(self):
        values = [calibration.estimate(second, history=calibration.DEFAULT_LENGTHS)[0] for second in range(700)]
        self.assertEqual([second for second in range(1, 700) if values[second] < values[second - 1]], [])
        self.assertEqual((values[0], values[-1]), (0, 95))

    def test_lengths_use_local_ends_only_when_enough(self):
        self.assertEqual(calibration.lengths(), calibration.DEFAULT_LENGTHS)
        self.write_ends(range(1, 11))
        self.assertEqual(calibration.lengths(), calibration.DEFAULT_LENGTHS)
        self.write_ends(range(11, 41))
        self.assertEqual(calibration.lengths(), tuple(range(1, 41)))
        self.write_ends([0, -5, 41, 49609])
        self.assertEqual(calibration.lengths()[-1], 41)
        with patch.object(calibration.json, 'loads', side_effect=AssertionError('缓存未命中')):
            self.assertEqual(calibration.lengths()[-1], 41)
        (self.root / 'observer-metrics.jsonl').rename(self.root / 'observer-metrics.jsonl.1')
        self.write_ends([42])
        self.assertEqual(calibration.lengths()[-2:], (41, 42))

    def test_metrics_pred_keeps_todo_counts(self):
        sample = session_observer.Sample((), ('读取',), '', turn=(1, 'a', None), percent=40, stage='开发',
                                         eta='1分钟内', todo=dict(done=1, total=3, current=''))
        observer_metrics.record('pred', 'a' * 20, replace(sample, request='开发'), elapsed=12, agent='codex')
        observer_metrics.record('pred', 'b' * 20, replace(sample, request='私密'), elapsed=12, agent='别的')
        row, other = map(json.loads, (self.root / 'observer-metrics.jsonl').read_text().splitlines())
        self.assertEqual((row['request'], row['agent'], other['request'], other['agent']), ('开发', 'codex', '其他', ''))
        self.assertEqual((row['todo_done'], row['todo_total'], row['percent']), (1, 3, 40))
        self.assertEqual((row['shown_percent'], row['shown_eta']), calibration.estimate(12, dict(done=1, total=3)))

    def test_slow_after_is_ninetieth_percentile_and_marks_rows(self):
        self.assertEqual(calibration.slow_after(tuple(range(1, 21))), 19)
        self.assertEqual(calibration.slow_after((5,)), 5)
        member = dict(id='one', sid='session-one', name='项目', status='在跑', agent='codex')
        key = session_observer.identity(member)
        base = session_observer.Sample((), ('读取',), '')
        limit = calibration.slow_after()
        with patch.object(session_observer.observer_pi, 'read_trial', return_value={}):
            for elapsed, slow in [(30, False), (limit + 5, True)]:
                sample = session_observer.replace(base, turn=(1, 'a', time.time() - elapsed))
                row = session_observer.rows([('work', [member])], {key: sample}, {key: member})[0]
                self.assertEqual(row['slow'], slow)
            background = dict(member, status='空闲', own_bg=True)
            sample = session_observer.replace(base, turn=(1, 'a', time.time() - limit - 5))
            row = session_observer.rows([('work', [background])], {key: sample}, {key: background})[0]
            self.assertEqual((row['state'], row['slow']), ('后台运行', False))
            sample = session_observer.replace(base, turn=(1, 'a', time.time() - limit - 5), warning='接口报错')
            self.assertFalse(session_observer.rows([('work', [member])], {key: sample}, {key: member})[0]['slow'])

    def test_summary_scores_shown_progress_over_model(self):
        path = self.root / 'observer-metrics.jsonl'
        rows = [dict(event='pred', anchor='a', turn='t', elapsed=50, percent=10, shown_percent=50),
                dict(event='pred', anchor='a', turn='t', elapsed=50, percent=90),
                dict(event='end', anchor='a', turn='t', elapsed=100, asks_owner=True)]
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        self.assertEqual(observer_metrics.summary(path)['errors'], {'0-10': 1, '10-25': 0, '>25': 1})

    def test_rows_show_curve_and_fall_back_to_model_without_start(self):
        member = dict(id='one', sid='session-one', name='项目', status='在跑', agent='codex')
        key = session_observer.identity(member)
        groups = [('work', [member])]
        base = session_observer.Sample((), ('读取',), '', percent=88, eta='3–5分钟', expires=time.monotonic() + 60)
        with patch.object(session_observer.observer_pi, 'read_trial', return_value={}):
            listed = dict(done=3, total=4, current='')
            for turn, todo, expected in [((1, 'a', time.time() - 30), None, calibration.estimate(30)[0]),
                                         ((1, 'a', time.time() - 30), listed, calibration.estimate(30, listed)[0]),
                                         ((1, 'a', None), None, 88)]:
                sample = session_observer.replace(base, turn=turn, todo=todo)
                row = session_observer.rows(groups, {key: sample}, {key: member})[0]
                self.assertEqual(row['percent'], expected)
            row = session_observer.rows(groups, {key: session_observer.replace(base, turn=(1, 'a', time.time() - 30),
                                                                               warning='接口报错')}, {key: member})[0]
            self.assertIsNone(row['percent'])


if __name__ == '__main__':
    unittest.main()
