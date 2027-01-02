"""实时 CPU 占用：Job 累计时间、差分采样、状态通道、GUI 文案。"""
import ctypes
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tower_app.remote_test import admission, execution, gui, policy, winjob
from tower_app.remote_test.locking import FileLock
from tower_app.remote_test.service import WindowsService


class MeterTests(unittest.TestCase):
    def test_first_sample_has_no_baseline(self):
        meter = execution.CpuMeter()
        self.assertIsNone(meter.sample(1.0, 10, 0.0))
        self.assertEqual(meter.sample(2.0, 10, 1.0), 10)

    def test_share_is_whole_machine_and_clamped(self):
        meter = execution.CpuMeter()
        meter.sample(100.0, 4, 0.0)
        self.assertEqual(meter.sample(110.0, 4, 1.0), 100)  # 250% → 夹到 100

    def test_zero_cores_zero_elapsed_and_backwards_clock_give_no_sample(self):
        meter = execution.CpuMeter()
        meter.sample(5.0, 0, 0.0)
        self.assertIsNone(meter.sample(6.0, 0, 1.0))
        meter.sample(5.0, 2, 0.0)
        self.assertIsNone(meter.sample(5.0, 2, 0.0))
        self.assertIsNone(meter.sample(4.0, 2, 1.0))

    def test_missing_counter_keeps_baseline(self):
        meter = execution.CpuMeter()
        meter.sample(5.0, 2, 0.0)
        self.assertIsNone(meter.sample(None, 2, 1.0))
        self.assertEqual(meter.sample(9.0, 2, 1.0), 100)

    def test_due_gates_to_one_sample_per_second(self):
        meter = execution.CpuMeter()
        self.assertTrue(meter.due(0.0))
        meter.sample(1.0, 4, 0.0)
        self.assertFalse(meter.due(0.25))
        self.assertFalse(meter.due(0.99))
        self.assertTrue(meter.due(1.0))


class JobTests(unittest.TestCase):
    def test_accounting_struct_is_windows_layout(self):
        from ctypes import wintypes as w
        fields = winjob.JobAccounting._fields_
        self.assertEqual([name for name, _ in fields],
                         ['user', 'kernel', 'period_user', 'period_kernel',
                          'faults', 'total', 'active', 'terminated'])
        self.assertEqual([type_ for _, type_ in fields[:4]], [ctypes.c_int64] * 4)
        self.assertTrue(all(type_ is w.DWORD for _, type_ in fields[4:]))

    def test_cpu_time_reads_job_handle_as_seconds(self):
        api = Mock()
        api.create_job.return_value = 11
        api.cpu_time.return_value = 1.5
        with winjob.WinJob(20, 2048, api=api) as job:
            self.assertEqual(job.cpu_time(), 1.5)
        api.cpu_time.assert_called_once_with(11)

    def test_native_cpu_time_sums_user_and_kernel_ticks(self):
        native = winjob.Native.__new__(winjob.Native)
        native.k = Mock()

        def query(job, info_class, data, size, _):
            # 大小随平台 ctype 宽度（Windows 上 JobAccounting 正好 48 字节）。
            self.assertEqual((job, info_class, size),
                             (7, 1, ctypes.sizeof(winjob.JobAccounting)))
            pointer = ctypes.cast(data, ctypes.POINTER(winjob.JobAccounting))
            pointer.contents.user = 20_000_000
            pointer.contents.kernel = 5_000_000  # 100ns 单位 → 2.5 秒
            return 1

        native.k.QueryInformationJobObject.side_effect = query
        self.assertEqual(native.cpu_time(7), 2.5)


class MonitorPublishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = admission.Admission(self.root, boot='boot', tick=lambda: 100)
        policy.heartbeat(self.root, 'gui', boot='boot', tick=100)
        policy.update(self.root, enabled=True)
        self.request = {'request_id': '100000-' + 'a' * 32, 'identity_digest': 'a' * 64,
                        'project_id': 'p', 'test': 'tests/a.py', 'timeout': 300,
                        'reserve_send_at_utc': 100, 'reserve_not_after_utc': 160}
        self.rid = self.store.reserve(self.request, now=100)['request_id']
        self.store.phase(self.rid, 'running', ran=True)
        self.job = Mock()
        self.job.memory_exceeded.return_value = False

    def monitor(self, ticks, cpu_times, step=1.0):
        clock = {'t': 0.0}

        def sleep(_):
            clock['t'] += step

        self.job.poll.side_effect = [None] * (len(ticks) - 1) + [0]
        self.job.cpu_time.side_effect = cpu_times
        with patch.object(execution.time, 'sleep', side_effect=sleep), \
             patch.object(execution.time, 'monotonic', side_effect=lambda: clock['t']), \
             patch.object(execution.os, 'cpu_count', return_value=4):
            return execution.monitor(self.store, self.rid, self.job, policy.read(self.root),
                                     self.root / 'log', lambda data: None)

    def test_actual_cpu_lands_on_admission_record(self):
        self.assertEqual(self.monitor([1, 2], [1.0, 2.0])['code'], 'completed')
        self.assertEqual(self.store.snapshot(self.rid)['cpu_actual'], 25)

    def test_first_loop_publishes_pending_then_value_change_is_rate_limited(self):
        with patch.object(execution, 'publish') as publish:
            self.monitor([1, 2, 3, 4], [1.0, 2.0, 3.0, 4.0])
        self.assertEqual([call.args[2] for call in publish.call_args_list], [None, 25])

    def test_sub_second_polls_neither_sample_nor_write(self):
        # 0.25 秒轮询 5 次（t=0…1.0）：只有首尾两次真读 Job，写盘也只有那两次。
        with patch.object(execution, 'publish') as publish:
            self.monitor([1, 2, 3, 4, 5], [1.0, 2.0], step=0.25)
        self.assertEqual(self.job.cpu_time.call_count, 2)
        self.assertEqual([call.args[2] for call in publish.call_args_list], [None, 25])

    def test_sample_cpu_skips_job_read_inside_window(self):
        job = Mock()
        job.cpu_time.return_value = 5.0
        meter = execution.CpuMeter()
        with patch.object(execution.time, 'monotonic', side_effect=[0.0, 0.3]), \
             patch.object(execution, 'publish') as publish:
            shown = execution.sample_cpu(self.store, self.rid, job, meter, execution.PENDING)
            again = execution.sample_cpu(self.store, self.rid, job, meter, shown)
        self.assertIsNone(shown)
        self.assertIs(again, shown)
        self.assertEqual(job.cpu_time.call_count, 1)
        publish.assert_called_once_with(self.store, self.rid, None)

    def test_status_carries_cpu_actual_through_public_record(self):
        # 真实运行时 worker 持 worker.lock；持锁期间 status 才把在途记录当 active。
        service = WindowsService.__new__(WindowsService)
        service.root, service.registry, service.store = self.root, self.root, self.store
        with FileLock(self.root / 'worker.lock'), \
             patch.object(execution, 'publish', wraps=execution.publish) as publish:
            self.monitor([1, 2, 3], [1.0, 3.0, 4.0])
            publish.assert_called_with(self.store, self.rid, 25)
            self.assertEqual(service.status()['active']['cpu_actual'], 25)

    def test_idle_status_has_no_actual(self):
        service = WindowsService.__new__(WindowsService)
        service.root, service.registry, service.store = self.root, self.root, self.store
        self.assertIsNone(service.status()['active'])


class CpuLineTests(unittest.TestCase):
    def test_running_line_shows_actual_and_limit(self):
        self.assertEqual(gui.cpu_line({'active': {'test': 'x', 'cpu_actual': 37}, 'cpu_percent': 80}),
                         '实际占用 37% / 上限 80%')

    def test_idle_line_shows_dash_only(self):
        self.assertEqual(gui.cpu_line({'active': None, 'cpu_percent': 80}), '实际占用 —')

    def test_running_without_sample_keeps_limit(self):
        self.assertEqual(gui.cpu_line({'active': {'test': 'x'}, 'cpu_percent': 20}),
                         '实际占用 — / 上限 20%')

    def test_unconfirmed_descendants_line_hides_actual(self):
        self.assertEqual(gui.cpu_line({'active': {'cpu_actual': 37}, 'cpu_percent': 20,
                                       'descendants_unconfirmed': True}),
                         '实际占用 — / 上限 20%')


class GuiRefreshTests(unittest.TestCase):
    def control(self, current):
        control = gui.Controls.__new__(gui.Controls)
        control.root, control.instance, control.window = Path('/unused'), 'gui', Mock()
        control.view, control.enabled, control.percent, control.closing, control.service = Mock(), False, 20, False, Mock()
        control.cleanup_worker = Mock()
        control.cleanup_worker.is_alive.return_value = True
        control.service.status.return_value = current
        return control

    def test_refresh_shows_cpu_usage(self):
        control = self.control({'active': {'phase': 'running', 'test': 'x', 'cpu_actual': 37},
                                'enabled': True, 'stop_generation': 0, 'cpu_percent': 80})
        with patch.object(policy, 'heartbeat'):
            control.refresh()
        shown = control.view.show.call_args.kwargs
        self.assertEqual((shown['usage'], shown['ratio'], shown['percent']), ('实际占用 37% / 上限 80%', .37, 80))

    def test_failed_status_clears_cpu_line(self):
        control = self.control({})
        control.service.status.side_effect = OSError('boom')
        with patch.object(policy, 'heartbeat'):
            control.refresh()
        shown = control.view.show.call_args.kwargs
        self.assertEqual((shown['usage'], shown['ratio']), ('实际占用 —', 0))


if __name__ == '__main__':
    unittest.main()
