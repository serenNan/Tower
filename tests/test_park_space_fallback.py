"""台账任务缺 space 时：发起停放用已核身份的窗格前缀补上；恢复时释放记录 space 空就用同一存档的 space。

补的只是这次作业里那份任务拷贝，不写台账；解析不了就当场拒绝，不建作业、不动台账。
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tests.test_park_hub_choice import HubBase  # noqa: E402
from tests.park_wiring_fixture import PANE  # noqa: E402

import tower_plugins.parking.park_batch as park_batch  # noqa: E402
import tower_plugins.parking.park_initiate as park_initiate  # noqa: E402
import tower_plugins.parking.park_store as ps  # noqa: E402


class StartSpaceTest(HubBase):
    def set_space(self, **kw):
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        task = data['tasks'][0]
        task['hub'] = 'work'
        task.pop('space', None)
        task.update(kw)
        self.ledger.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        self.before = self.ledger.read_bytes()

    def test_missing_space_key_uses_pane_prefix_and_leaves_ledger_alone(self):
        self.set_space()
        code, body = self.post()
        self.assertEqual(code, 202, body)
        self.assertEqual(ps.load(json.loads(body)['park_id'])[0]['task']['space'], 'w3J')
        self.assertEqual(self.ledger.read_bytes(), self.before, '只复制任务，不写台账')
        self.assertEqual(self.runs, [])

    def test_blank_space_uses_pane_prefix(self):
        for blank in ('', '   ', None):
            with self.subTest(blank=blank):
                self.set_space(space=blank)
                code, body = self.post()
                self.assertEqual(code, 202, body)
                self.assertEqual(ps.load(json.loads(body)['park_id'])[0]['task']['space'], 'w3J')

    def test_existing_space_is_kept_even_if_it_differs_from_pane_prefix(self):
        self.set_space(space='w9Z')
        code, body = self.post()
        self.assertEqual(code, 202, body)
        self.assertEqual(ps.load(json.loads(body)['park_id'])[0]['task']['space'], 'w9Z')

    def test_batch_preview_and_apply_share_the_same_fallback(self):
        self.set_space()
        task = json.loads(self.ledger.read_text(encoding='utf-8'))['tasks'][0]
        row = park_batch.verdict(task, PANE, 'work')
        self.assertTrue(row['ok'], row)
        with mock.patch.object(park_batch, 'ledger_tasks', return_value=[task]):
            done = park_batch.apply([row])
        self.assertTrue(done[0]['done'], done)
        self.assertEqual(ps.load(done[0]['park_id'])[0]['task']['space'], 'w3J')

    def test_unresolvable_space_is_refused_without_any_side_effect(self):
        """窗格号不合法又没 space：当场拒，哪怕归属也缺，也不能先写台账或建作业。"""
        self.set_space(hub='')
        task = {'id': 1, 'title': 't', 'hub': '', 'space': '  '}
        for bad in ('', 'bogus', 'x:p1', 'w3J:', ':p1'):
            with self.subTest(pane=bad):
                code, got = park_initiate.start(
                    PANE, 'work', record={'pane': bad, 'task': dict(task)}, task=dict(task))
                self.assertNotEqual(code, 202, got)
                self.assertIn('space', got['reason'])
                self.assertEqual(self.jobs(), [])
                self.assertEqual(self.runs, [], '拒绝前不许动台账')
                self.assertEqual(self.ledger.read_bytes(), self.before)

    def test_invalid_non_empty_space_is_not_silently_replaced(self):
        """非空保持原样：不在这里改写，校验照旧留给后面（不静默用前缀顶替）。"""
        self.set_space(space='bad space')
        task = {'id': 1, 'title': 't', 'hub': 'work', 'space': 'bad space'}
        got, why = park_initiate.ensure_space(task, PANE)
        self.assertEqual((got['space'], why), ('bad space', ''))


if __name__ == '__main__':
    unittest.main()
