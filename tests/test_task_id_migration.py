"""迁移与门禁只操作临时台账。"""
import copy
import json
from pathlib import Path
from unittest.mock import patch
from tests.test_tasks import TasksTestCase
from tower_app import tasks
from tower_plugins.hub.ledger import task_id_migration as migration


class MigrationTest(TasksTestCase):
    def setUp(self):
        super().setUp()
        self.data = {'next_id': 19, 'tasks': [
            {'id': 7, 'hub': 'personal', 'pane': 'p', 'state': 'running'},
            {'id': 18, 'hub': 'work', 'pane': 'w', 'state': 'running'},
            {'id': 7, 'space': 'w3J', 'state': 'closed'}]}
        self.manifest = [{'pane': 'p', 'from': 7, 'to': 'B'}]
        self.backup = str(Path(self._tmpdir.name) / 'backup.json')
        Path(self.tasks_file).write_text(json.dumps(self.data))

    def command(self, *argv):
        args = tasks.build_parser().parse_args(argv)
        return args.func(args)

    def test_dry_apply_repeat_and_guarded_rollback(self):
        original = copy.deepcopy(self.data)
        result = migration.run(self.data, self.manifest, migration.digest(self.data))
        self.assertEqual(self.data, original)
        migration.run(self.data, self.manifest, result['before_digest'], True, self.backup)
        self.assertEqual(self.data['tasks'][0]['id'], 'B')
        self.assertEqual(self.data['tasks'][1:], original['tasks'][1:])
        again = migration.run(self.data, self.manifest, migration.digest(self.data), True, self.backup)
        self.assertEqual(again['changes'], [])
        altered = copy.deepcopy(self.data)
        altered['tasks'][0]['title'] = 'new'
        with self.assertRaises(ValueError):
            migration.restore(altered, self.backup, True)
        migration.restore(self.data, self.backup, True)
        self.assertEqual(self.data, original)

    def test_bad_manifest_and_digest_leave_data_unchanged(self):
        original = copy.deepcopy(self.data)
        variants = [[], [{'pane': 'other', 'from': 7, 'to': 'B'}],
                    [{'pane': 'p', 'from': 8, 'to': 'B'}],
                    [{'pane': 'p', 'from': 7, 'to': 'b'}],
                    self.manifest + [{'pane': 'other', 'from': 8, 'to': 'B'}]]
        for manifest in variants:
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                migration.run(self.data, manifest, migration.digest(self.data), True, self.backup)
            self.assertEqual(self.data, original)
        with self.assertRaises(ValueError):
            migration.run(self.data, self.manifest, 'stale', True, self.backup)
        self.assertFalse(Path(self.backup).exists())

    def test_backup_failure_does_not_touch_ledger(self):
        before = copy.deepcopy(self.data)
        with patch.object(migration, 'write_backup', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                migration.run(self.data, self.manifest, migration.digest(self.data), True, self.backup)
        self.assertEqual(self.data, before)

    def test_cli_migration_and_read_no_save(self):
        manifest = Path(self._tmpdir.name) / 'manifest.json'
        manifest.write_text(json.dumps(self.manifest))
        args = ('migrate-ids', '--manifest', str(manifest), '--expected-digest', migration.digest(self.data))
        with patch.object(tasks, '_save') as save:
            self.command(*args)
            self.command('list')
            save.assert_not_called()
        self.command(*args, '--apply', '--backup', self.backup)
        self.assertEqual(self.command('get', 'B')['pane'], 'p')
        self.assertEqual(self.command('get', '18')['pane'], 'w')
        with self.assertRaises(LookupError):
            self.command('get', '7')
        self.command('rollback-ids', '--backup', self.backup, '--apply')
        self.assertEqual(json.loads(Path(self.tasks_file).read_text()), self.data)

    def test_old_schema_blocks_mutation_and_external_side_effects(self):
        with patch.object(tasks, '_topic_action') as create, patch.object(tasks, '_live_panes') as live, patch.object(tasks, '_flush_pending_deletes') as flush:
            with self.assertRaises(ValueError):
                self.command('add', '--title', 'x')
            self.assertTrue(tasks.sync()['skipped'])
            create.assert_not_called()
            live.assert_not_called()
            flush.assert_not_called()
        self.assertEqual(json.loads(Path(self.tasks_file).read_text()), self.data)

    def test_manifest_rejects_nonpositive_and_malformed_rows(self):
        for row in ({'pane': 'p', 'from': 0, 'to': 'B'}, None):
            with self.subTest(row=row), self.assertRaises(ValueError):
                migration._validate_manifest([row])

    def test_concurrent_add_serialized_after_migration_and_stale_digest_rejected(self):
        import concurrent.futures
        import threading
        entered, writer_started = threading.Event(), threading.Event()
        expected = migration.digest(self.data)

        def migrate_under_lock(data):
            entered.set()
            self.assertTrue(writer_started.wait(5))
            return migration.run(data, self.manifest, expected, True, self.backup)

        def add_after_lock():
            self.assertTrue(entered.wait(5))
            writer_started.set()
            return self.command('add', '--title', 'new work')

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(tasks._with_lock, migrate_under_lock, migration=True)
            second = pool.submit(add_after_lock)
            first.result(timeout=10)
            self.assertEqual(second.result(timeout=10)['id'], 1)
        current = json.loads(Path(self.tasks_file).read_text())
        with self.assertRaises(ValueError):
            migration.run(current, self.manifest, expected, True, self.backup)
        with self.assertRaises(ValueError):
            migration.restore(current, self.backup, True)
