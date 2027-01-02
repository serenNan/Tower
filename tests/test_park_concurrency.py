"""新增链的并发及中断反例。"""
import threading
from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID, GEN


class ConcurrentTest(SelfFixture):
    def test_confirmation_worker_starts_after_unlock(self):
        import tower_plugins.parking.mirror_park_actions as actions
        import tower_plugins.parking.park_lock as park_lock
        self.meta.update(approval_kind='user')
        self.meta['origin']['parent_session'] = ''
        ps.write(self.meta, '未提交')
        self.submit()
        observed = []
        def start(_pid):
            def probe():
                token = park_lock.acquire(PARK_ID)
                observed.append(token is not None)
                park_lock.release_lock(token)
            thread = threading.Thread(target=probe)
            thread.start()
            thread.join(1)
        with patch.object(actions, '_continue', side_effect=start):
            code, _ = actions.confirm_user(PARK_ID, {'confirm': True, 'generation': GEN,
                      'body_sha256': ps.read_job(PARK_ID)['doc']['body_sha256']})
        self.assertEqual(code, 202)
        self.assertEqual(observed, [True])

    def test_list_and_page_show_processing_while_other_thread_holds_lock(self):
        import tower_plugins.parking.mirror_park_page as page
        import tower_plugins.parking.park_lock as park_lock
        import tower_plugins.parking.park_service as park_service
        self.submit()
        held, release = threading.Event(), threading.Event()
        def worker():
            with park_lock.operation(PARK_ID):
                held.set()
                release.wait(3)
        thread = threading.Thread(target=worker)
        thread.start()
        try:
            self.assertTrue(held.wait(1))
            original = ps.read_job(PARK_ID)
            row = park_service.status_of(PARK_ID)
            self.assertEqual(row['status'], 'busy')
            self.assertEqual(row['title'], self.meta['task']['title'])
            markup = page.fragment([row])
            self.assertIn('正在处理', markup)
            self.assertNotIn('文档损坏', markup)
            self.assertNotIn('data-broken', markup)
            self.assertNotIn('data-pk-confirm', markup)
            self.assertEqual(ps.read_job(PARK_ID), original)
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(park_service.status_of(PARK_ID)['status'], 'awaiting_manager')
        ps.load(PARK_ID)[2].write_text('真实坏档')
        broken = park_service.status_of(PARK_ID)
        self.assertEqual(broken['status'], 'broken')
        self.assertIn('文档损坏', page.fragment([broken]))

    def test_atomic_handover_write_is_busy_then_stale_error_is_reloaded(self):
        import os
        import tower_plugins.parking.mirror_park_page as page
        import tower_plugins.parking.park_lock as park_lock
        import tower_plugins.parking.park_service as park_service
        self.submit()
        replacing, finish = threading.Event(), threading.Event()
        real_replace, errors = os.replace, []
        def paused_replace(source, destination):
            if str(destination).endswith('/handover.md'):
                replacing.set()
                if not finish.wait(3):
                    raise AssertionError('未收到写入继续信号')
            return real_replace(source, destination)
        def worker():
            try:
                with park_lock.operation(PARK_ID):
                    ps.write(self.meta, '原子写入后的正文')
            except Exception as exc:
                errors.append(exc)
        with patch('tower_plugins.parking.park_store.os.replace', side_effect=paused_replace):
            thread = threading.Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(replacing.wait(1))
                transient_rows = ps.list_all()
                self.assertIn('error', transient_rows[0])
                row = park_service.status_of(PARK_ID)
                self.assertEqual(row['status'], 'busy')
                markup = page.fragment([row])
                self.assertIn('正在处理', markup)
                self.assertNotIn('文档损坏', markup)
            finally:
                finish.set()
                thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        with patch('tower_plugins.parking.park_store.list_all', return_value=transient_rows):
            self.assertEqual(park_service.status_of(PARK_ID)['status'], 'awaiting_manager')
        self.assertEqual(ps.load(PARK_ID)[1], '原子写入后的正文\n')

    def test_other_thread_submit_refuses_held_lock(self):
        import tower_plugins.parking.park_lock as park_lock
        token = park_lock.acquire(PARK_ID)
        try:
            result = []
            thread = threading.Thread(target=lambda: result.append(self.submit()))
            thread.start()
            thread.join(1)
            self.assertEqual(result[0]['verdict'], 'refuse')
        finally:
            park_lock.release_lock(token)

    def test_delete_ledger_rejection_does_not_strand_intent(self):
        import tower_plugins.parking.park_delete as park_delete
        ps.write_job(PARK_ID, {'status': 'failed'})
        with patch('tower_plugins.parking.park_delete._tasks', side_effect=ValueError('保号尚未解除')):
            self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'refuse')
        self.assertFalse(ps.read_job(PARK_ID).get('deleting'))

    def test_delete_retry_after_handover_was_already_removed(self):
        import tower_plugins.parking.park_delete as park_delete
        ps.write_job(PARK_ID, {'status': 'parked', 'deleting': {'generation': GEN}})
        ps.load(PARK_ID)[2].unlink()
        ps.record_dir(PARK_ID).rmdir()
        with patch('tower_plugins.parking.park_delete._tasks', return_value=''):
            self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'ok')

    def test_close_rechecks_receipts_on_retry(self):
        import tower_plugins.parking.park_chain as park_chain
        ps.write_job(PARK_ID, {'status': 'awaiting_close', 'stage': 'close_verified'})
        with patch.dict('os.environ', {'HERDR_PANE_ID': 'w3J:p0'}), patch.object(park_chain, '_panes', return_value=set()), patch.object(park_chain, '_recheck'), patch.object(park_chain, '_herdr') as command:
            with self.assertRaises(park_chain.Refused):
                park_chain.close_step({})(PARK_ID)
            command.assert_not_called()

    def test_resume_reserves_state_before_launch(self):
        import tower_plugins.parking.mirror_park_api as api
        from unittest.mock import Mock
        ps.set_stage(PARK_ID, 'parked')
        ps.write_job(PARK_ID, {'stage': 'parked', 'status': 'parked'})
        observed = []
        handler = Mock()
        with patch.object(api, '_resume', side_effect=lambda pid: observed.append(ps.read_job(pid)['status'])):
            api.post_resume(handler, PARK_ID, {'confirm': True})
        self.assertEqual(observed, ['resuming'])
        self.assertEqual(handler.reply.call_args.args[0], 202)

    def test_second_resume_post_is_rejected_after_reservation(self):
        import tower_plugins.parking.mirror_park_api as api
        from unittest.mock import Mock
        ps.set_stage(PARK_ID, 'parked')
        ps.write_job(PARK_ID, {'stage': 'parked', 'status': 'parked'})
        first, second = Mock(), Mock()
        with patch.object(api, '_resume') as launch:
            api.post_resume(first, PARK_ID, {'confirm': True})
            api.post_resume(second, PARK_ID, {'confirm': True})
        self.assertEqual(second.reply.call_args.args[0], 409)
        launch.assert_called_once()
