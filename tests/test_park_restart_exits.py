"""重启后在途作业必须有出口：中断的作业先撤销保号再标 failed（可删除、可重新停放），
窗口已关的仍走 continue 续放；服务启动时只跑一次 recover，异常不许拖垮服务。
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tests.park_self_fixture import SelfFixture, ps, PARK_ID  # noqa: E402

import tower_plugins.parking.park_chain as park_chain  # noqa: E402
import tower_plugins.parking.park_delete as park_delete  # noqa: E402
import tower_plugins.parking.park_service as park_service  # noqa: E402


class AbandonTest(SelfFixture):
    """保号中（prepared）的作业重启后被中断：撤销保号 -> failed -> 可删、可重停。"""

    def setUp(self):
        super().setUp()
        self.calls = []
        patcher = mock.patch.object(park_chain, '_tasks', side_effect=self.record)
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, *argv, **_kw):
        self.calls.append(list(argv))
        return '{}'

    def job(self, **fields):
        job = ps.read_job(PARK_ID)
        job.update(fields)
        ps.write_job(PARK_ID, job)
        return job

    def test_interrupted_unprepared_job_becomes_failed_and_deletable(self):
        self.job(stage='prepare', status='running', prepared=True)
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed', job)
        self.assertFalse(job['prepared'], '保号必须撤销，否则作业删不掉、会话也停不了')
        self.assertIn('保号已撤销', job['reason'])
        self.assertEqual([c[0] for c in self.calls], ['park-unprepare'])
        argv = self.calls[0]
        self.assertEqual(argv[argv.index('--park-id') + 1], PARK_ID)
        self.assertEqual(argv[argv.index('--generation') + 1], self.meta['generation'])
        self.assertEqual(argv[argv.index('--expect-pane') + 1], self.meta['origin']['pane'])
        self.assertIsNone(park_delete.deletable(ps.read_job(PARK_ID)), '撤销保号后页面要能删')

    def test_never_prepared_job_is_failed_without_touching_the_ledger(self):
        self.job(stage='doc', status='running', prepared=False)
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(self.calls, [], '没保号就不该调 park-unprepare')
        self.assertIsNone(park_delete.deletable(job))

    def test_unprepare_refusal_keeps_park_held_and_says_so(self):
        self.job(stage='prepare', status='running', prepared=True)

        def boom(*_a, **_k):
            raise park_chain.Refused('台账代次不符')
        self.calls.clear()
        with mock.patch.object(park_chain, '_tasks', side_effect=boom):
            self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertTrue(job['prepared'], '撤不掉就不能假装撤掉了')
        self.assertIn('保号没撤掉', job['reason'])
        self.assertIn('代次不符', job['reason'])
        with self.assertRaises(ValueError):
            park_delete.deletable(job)  # 保号还在，删不掉（不会静默放号）

    def test_corrupt_job_with_park_held_in_ledger_unprepares_and_keeps_its_word(self):
        """作业文件读不出时保号与否只能看台账：台账还保着号就必须撤，否则文案说「可删除」是骗人。"""
        ps.job_path(PARK_ID).write_text('{坏档', encoding='utf-8')
        Path(os.environ['TOWER_TASKS_FILE']).write_text(
            json.dumps({'tasks': [{'id': '1', 'state': 'parked',
                                   'parked': {'park_id': PARK_ID}}]}), encoding='utf-8')
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertEqual([c[0] for c in self.calls], ['park-unprepare'], '台账说保着号就得撤')
        self.assertFalse(job['prepared'])
        self.assertIn('保号已撤销', job['reason'])

    def test_corrupt_job_without_ledger_park_does_not_touch_the_ledger(self):
        ps.job_path(PARK_ID).write_text('{坏档', encoding='utf-8')
        Path(os.environ['TOWER_TASKS_FILE']).write_text(json.dumps({'tasks': []}), encoding='utf-8')
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(self.calls, [], '台账没有保号记录就不该调 park-unprepare')
        self.assertIn('或删除', job['reason'])
        self.assertIsNone(park_delete.deletable(job))

    def test_corrupt_job_with_unreadable_ledger_says_manual_work_needed(self):
        ps.job_path(PARK_ID).write_text('{坏档', encoding='utf-8')
        Path(os.environ['TOWER_TASKS_FILE']).write_text('{坏档', encoding='utf-8')
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(self.calls, [], '判不了就不能瞎撤')
        self.assertIn('保号状态未知', job['reason'])
        self.assertIn('人工处理', job['reason'])
        self.assertNotIn('或删除', job['reason'], '判不了保号时不能承诺可删除')

    def test_draft_job_left_by_create_is_collected_and_deletable(self):
        """create 写完作业、run 还没起就重启：留下一条 deletable 不认的孤儿，重启要收口。"""
        self.job(stage='check', status='draft')
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertTrue(job['abandoned'])
        self.assertEqual(self.calls, [], 'draft 还没开始跑，不该有保号要撤')
        self.assertIsNone(park_delete.deletable(job), '孤儿记录必须能删')

    def test_already_interrupted_with_open_window_is_still_collected(self):
        """旧版只把作业标 interrupted 就走了；重跑 recover 必须把它也收口，不能永远卡在那里。"""
        self.job(stage='prepare', status='interrupted', prepared=True)
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertFalse(job['prepared'])
        self.assertIsNone(park_delete.deletable(job))

    def test_closed_job_stays_interrupted_for_continue(self):
        self.job(stage='release', status='closing', prepared=True, closed=True)
        self.assertEqual(park_service.recover(), 1)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'interrupted', '窗口已关的作业要留给 continue 续放，不能改成 failed')
        self.assertTrue(job['prepared'])
        self.assertEqual(self.calls, [])

    def test_confirming_and_resume_states_still_have_retry(self):
        for status, expected, stage in (('confirming', 'failed', 'doc'),
                                        ('resuming', 'resume_failed', 'parked'),
                                        ('awaiting_ack', 'resume_failed', 'parked')):
            ps.write_job(PARK_ID, {'stage': stage, 'status': status})
            park_service.recover()
            row = park_service._safe(ps.load(PARK_ID)[0])
            self.assertEqual(row['status'], expected, status)
            self.assertTrue(row['can_delete'] or expected == 'resume_failed',
                            f'{status} 重启后既不能删也不能恢复，等于卡死')


class StartupTest(unittest.TestCase):
    def server(self):
        import importlib.util
        sd = Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'
        spec = importlib.util.spec_from_file_location('mirror_server', sd / 'mirror_server.py')
        srv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(srv)
        return srv

    def test_recover_runs_exactly_once_at_server_startup(self):
        """真跑一次 main：recover 必须被调且只调 1 次（重启收口不能漏、也不能每次刷新重跑）。"""
        srv = self.server()
        started = []

        class Server:
            hosts = None

            def __init__(self, addr, handler):
                started.append(addr)

            def serve_forever(self):
                pass

        bind = srv.bind_servers
        with mock.patch.object(park_service, 'recover', return_value=0) as recovered, \
                mock.patch.object(srv, 'bind_servers', lambda *a: bind(*a, server_cls=Server)), \
                mock.patch.object(srv, 'resolve', return_value='10.0.0.9'), \
                mock.patch.object(srv, 'check_ip'), \
                mock.patch.object(srv, 'mirror_hosts'), \
                mock.patch.object(srv.threading, 'Thread'), \
                mock.patch.object(srv, 'stuck_notify'), \
                mock.patch.object(srv, 'idle_sweep'), mock.patch.object(srv, 'heavy_guard'), \
                mock.patch.object(srv, 'mirror_model_catalog'), \
                mock.patch.object(srv, 'mirror_plugins') as mp, \
                mock.patch.object(srv.log_rotate, 'rotate_all'), \
                mock.patch.object(srv, 'watchdog', side_effect=SystemExit(0)):
            with self.assertRaises(SystemExit):
                srv.main(['--port', '8799', '--bind', 'en0'])
        mp.start.assert_called_once_with()
        self.assertEqual(started, [('10.0.0.9', 8799)])

    def test_recover_failure_does_not_stop_the_service(self):
        from tower_plugins.parking import hooks as park_hooks
        with mock.patch.object(park_hooks, '_recovered', False), mock.patch.object(park_service, 'recover', side_effect=OSError('盘坏了')):
            self.assertEqual(park_hooks.start(), 0, '读盘出错也要让服务起得来')
        with mock.patch.object(park_hooks, '_recovered', False), mock.patch.object(park_service, 'recover', return_value=3) as got:
            self.assertEqual(park_hooks.start(), 3)
        got.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
