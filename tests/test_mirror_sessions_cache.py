"""sessions 2 秒共享缓存：真实构建入口 mock herdr/desktop，不碰真实会话。"""
import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_sessions as ms


class SessionsCacheTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(ms, '_SESSION_CACHE', None, create=True))
        self.clock = self.enterContext(mock.patch.object(ms.time, 'monotonic', return_value=100))
        self.raw = {'pane_id': 'w1:p1', 'workspace_id': 'w1', 'agent': 'claude',
                    'agent_session': {'value': 's1'}, 'label': 'first', 'agent_status': 'working'}
        self.herdr = self.enterContext(mock.patch.object(ms.pb, '_herdr', side_effect=self.read))
        self.merge = self.enterContext(mock.patch('tower_plugins.ai_codex.desktop.merge'))
        self.enterContext(mock.patch.object(ms.mirror_codex, 'attach', side_effect=self.attach))
        self.enterContext(mock.patch.object(ms.mirror_category, 'annotate'))

    def read(self, *args):
        data = {'panes': [self.raw]} if args[0] == 'pane' else {'workspaces': [
            {'workspace_id': 'w1', 'number': 1, 'label': 'Tower'}]}
        return json.dumps({'result': data})

    @staticmethod
    def attach(panes, groups):
        for _, ps in groups:
            for p in ps:
                p['codex'] = [{'sid': 'child', 'meta': {'name': 'original'}}]
        return set()

    def test_shared_for_two_seconds_then_refresh(self):
        self.assertEqual(ms.sessions()[0][1][0]['name'], 'first')
        self.raw['label'] = 'second'
        self.clock.return_value = 101.99
        self.assertEqual(ms.sessions()[0][1][0]['name'], 'first')
        self.assertEqual(self.herdr.call_count, 2)
        self.clock.return_value = 102
        self.assertEqual(ms.sessions()[0][1][0]['name'], 'second')
        self.assertEqual(self.herdr.call_count, 4)

    def test_enrich_and_nested_mutation_do_not_pollute_cached_snapshot(self):
        first = ms.sessions()
        # Same mutations _enrich/feed apply, plus nested child metadata.
        first[0][1][0].update(sum='private request', mt=123, ago='now', can_send=True)
        first[0][1][0]['codex'][0]['meta']['name'] = 'mutated'
        first[0][1].append({'id': 'extra'})
        first.append(('extra', []))
        second = ms.sessions()
        self.assertEqual(len(second), 1)
        self.assertEqual(len(second[0][1]), 1)
        pane = second[0][1][0]
        self.assertNotIn('sum', pane)
        self.assertNotIn('can_send', pane)
        self.assertEqual(pane['codex'][0]['meta']['name'], 'original')
        self.assertEqual(self.herdr.call_count, 2)

    def test_concurrent_discovery_builds_once(self):
        started, release, second_entered = threading.Event(), threading.Event(), threading.Event()
        def read(*args):
            if args[0] == 'pane':
                started.set()
                if not release.wait(3):
                    raise TimeoutError('test release missing')
            return self.read(*args)
        def second():
            second_entered.set()
            return ms.sessions()
        self.herdr.side_effect = read
        with ThreadPoolExecutor(2) as pool:
            try:
                a = pool.submit(ms.sessions)
                self.assertTrue(started.wait(1))
                b = pool.submit(second)
                self.assertTrue(second_entered.wait(1))
            finally:
                release.set()
            self.assertEqual(a.result(timeout=1), b.result(timeout=1))
            self.assertIsNot(a.result(), b.result())
        self.assertEqual(self.herdr.call_count, 2)

    def test_force_bypasses_the_two_second_window(self):
        """切换前的复核必须看实时快照：2 秒窗口里换人/开跑都得算「已变」，不能拿旧缓存冒充新鲜。"""
        self.assertEqual(ms.sessions()[0][1][0]['name'], 'first')
        self.raw['label'] = 'second'
        self.clock.return_value = 100.5  # 还在 2 秒窗口里
        self.assertEqual(ms.sessions()[0][1][0]['name'], 'first')
        self.assertEqual(ms.sessions(force=True)[0][1][0]['name'], 'second')
        self.assertEqual(self.herdr.call_count, 4)

    def test_none_is_cached_then_retries(self):
        self.herdr.side_effect = OSError('down')
        self.assertIsNone(ms.sessions())
        self.assertIsNone(ms.sessions())
        self.assertEqual(self.herdr.call_count, 1)
        self.herdr.side_effect = self.read
        self.clock.return_value = 102
        self.assertEqual(ms.sessions()[0][1][0]['id'], 'w1:p1')

    def test_desktop_fallback_survives_herdr_failure(self):
        self.herdr.side_effect = OSError('down')
        self.merge.side_effect = lambda panes, groups: groups.append(('Desktop', [{'id': 'codex:s1', 'name': 'codex 会话'}]))  # 真 pane 都带 name，_overlay_titles 要读
        self.assertEqual(ms.sessions()[0][1][0]['id'], 'codex:s1')
        self.assertEqual(ms.sessions()[0][1][0]['id'], 'codex:s1')
        self.assertEqual(self.merge.call_count, 1)
