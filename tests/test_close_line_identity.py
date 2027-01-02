"""身份与 Markdown；只用系统临时目录。"""
import sys
import tempfile
import unittest
from tests.task_close_fixture import block_external_actions
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.hub.closeout.close_line_identity as identity


TASK = dict(id=24, pane='wTEST:p1', created='2026-10-28T10:00',
            title='会话自关 skill', state='working', hub='personal')
MD = '# 台账\n\n## 在跑\n| 字母 | 标题 | pane | 台账 id |\n|---|---|---|---|\n| K | 会话自关 skill | wTEST:p1 | 24 |\n\n## 已关\n'


class IdentityTests(unittest.TestCase):
    def setUp(self):
        block_external_actions(self)

    def test_retired_markdown_cannot_override_ledger(self):
        task = TASK | dict(id='K')
        for md in ('', MD.replace('wTEST:p1', 'stale'), MD + MD):
            self.assertEqual(identity.resolve([task], md, 'K', task), (task, 'K'))
        self.assertEqual(identity.resolve([TASK], '', '24', TASK), (TASK, '24'))
        with self.assertRaises(ValueError):
            identity.resolve([TASK], MD, 'K', TASK)

    def test_numeric_identity_uses_ledger_display(self):
        self.assertEqual(identity.resolve([TASK], MD, '24', TASK), (TASK, '24'))

    def test_native_letter(self):
        task = TASK | dict(id='K')
        self.assertEqual(identity.resolve([task], '', 'K', task), (task, 'K'))

    def test_migrated_native_letter_uses_ledger_legacy_id_and_closed_row(self):
        task = TASK | dict(id='K', legacy_id=24, state='closed')
        self.assertEqual(identity.resolve([task], MD, 'k', task), (task, 'K'))
        moved = identity.personal_move(MD, task, 'K')
        self.assertEqual(identity.resolve([task], moved, 'K', task), (task, 'K'))
        self.assertEqual(identity.personal_move(moved, task, 'K'), moved)
        changed = task | dict(legacy_id=99)
        self.assertEqual(identity.resolve([changed], MD, 'K', changed), (changed, 'K'))

    def test_zero_multiple_and_reused_id_block(self):
        for tasks, expected in (([], TASK), ([TASK, TASK], TASK),
                                ([TASK], TASK | dict(created='old')),
                                ([TASK], TASK | dict(pane='other'))):
            with self.subTest(tasks=tasks, expected=expected), self.assertRaises(ValueError):
                identity.resolve(tasks, MD, '24', expected)

    def test_same_id_history_with_empty_fields_does_not_block_target(self):
        history = [TASK | dict(pane='', created='2026-09-21T17:19', state='closed'),
                   TASK | dict(pane=None, created='', state='closed')]
        task, display = identity.resolve(history + [TASK], MD, '24', TASK)
        self.assertEqual((task, display), (TASK, '24'))
        other = [dict(id=1, pane='', created='x', state='closed')]
        self.assertEqual(identity.resolve(other + [TASK], MD, '24', TASK)[0], TASK)

    def test_incomplete_target_duplicates_and_old_request_still_block(self):
        broken = TASK | dict(pane='')
        for tasks, expected in (([broken], broken), ([TASK, TASK], TASK),
                                ([TASK | dict(state='closed'), TASK | dict(pane='n', created='n')], TASK)):
            with self.subTest(tasks=tasks), self.assertRaises(ValueError):
                identity.resolve(tasks, MD, '24', expected)

    def test_duplicate_pane_binding_blocks(self):
        peer = TASK | dict(id='Z')
        with self.assertRaises(ValueError):
            identity.resolve([TASK, peer], '', '24', TASK)

    def test_any_same_pane_duplicate_including_closed_blocks(self):
        # 与锁内严格 apply 对齐：同 pane 任一其他记录（含已关历史）都拒绝，不放宽 apply。
        history = TASK | dict(id='Z', state='closed')
        task = TASK | dict(id='K')
        with self.assertRaises(ValueError):
            identity.resolve([history, task], '', 'K', task)

    def test_unique_pane_from_closed_history_passes(self):
        task = TASK | dict(id='K')
        other = TASK | dict(id='Z', pane='wTEST:p2', state='closed')
        self.assertEqual(identity.resolve([other, task], '', 'K', task), (task, 'K'))

    def test_pane_mismatch_reports_actual_value(self):
        task = TASK | dict(id='K', pane='wTEST:p9')
        with self.assertRaises(ValueError) as caught:
            identity.resolve([task], '', 'K', TASK | dict(id='K'))
        message = str(caught.exception)
        self.assertIn('wTEST:p9', message)
        self.assertIn('身份不符', message)

    def test_closed_id_reuse_is_ambiguous(self):
        with self.assertRaises(ValueError):
            identity.resolve([TASK, TASK | dict(state='closed')], MD, '24', TASK)

    def test_move_atomic_and_repeatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'personal.md'
            path.write_text(MD)
            identity.move_personal(path, TASK, 'K')
            once = path.read_text()
            self.assertNotIn('| K |', once.split('## 已关')[0])
            self.assertIn('| K |', once.split('## 已关')[1])
            identity.move_personal(path, TASK, 'K')
            self.assertEqual(path.read_text(), once)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_move_refuses_duplicate_or_missing(self):
        for md in (MD + '| K | 会话自关 skill | wTEST:p1 | 24 |\n',
                   MD.replace('| K | 会话自关 skill | wTEST:p1 | 24 |\n', '')):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'personal.md'
                path.write_text(md)
                with self.assertRaises(ValueError):
                    identity.move_personal(path, TASK, 'K')
                self.assertEqual(path.read_text(), md)

    def test_route_personal_priority_and_explicit_fix_origin(self):
        self.assertEqual(identity.parent_for(TASK, '问题台'), '个人总管')
        # 改名前后的两个中文名都认，避免在跑会话因改名关不了线
        self.assertEqual(identity.parent_names('个人总管'), {'个人总管', '想法总管'})
        self.assertEqual(identity.parent_names('工作总管'), {'工作总管'})
        work = TASK | dict(hub='work', cat='fix')
        self.assertEqual(identity.parent_for(work, '问题台'), '问题台')
        with self.assertRaises(ValueError):
            identity.parent_for(work, '')
        with self.assertRaises(ValueError):
            identity.parent_for(work, '想法总管')


if __name__ == '__main__':
    unittest.main()
