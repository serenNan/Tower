"""关闭进度：仅兼容已知旧版含 Chrome 的完整前缀，其余一律拒绝。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tower_plugins.hub.ledger.task_close_protocol import checker  # noqa: E402  载入固定模块到 sys.modules
import tower_plugins.hub.ledger.task_close_flow as flow  # noqa: E402

checker()

ORDER = ['公司', 'Markdown', 'tasks', 'herdr']
LEGACY = ORDER + ['Chrome']


class FakeApi:
    def _save(self, *args, **kwargs):
        pass

    def _tasks_file(self):
        return '/nonexistent/tasks.json'


def make_flow(task=None):
    task = task or dict(id='K', pane='wTEST:p1', created='2026-10-28T17:54', state='running',
                        hub='personal', title='测试线', close_line={})
    ledger = dict(tasks=[task])
    close = flow.CloseFlow(FakeApi(), Path('/nonexistent'), ledger, task, {}, 'K')
    close.company = lambda: None
    close.markdown = lambda: None
    close.closed = lambda: None
    close.after_closed = lambda: None
    close.persist = lambda change: None
    close.pane = lambda: None
    return close


class ProgressPrefixTests(unittest.TestCase):
    def test_current_four_step_prefixes(self):
        for length in range(len(ORDER) + 1):
            with self.subTest(length=length):
                self.assertEqual(flow.progress_done(ORDER[:length]), ORDER[:length])

    def test_known_legacy_prefixes_map_to_four_steps(self):
        for length in range(len(ORDER) + 1):
            with self.subTest(length=length):
                self.assertEqual(flow.progress_done(LEGACY[:length]), ORDER[:length])
        # 已知旧版五步「全部完成」映射为四步完成，不再要求 Chrome。
        self.assertEqual(flow.progress_done(LEGACY), ORDER)

    def test_out_of_order_unknown_duplicate_and_too_long_reject(self):
        cases = (
            ['Markdown', '公司'],
            ['公司', 'tasks'],
            ['公司', 'Chrome'],
            ['公司', '公司'],
            ['公司', 'Markdown', 'tasks', 'herdr', 'Chrome', 'Chrome'],
            ['公司', 'Markdown', 'tasks', 'Markdown'],
            LEGACY + ['Chrome'],
        )
        for done in cases:
            with self.subTest(done=done):
                with self.assertRaises(ValueError):
                    flow.progress_done(list(done))

    def test_unknown_step_and_bad_types_reject(self):
        # 未知值、非 list、非 str、过长都在白名单外，一律拒绝。
        cases = (
            ORDER + ['Mystery'],
            ['公司', 'Markdown', 'tasks', 'Mystery'],
            ['Mystery'],
            LEGACY + ['Mystery'],
            ORDER + ORDER,
            ('公司', 'Markdown'),
            '公司',
            None,
            1,
            ['公司', 1],
            [None],
            dict(done=['公司']),
        )
        for done in cases:
            with self.subTest(done=done):
                with self.assertRaises(ValueError):
                    flow.progress_done(done)

    def test_empty_progress_allowed(self):
        self.assertEqual(flow.progress_done([]), [])


class RunWithLegacyProgressTests(unittest.TestCase):
    def test_legacy_progress_resumes_and_records_four_steps(self):
        task = dict(id='K', pane='wTEST:p1', created='2026-10-28T17:54', state='running',
                    hub='personal', title='测试线')
        progress = dict(protocol='tower.tasks.close-line/v1',
                        identity=dict(id='K', pane='wTEST:p1', created='2026-10-28T17:54'),
                        done=['公司', 'Markdown'], finish_receipt=True)
        task['close_line'] = progress
        called = []
        close = make_flow(task)
        close.closed = lambda: called.append('closed')
        close.pane = lambda: called.append('pane')
        result = close.run(progress)
        self.assertTrue(result['complete'], result)
        self.assertEqual(result['exit_code'], 0)
        self.assertEqual(result['done'], ORDER)
        self.assertEqual(called, ['closed', 'pane'])

    def test_legacy_full_five_steps_is_already_complete(self):
        task = dict(id='K', pane='wTEST:p1', created='2026-10-28T17:54', state='running',
                    hub='personal', title='测试线')
        progress = dict(protocol='tower.tasks.close-line/v1',
                        identity=dict(id='K', pane='wTEST:p1', created='2026-10-28T17:54'),
                        done=LEGACY, finish_receipt=True)
        task['close_line'] = progress
        called = []
        close = make_flow(task)
        close.closed = lambda: called.append('closed')
        close.pane = lambda: called.append('pane')
        result = close.run(progress)
        self.assertTrue(result['complete'], result)
        self.assertEqual(result['done'], ORDER)
        self.assertEqual(called, [])

    def test_scrambled_progress_blocks_without_side_effects(self):
        task = dict(id='K', pane='wTEST:p1', created='2026-10-28T17:54', state='running',
                    hub='personal', title='测试线')
        progress = dict(protocol='tower.tasks.close-line/v1',
                        identity=dict(id='K', pane='wTEST:p1', created='2026-10-28T17:54'),
                        done=['Markdown', '公司'], finish_receipt=True)
        task['close_line'] = progress
        called = []
        close = make_flow(task)
        close.closed = lambda: called.append('closed')
        close.pane = lambda: called.append('pane')
        with self.assertRaises(ValueError):
            close.run(progress)
        self.assertEqual(called, [])
        self.assertEqual(progress['done'], ['Markdown', '公司'])


if __name__ == '__main__':
    unittest.main()
