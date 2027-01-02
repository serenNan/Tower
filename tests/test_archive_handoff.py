"""archive_handoff.py 单元测试：临时目录，不碰真实 handoff。"""
import datetime
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.sessions.closeout import archive_handoff as mod


def _set_mtime(path, dt):
    ts = dt.timestamp()
    os.utime(path, (ts, ts))


class ArchiveHandoffTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.handoff = self.root / 'handoff'
        self.handoff.mkdir()
        self.tasks = self.root / 'tasks.json'
        self.log = self.root / 'archive.log'
        self.now = datetime.datetime(2026, 11, 22, 12, 0, 0)

    def test_business_project_comes_from_config(self):
        with mock.patch.dict(os.environ, TOWER_MAIN_REPO=str(self.root), TOWER_BIZ_REPO='~/app'):
            self.assertEqual(mod.default_dirs(), [self.root / '.local/handoff', Path.home() / 'app/.local/handoff'])
            os.environ['TOWER_BIZ_REPO'] = ''
            self.assertEqual(mod.default_dirs(), [self.root / '.local/handoff'])

    def _write_tasks(self, tasks):
        self.tasks.write_text(json.dumps({'tasks': tasks}), encoding='utf-8')

    def test_dry_run_does_not_move_files(self):
        old = self.handoff / 'old-report.md'
        old.write_text('hello', encoding='utf-8')
        _set_mtime(old, datetime.datetime(2026, 9, 10, 8, 0, 0))
        self._write_tasks([])

        res = mod.archive_dirs([self.handoff], days=30, apply=False,
                               tasks_file=self.tasks, log_file=self.log, now_ts=self.now.timestamp())
        self.assertEqual(res['moved'], 1)
        self.assertTrue(old.exists())
        self.assertFalse((self.handoff / '_archive').exists())
        self.assertIn('mode=dry-run', self.log.read_text(encoding='utf-8'))

    def test_apply_moves_old_keeps_recent_and_protected(self):
        old_file = self.handoff / 'old-note.md'
        old_file.write_text('old', encoding='utf-8')
        _set_mtime(old_file, datetime.datetime(2026, 9, 15, 10, 0, 0))

        recent_file = self.handoff / 'recent.md'
        recent_file.write_text('new', encoding='utf-8')
        _set_mtime(recent_file, datetime.datetime(2026, 11, 10, 10, 0, 0))

        voice = self.handoff / 'voice-front.md'
        voice.write_text('voice', encoding='utf-8')
        _set_mtime(voice, datetime.datetime(2026, 8, 1, 10, 0, 0))

        spec_dir = self.handoff / 'fix-html-spec'
        spec_dir.mkdir()
        (spec_dir / '规范.md').write_text('spec', encoding='utf-8')
        _set_mtime(spec_dir / '规范.md', datetime.datetime(2026, 8, 1, 10, 0, 0))
        _set_mtime(spec_dir, datetime.datetime(2026, 8, 1, 10, 0, 0))

        img_dir = self.handoff / '图'
        img_dir.mkdir()
        _set_mtime(img_dir, datetime.datetime(2026, 8, 1, 10, 0, 0))

        self._write_tasks([])
        res = mod.archive_dirs([self.handoff], days=30, apply=True,
                               tasks_file=self.tasks, log_file=self.log, now_ts=self.now.timestamp())
        self.assertEqual(res['moved'], 1)
        self.assertFalse(old_file.exists())
        self.assertTrue((self.handoff / '_archive/2026-09/old-note.md').is_file())
        self.assertTrue(recent_file.exists())
        self.assertTrue(voice.exists())
        self.assertTrue(spec_dir.exists())
        self.assertTrue(img_dir.exists())

    def test_active_task_files_are_protected_closed_are_archived(self):
        active_doc = self.handoff / '#J 规则完善.md'
        active_brief = self.handoff / '任务书-J-gen2.md'
        closed_doc = self.handoff / '#9 已关旧单.md'
        for p in (active_doc, active_brief, closed_doc):
            p.write_text('x', encoding='utf-8')
            _set_mtime(p, datetime.datetime(2026, 9, 1, 10, 0, 0))

        self._write_tasks([
            {'id': 'J', 'state': 'running'},
            {'id': '9', 'state': 'closed'},
        ])
        res = mod.archive_dirs([self.handoff], days=30, apply=True,
                               tasks_file=self.tasks, log_file=self.log, now_ts=self.now.timestamp())
        self.assertEqual(res['moved'], 1)
        self.assertTrue(active_doc.exists())
        self.assertTrue(active_brief.exists())
        self.assertFalse(closed_doc.exists())
        self.assertTrue((self.handoff / '_archive/2026-09/#9 已关旧单.md').is_file())

    def test_subdir_uses_latest_inner_mtime(self):
        sub = self.handoff / 'active-bundle'
        sub.mkdir()
        inner = sub / 'fresh.png'
        inner.write_text('img', encoding='utf-8')
        _set_mtime(inner, datetime.datetime(2026, 11, 20, 10, 0, 0))
        _set_mtime(sub, datetime.datetime(2026, 8, 1, 10, 0, 0))

        old_sub = self.handoff / 'stale-bundle'
        old_sub.mkdir()
        old_inner = old_sub / 'old.png'
        old_inner.write_text('img', encoding='utf-8')
        _set_mtime(old_inner, datetime.datetime(2026, 9, 5, 10, 0, 0))
        _set_mtime(old_sub, datetime.datetime(2026, 9, 5, 10, 0, 0))

        self._write_tasks([])
        res = mod.archive_dirs([self.handoff], days=30, apply=True,
                               tasks_file=self.tasks, log_file=self.log, now_ts=self.now.timestamp())
        self.assertEqual(res['moved'], 1)
        self.assertTrue(sub.exists())
        self.assertTrue((self.handoff / '_archive/2026-09/stale-bundle/old.png').is_file())

    def test_dest_collision_does_not_overwrite(self):
        dest_dir = self.handoff / '_archive/2026-09'
        dest_dir.mkdir(parents=True)
        existing = dest_dir / 'dup.md'
        existing.write_text('existing', encoding='utf-8')

        src = self.handoff / 'dup.md'
        src.write_text('incoming', encoding='utf-8')
        _set_mtime(src, datetime.datetime(2026, 9, 10, 10, 0, 0))

        self._write_tasks([])
        res = mod.archive_dirs([self.handoff], days=30, apply=True,
                               tasks_file=self.tasks, log_file=self.log, now_ts=self.now.timestamp())
        self.assertEqual(res['moved'], 1)
        self.assertEqual(existing.read_text(encoding='utf-8'), 'existing')
        moved_files = [p for p in dest_dir.iterdir() if p.name != 'dup.md']
        self.assertEqual(len(moved_files), 1)
        self.assertEqual(moved_files[0].read_text(encoding='utf-8'), 'incoming')

    def test_corrupt_tasks_json_aborts_safely(self):
        self.tasks.write_text('{bad json', encoding='utf-8')
        with self.assertRaises(RuntimeError):
            mod.archive_dirs([self.handoff], days=30, apply=True,
                             tasks_file=self.tasks, log_file=self.log, now_ts=self.now.timestamp())
        self.assertIn('reason=tasks_json_unreadable', self.log.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
