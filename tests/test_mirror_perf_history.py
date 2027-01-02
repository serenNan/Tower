"""整机内存历史：每分钟一行、留 7 天、按时段取点、算谁涨得最多。"""
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tower_plugins.machine import mirror_perf_history as history

M, G = 1024 ** 2, 1024 ** 3
NOW = 1_800_000_000


def snap(swap=8 * G, pressure=1, named=None, stale=False, unplaced=0, **totals):
    return {'swap': {'used': swap}, 'memory': {'compressed': 6 * G}, 'pressure': {'value': pressure}, 'stale': stale,
            'plan': {'by_app': named or {}, 'unplaced': unplaced, 'totals': {'apps': 12 * G, 'sessions': 10 * G, 'system': 9 * G, 'tower': G, **totals}}}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / 'sub' / 'h.jsonl'
        patcher = mock.patch.dict(os.environ, {'TOWER_PERF_HISTORY': str(self.file)})
        patcher.start()
        self.addCleanup(patcher.stop)
        def reset():
            history._last = history._sorted = history._pruned = 0
            history.error = None
        reset()
        self.addCleanup(reset)  # 别把写失败的原因留给同一进程里后面的测试

    def lines(self):
        return [json.loads(line) for line in self.file.read_text().splitlines()]

    def test_one_row_a_minute_with_real_numbers(self):
        for at in (0, 15, 30, 58, 75):
            history.record(snap(named={'微信': 2 * G, '飞书': 3 * G, '小应用': 90 * M}), NOW + at)
        rows = self.lines()
        self.assertEqual([row[0] for row in rows], [NOW, NOW + 58])
        self.assertEqual(rows[0][1:], [8192, 6144, 1, {'系统': 9216, '会话': 10240, '应用': 12288, 'Tower': 1024}, {'微信': 2048, '飞书': 3072}])

    def test_stale_or_not_yet_classified_rounds(self):
        history.record(snap(stale=True), NOW)
        self.assertFalse(self.file.exists())
        history.record(snap(apps=0), NOW)  # 刚起来、还没归类：整机数字照记，分类留空，免得算成「涨了 12G」
        self.assertEqual(self.lines()[0][4:], [{}, {}])

    def test_new_processes_without_a_known_owner_do_not_count_as_growth(self):
        """会话刚起的进程还没认出归属时会先算进应用，不能报成那个应用涨了。"""
        history.record(snap(named={'Demo': 2048 * M}), NOW)
        history.record(snap(named={'Demo': 2560 * M}, unplaced=512 * M), NOW + 60)
        self.assertEqual(self.lines()[1][1:], [8192, 6144, 1, {}, {}])
        self.assertEqual(history.series('1h', NOW + 60)['grew'], [])
        history.record(snap(named={'Demo': 2248 * M}, unplaced=199.75 * M), NOW + 120)  # 取整后正好到上榜线，也不能记
        self.assertEqual(history.series('1h', NOW + 120)['grew'], [])
        history.record(snap(named={'Demo': 2048 * M}, unplaced=20 * M, sessions=10 * G + 512 * M), NOW + 125)  # 几秒后认出来了，补一条带分类的
        history.record(snap(), NOW + 130)
        history.record(snap(unplaced=512 * M), NOW + 180)
        self.assertEqual([(row[0] - NOW, bool(row[4])) for row in self.lines()], [(0, True), (60, False), (120, False), (125, True), (180, False)])
        got = history.series('1h', NOW + 180)
        self.assertEqual((got['grew'], got['grew_since'], got['grew_until']), ([['会话', 512]], NOW, NOW + 125))  # 算到哪一刻要说清，不能都当成现在

    def test_peak_is_kept_while_owners_are_unknown(self):
        """电脑忙时五分钟才认一次归属，这期间的高峰和吃紧不能丢。"""
        for late in (0, 8, 40):  # 补分类晚几秒到几十秒，都不能把下一分钟的整机数字顶掉
            with self.subTest(late):
                self.file.unlink(missing_ok=True)
                history._last = history._sorted = 0
                history.record(snap(unplaced=G), NOW)
                history.record(snap(), NOW + late)
                history.record(snap(swap=10 * G, pressure=4, unplaced=G), NOW + 60)
                history.record(snap(unplaced=G), NOW + 120)
                got = history.series('1h', NOW + 120)
                self.assertEqual((got['peak'], max(p[2] for p in got['points'])), ([NOW + 60, 10240], 4))

    def test_write_error_stays_until_a_write_succeeds(self):
        self.file.parent.write_text('')  # 目录位置被文件占了
        history.record(snap(), NOW)
        history.record(snap(stale=True), NOW + 15)  # 这轮不用写，不等于写好了
        self.assertIn('history', history.error)
        self.file.parent.unlink()
        history.record(snap(), NOW + 30)
        self.assertIsNone(history.error)

    def test_two_threads_asking_together_write_one_row(self):
        with mock.patch.object(history.time, 'time', return_value=NOW), ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda _: history.record(snap()), range(40)))
        self.assertEqual(len(self.lines()), 1)

    def test_rows_older_than_a_week_are_dropped(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text(''.join(f'[{NOW - days * 86400},{days},0,1,{{}},{{}}]\n' for days in (9, 8, 6, 1)) + 'broken\n')
        history.record(snap(), NOW)
        self.assertEqual([row[1] for row in self.lines()], [6, 1, 8192])

    def test_write_failure_is_reported_not_raised(self):
        self.file.parent.write_text('')  # 目录位置被文件占了
        history.record(snap(), NOW)
        self.assertIn('history', history.error)

    def test_broken_tail_neither_stops_recording_nor_eats_the_next_row(self):
        """磁盘满时可能只写进半行，甚至断在一个汉字中间。"""
        for tail in (b'[%d,9999,0,1,{"\xe5\xba' % (NOW - 120), b'[%d,9999,0,1,' % (NOW - 120)):
            with self.subTest(tail):
                history._last = history._sorted = history._pruned = 0
                self.file.parent.mkdir(parents=True, exist_ok=True)
                self.file.write_bytes(tail)
                history.record(snap(), NOW)
                history.record(snap(swap=7 * G), NOW + 60)
                self.assertIsNone(history.error)
                self.assertEqual([p[1] for p in history.series('1h', NOW + 60)['points']], [8192, 7168])
        history._pruned = NOW + 60  # 不清理时，新的一行也不能粘在半行后面
        self.file.write_bytes(b'[%d,9999,0,1,' % NOW)
        history.record(snap(), NOW + 120)
        self.assertEqual([p[1] for p in history.series('1h', NOW + 120)['points']], [8192])

    def test_unexpected_data_is_reported_not_raised(self):
        history.record({'stale': False}, NOW)
        self.assertIn('history', history.error)  # 抛出去会让整个采集停掉

    def test_preview_copy_never_writes_the_real_file(self):
        with mock.patch.object(history.docs, 'main_repo', return_value=self.file.parent), mock.patch.dict(os.environ, {'TOWER_PREVIEW': '1'}):
            del os.environ['TOWER_PERF_HISTORY']
            history.record(snap(), NOW)
            self.assertFalse((self.file.parent / '.local').exists())
            os.environ['TOWER_PREVIEW'] = ''
            history.record(snap(), NOW)
            self.assertTrue((self.file.parent / '.local' / 'perf-history.jsonl').exists())

    def test_clock_set_back_keeps_recording_and_hides_future_rows(self):
        history.record(snap(swap=9 * G), NOW + 3600)
        history.record(snap(swap=5 * G), NOW)
        history.record(snap(swap=6 * G), NOW + 60)
        got = history.series('1h', NOW + 60)
        self.assertEqual(([p[1] for p in got['points']], got['peak'][1], got['now'][1]), ([5120, 6144], 6144, 6144))

    def write(self, rows):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows))

    def test_series_keeps_peaks_and_pressure(self):
        self.write([[NOW - 1150, 5000, 0, 1, {}, {}], [NOW - 1000, 9000, 0, 2, {}, {}], [NOW - 950, 6000, 0, 1, {}, {}], [NOW - 10, 7000, 0, 1, {}, {}]])
        got = history.series('24h', NOW)
        self.assertEqual([p[1:] for p in got['points']], [[9000, 2], [7000, 1]])  # 同一格里只留最高，尖峰不能被抹平
        self.assertEqual((got['peak'], got['now']), ([NOW - 1000, 9000], [NOW - 10, 7000]))
        self.assertEqual((got['start'], got['end'], got['first']), (NOW - 86400, NOW, NOW - 1150))
        hour = history.series('1h', NOW)
        self.assertEqual((got['gap'], hour['gap'], hour['start']), (3600, 300, NOW - 3600))  # 一小时档断 5 分钟以上就不连线
        self.assertEqual(history.series('乱写', NOW)['start'], NOW - 86400)

    def test_who_grew_most(self):
        parts = {'系统': 9000, '会话': 10000, '应用': 12000, 'Tower': 1000}
        self.write([[NOW - 90000, 1, 0, 1, {'会话': 1}, {'微信': 1}], [NOW - 7000, 1, 0, None, {}, {}],
                    [NOW - 6000, 1, 0, 1, parts, {'微信': 1000, '飞书': 3000, 'QQ': 800}],
                    [NOW - 10, 1, 0, 1, {**parts, '会话': 12500}, {'微信': 1900, '飞书': 2500, 'QQ': 900, 'Xcode': 4000}]])
        got = history.series('24h', NOW)
        self.assertEqual(got['grew'], [['Xcode', 3900], ['会话', 2500], ['微信', 900]])  # 涨得少的、降的不提；「应用」是合计，不跟单个应用重复说
        self.assertEqual(got['grew_since'], NOW - 6000)

    def test_app_crossing_the_listing_line_is_not_a_big_jump(self):
        history.record(snap(named={'甲': 199 * M, '乙': 99 * M}), NOW)
        history.record(snap(named={'甲': 201 * M, '乙': 290 * M}), NOW + 60)
        self.assertEqual(history.series('1h', NOW + 60)['grew'], [])  # 甲只涨 2M；乙起点没记，只按「刚好不到 100M」算

    def test_no_history_yet(self):
        got = history.series('7d', NOW)
        self.assertEqual((got['points'], got['peak'], got['now'], got['grew'], got['first']), ([], None, None, [], None))

    def test_week_of_rows_stays_small_and_quick(self):
        import time
        apps = {f'应用名字{i}': 1000 + i for i in range(14)}
        self.write([[NOW - 604800 + i * 60, 8000 + i % 500, 6000, 1, {'系统': 9000, '会话': 10000, '应用': 12000, 'Tower': 1000}, apps] for i in range(10080)])
        self.assertLess(self.file.stat().st_size, 6 * M)
        began = time.process_time()
        self.assertIn(len(history.series('7d', NOW)['points']), (168, 169))
        self.assertLess(time.process_time() - began, 0.5)


if __name__ == '__main__':
    unittest.main()
