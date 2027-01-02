"""自动清理：所有进程查询、信号均 mock，状态仅写临时目录。"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.machine.mirror_perf as perf
import tower_plugins.machine.mirror_perf_clean as clean
from tests.test_mirror_perf import SYSCTL, VM

G = 1024 ** 3


class CleanFixture(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / 'state' / 'clean.json'
        self.enterContext(mock.patch.dict(os.environ, {
            'TOWER_MIRROR_PERF_CLEAN': str(self.path), 'TOWER_PERF_AUTOCLEAN': '1',
            'TOWER_PERF_HISTORY': str(Path(tmp) / 'history.jsonl')}))  # 采集循环会顺手记历史，别写进真文件
        self.kill = self.enterContext(mock.patch.object(clean.os, 'kill'))
        self.run = self.enterContext(mock.patch.object(clean.subprocess, 'run', side_effect=self.command))
        self.cleaner = clean.Cleaner()
        self.procs = [{'pid': 42, 'name': 'chronod', 'rss': int(6.5 * G)},
                      {'pid': 43, 'name': 'claude', 'rss': 8 * G},
                      {'pid': 44, 'name': 'codex', 'rss': 8 * G},
                      {'pid': 45, 'name': 'voice', 'rss': 8 * G}]

    def command(self, cmd, **kw):
        self.assertEqual(cmd[:3], ['ps', '-p', '42'])
        self.assertEqual(cmd[3], '-o')
        self.assertTrue(kw['check'])
        self.assertEqual(kw['timeout'], 3)
        return mock.Mock(stdout='/usr/libexec/chronod\n' if cmd[4] == 'comm=' else str(os.getuid()))


class CleanerTests(CleanFixture):
    def test_above_threshold_kills_only_verified_chronod_and_records_rss(self):
        self.assertTrue(self.cleaner.perform(self.procs, now=100))
        self.kill.assert_called_once_with(42, signal.SIGTERM)
        self.assertEqual([call.args[0] for call in self.run.call_args_list],
                         [['ps', '-p', '42', '-o', 'uid='], ['ps', '-p', '42', '-o', 'comm='],
                          ['ps', '-p', '42', '-o', 'uid=']])
        self.assertEqual(self.cleaner.last_clean, {
            'at': 100, 'pid': 42, 'freed_bytes': int(6.5 * G), 'ok': True, 'error': None})

    def test_threshold_is_strict_and_other_processes_are_ignored(self):
        for rss in (0, 3 * G - 1, 3 * G):
            self.procs[0]['rss'] = rss
            self.assertFalse(self.cleaner.perform(self.procs, now=100))
        self.assertIsNone(self.cleaner.last_clean)
        self.kill.assert_not_called()
        self.run.assert_not_called()

    def test_thirty_minute_boundary_and_restart_preserve_cooldown(self):
        self.cleaner.perform(self.procs, now=100)
        restarted = clean.Cleaner()
        self.assertFalse(restarted.perform(self.procs, now=1899.99))
        self.assertEqual(restarted.last_clean, self.cleaner.last_clean)
        self.assertTrue(restarted.perform(self.procs, now=1900))
        self.assertEqual(self.kill.call_count, 2)

    def test_second_attempt_in_memory_is_rate_limited_even_when_file_disappears(self):
        self.cleaner.perform(self.procs, now=100)
        self.path.unlink()
        self.assertFalse(self.cleaner.perform(self.procs, now=101))
        self.kill.assert_called_once()

    def test_multiple_chronod_processes_still_allow_only_one_signal_per_window(self):
        self.procs.append({'pid': 46, 'name': 'chronod', 'rss': 7 * G})
        self.assertTrue(self.cleaner.perform(self.procs, now=100))
        self.assertFalse(self.cleaner.perform(self.procs, now=101))
        self.kill.assert_called_once_with(42, signal.SIGTERM)

    def test_pid_reuse_or_owner_change_after_selection_is_refused_and_rate_limited(self):
        for comm, uid, reason in (('/bin/codex', os.getuid(), 'chronod'),
                                  ('/usr/libexec/chronod', os.getuid() + 1, 'user')):
            with self.subTest(comm=comm, uid=uid):
                self.path.unlink(missing_ok=True)
                worker = clean.Cleaner()
                owners = iter((str(os.getuid()), str(uid)))
                self.run.side_effect = lambda cmd, **kw: mock.Mock(stdout=comm if cmd[-1] == 'comm=' else next(owners))
                self.assertTrue(worker.perform(self.procs, now=100))
                self.assertFalse(worker.last_clean['ok'])
                self.assertIn(reason, worker.last_clean['error'])
                self.assertFalse(worker.perform(self.procs, now=101))
        self.kill.assert_not_called()

    def test_foreign_chronod_is_skipped_before_cooldown_is_reserved(self):
        foreign = {'pid': 41, 'name': 'chronod', 'rss': 8 * G}
        self.run.side_effect = lambda cmd, **kw: mock.Mock(stdout=str(os.getuid() + 1)) if cmd[2] == '41' else self.command(cmd, **kw)
        self.assertFalse(self.cleaner.perform([foreign], now=100))
        self.assertIsNone(self.cleaner.last_clean)
        self.assertFalse(self.path.exists())
        self.assertTrue(self.cleaner.perform([foreign] + self.procs, now=101))
        self.kill.assert_called_once_with(42, signal.SIGTERM)

    def test_future_timestamp_is_ignored_after_restart_and_in_memory(self):
        self.cleaner.perform(self.procs, now=200)
        for worker in (clean.Cleaner(), self.cleaner):
            with self.subTest(restarted=worker is not self.cleaner):
                self.assertIsNone(worker.load(now=100))
                self.assertTrue(worker.perform(self.procs, now=100))
                self.assertEqual(worker.last_clean['at'], 100)
                self.assertEqual(json.loads(self.path.read_text()), worker.last_clean)
                self.path.write_text(json.dumps({**worker.last_clean, 'at': 200}))

    def test_owner_query_failure_does_not_reserve_cooldown_or_signal(self):
        self.run.side_effect = subprocess.TimeoutExpired('ps', 3)
        self.assertFalse(self.cleaner.perform(self.procs, now=100))
        self.assertIsNone(self.cleaner.last_clean)
        self.assertIn('timed out', self.cleaner.error)
        self.kill.assert_not_called()
        self.run.side_effect = self.command
        self.assertTrue(self.cleaner.perform(self.procs, now=101))

    def test_signal_and_query_failures_are_recorded_without_retry_storm(self):
        for error in (ProcessLookupError('gone'), PermissionError('denied')):
            with self.subTest(error=error):
                self.path.unlink(missing_ok=True)
                worker = clean.Cleaner()
                self.kill.reset_mock()
                self.kill.side_effect = error if isinstance(error, OSError) else None
                self.run.side_effect = self.command if isinstance(error, OSError) else error
                self.assertTrue(worker.perform(self.procs, now=100))
                self.assertFalse(worker.last_clean['ok'])
                self.assertIn(str(error), worker.last_clean['error'])
                self.assertFalse(worker.perform(self.procs, now=101))
                self.assertLessEqual(self.kill.call_count, 1)
                self.assertEqual(clean.Cleaner().load(), worker.last_clean)

    def test_disabled_environment_is_read_at_call_time(self):
        with mock.patch.dict(os.environ, {'TOWER_PERF_AUTOCLEAN': '0'}):
            self.assertFalse(self.cleaner.perform(self.procs, now=100))
        self.run.assert_not_called()
        self.kill.assert_not_called()
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(clean, '_store_path', return_value=self.path):
            self.assertTrue(self.cleaner.perform(self.procs, now=100))
        self.kill.assert_called_once()

    def test_attempt_is_persisted_before_signal_and_result_after_signal(self):
        def kill(pid, sig):
            stored = json.loads(self.path.read_text())
            self.assertEqual((stored['at'], stored['pid'], stored['ok']), (100, 42, False))
        self.kill.side_effect = kill
        self.cleaner.perform(self.procs, now=100)
        self.assertEqual(json.loads(self.path.read_text()), self.cleaner.last_clean)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_final_save_failure_keeps_restart_cooldown_and_reports_error(self):
        original_save = self.cleaner._save
        def save():
            if self.kill.called:
                raise PermissionError('final write denied')
            original_save()
        with mock.patch.object(self.cleaner, '_save', side_effect=save):
            self.assertTrue(self.cleaner.perform(self.procs, now=100))
        self.assertTrue(self.cleaner.last_clean['ok'])
        self.assertIn('final write denied', self.cleaner.error)
        self.assertFalse(clean.Cleaner().perform(self.procs, now=101))
        self.kill.assert_called_once_with(42, signal.SIGTERM)

    def test_corrupt_state_is_reported_once_and_replaced_after_attempt(self):
        self.path.parent.mkdir()
        for contents in ('bad json', '[]', '{"at": "bad"}'):
            self.path.write_text(contents)
            worker = clean.Cleaner()
            self.assertIsNone(worker.load(now=100))
            self.assertIn('chronod clean state:', worker.error)
            worker.error = None
            worker.load(now=100)
            self.assertIsNone(worker.error)
            self.kill.side_effect = PermissionError('denied') if contents == '[]' else None
            self.assertTrue(worker.perform(self.procs, now=100))
            self.assertEqual(worker.last_clean['ok'], contents != '[]')
            self.assertEqual(json.loads(self.path.read_text()), worker.last_clean)

    def test_write_failure_does_not_signal(self):
        with mock.patch.object(clean.safe_save, 'write', side_effect=PermissionError('read only')):
            self.assertTrue(self.cleaner.perform(self.procs, now=100))
        self.assertIn('read only', self.cleaner.last_clean['error'])
        self.assertFalse(self.cleaner.perform(self.procs, now=101))
        self.kill.assert_not_called()

    def test_store_path_uses_runtime_environment_and_main_repo_local(self):
        self.assertEqual(clean._store_path(), self.path)
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(clean.docs, 'main_repo', return_value=Path('/repo')):
            self.assertEqual(clean._store_path(), Path('/repo/.local/mirror-perf-clean.json'))

    def test_nonpositive_pid_never_signals_a_process_group(self):
        for pid in (0, -1):
            self.procs[0]['pid'] = pid
            self.assertFalse(self.cleaner.perform(self.procs, now=100))
        self.kill.assert_not_called()


class CollectorCleanTests(CleanFixture):
    def test_corrupt_state_is_only_reported_in_last_error_for_one_collection(self):
        self.path.parent.mkdir()
        self.path.write_text('bad json')
        self.run.side_effect = lambda cmd, **kw: mock.Mock(stdout=SYSCTL if cmd[0] == 'sysctl' else VM if cmd[0] == 'vm_stat' else '42 1024 0 0:00.00 /usr/libexec/chronod')
        with mock.patch.object(perf, '_cleaner', self.cleaner), mock.patch.object(perf, '_cache', {}), \
                mock.patch.object(perf, '_processes', []), mock.patch.object(perf, '_schedule'):
            self.assertTrue(perf.refresh(100))
            self.assertIn('chronod clean state:', perf.snapshot(100)['last_error'])
            self.assertIsNone(perf.snapshot(100)['last_clean'])
            self.assertTrue(perf.refresh(101))
            self.assertIsNone(perf.snapshot(101)['last_error'])
        self.kill.assert_not_called()

    def test_next_successful_collection_clears_error_but_keeps_failure_history(self):
        self.kill.side_effect = PermissionError('denied')
        self.cleaner.perform(self.procs, now=100)
        record = self.cleaner.last_clean.copy()
        restarted = clean.Cleaner()
        restarted.load(now=101)
        self.assertIsNone(restarted.error)
        with mock.patch.object(perf, '_cleaner', self.cleaner), mock.patch.object(perf, '_cache', {}), \
                mock.patch.object(perf, '_processes', []), mock.patch.object(perf, '_schedule'):
            perf._publish()
            self.assertIn('denied', perf.snapshot(100)['last_error'])
            self.run.side_effect = lambda cmd, **kw: mock.Mock(stdout=SYSCTL if cmd[0] == 'sysctl' else VM if cmd[0] == 'vm_stat' else '42 1024 0 0:00.00 /usr/libexec/chronod')
            self.assertTrue(perf.refresh(101))
            self.assertIsNone(perf.snapshot(101)['last_error'])
            self.assertEqual(perf.snapshot(101)['last_clean'], record)

    def test_loop_cleans_then_immediately_refreshes_and_snapshot_only_reads_cache(self):
        large = '42 6815744 0 0:00.00 /usr/libexec/chronod\n'
        small = '42 1024 0 0:00.00 /usr/libexec/chronod\n'
        def command(cmd, **kw):
            if cmd[0] == 'ps' and '-p' in cmd:
                return self.command(cmd, **kw)
            return mock.Mock(stdout=SYSCTL if cmd[0] == 'sysctl' else VM if cmd[0] == 'vm_stat'
                             else small if self.kill.called else large)
        self.run.side_effect = command
        with mock.patch.object(perf, '_cleaner', self.cleaner), mock.patch.object(perf, '_cache', {}), \
                mock.patch.object(perf, '_processes', []), mock.patch.object(perf, '_schedule'), \
                mock.patch.object(perf.time, 'time', return_value=100), \
                mock.patch.object(perf.time, 'sleep', side_effect=RuntimeError('stop')):
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                perf._loop()
            self.kill.assert_called_once_with(42, signal.SIGTERM)
            self.assertEqual(sum(c.args[0][0] == 'sysctl' for c in self.run.call_args_list), 2)
            self.run.reset_mock()
            with mock.patch.object(Path, 'read_text', side_effect=AssertionError('request disk access')):
                data = perf.snapshot(100)
            self.run.assert_not_called()
            self.assertEqual(data['chronod']['memory'], 1024 ** 2)
            self.assertEqual(data['last_clean'], self.cleaner.last_clean)
            self.assertEqual(data['level'], 'normal')
            data['last_clean']['ok'] = False
            self.assertTrue(perf.snapshot(100)['last_clean']['ok'])

    def test_failed_collection_does_not_clean_stale_process_data(self):
        with mock.patch.object(perf, '_cleaner', self.cleaner), mock.patch.object(perf, '_cache', {}), \
                mock.patch.object(perf, '_processes', self.procs), mock.patch.object(perf, 'refresh', return_value=False), \
                mock.patch.object(perf.time, 'sleep', side_effect=RuntimeError('stop')):
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                perf._loop()
            self.kill.assert_not_called()
            self.assertIsNone(perf.snapshot(100)['last_clean'])

    def test_signal_failure_is_published_to_snapshot_and_last_error(self):
        self.kill.side_effect = PermissionError('denied')
        with mock.patch.object(perf, '_cleaner', self.cleaner), mock.patch.object(perf, '_cache', {}), \
                mock.patch.object(perf, '_processes', self.procs), mock.patch.object(perf, 'refresh', return_value=True), \
                mock.patch.object(perf.time, 'time', return_value=100), \
                mock.patch.object(perf.time, 'sleep', side_effect=RuntimeError('stop')):
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                perf._loop()
            data = perf.snapshot(100)
            self.assertFalse(data['last_clean']['ok'])
            self.assertIn('denied', data['last_error'])
            self.assertIn('denied', data['last_clean']['error'])

    def test_restart_record_is_published_even_when_collection_fails(self):
        self.cleaner.perform(self.procs, now=100)
        restarted = clean.Cleaner()
        with mock.patch.object(perf, '_cleaner', restarted), mock.patch.object(perf, '_cache', {}), \
                mock.patch.object(perf, '_processes', []), mock.patch.object(perf, 'refresh', return_value=False), \
                mock.patch.object(perf.time, 'sleep', side_effect=RuntimeError('stop')):
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                perf._loop()
            self.assertEqual(perf.snapshot(101)['last_clean'], self.cleaner.last_clean)


if __name__ == '__main__':
    unittest.main()
