"""本轮开头被大段输出挤出读尾窗口后仍要找得回来；上轮留下的清单不计入本轮进度。"""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.forecast import observer_calibration as calibration, observer_signals, session_observer as observer

BIG = 700 * 1024


def encode(*records):
    return b''.join(json.dumps(record, ensure_ascii=False).encode() + b'\n' for record in records)


def stamp(ago):
    return datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat()


def user(content, ago=0):
    return dict(type='user', timestamp=stamp(ago), message=dict(role='user', content=content))


def tool(size=10, name='Read'):
    return (dict(type='assistant', message=dict(role='assistant', stop_reason='tool_use',
                                                content=[dict(type='tool_use', name=name, input={})])),
            user([dict(type='tool_result', content='x' * size)]))


class TurnStartTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'record'
        self.enterContext(patch.dict(os.environ, TOWER_LOCAL_ENV=str(Path(directory.name) / 'tower.env'),
                                     TOWER_PREVIEW='0', TOWER_SESSION_ESTIMATE='off'))
        self.member = dict(id='one', sid='session-one', name='演示', status='在跑', agent='claude')

    def scan(self, reader, todo=None):
        with patch.object(observer, '_todo', return_value=todo):
            for _ in range(2):  # 第一次起后台扫描，扫完再取一次结果
                reader.next_scan = 0
                result = reader.snapshot([('work', [self.member])])
                reader.worker.join(5)
        return result[0]

    def reader(self):
        return observer.Observer(lambda member: self.path, lambda batch: [])

    def test_ring_shows_after_restart_when_turn_start_left_window(self):
        self.path.write_bytes(encode(user('上一轮', 900), user('修复页面', 40), *tool(BIG), *tool()))
        row = self.scan(self.reader())  # 新建实例等同看板刚重启
        self.assertIsInstance(row['percent'], int)
        self.assertEqual(row['assessment'], '')

    def test_ring_returns_after_page_was_hidden(self):
        self.path.write_bytes(encode(user('上一轮', 900), *tool()))
        reader = self.reader()
        first = self.scan(reader)
        with self.path.open('ab') as stream:
            stream.write(encode(user('修复页面', 40), *tool(BIG), *tool()))
        row = self.scan(reader)
        self.assertIsInstance(row['percent'], int)
        self.assertNotEqual(row['turn'], first['turn'])

    def test_same_turn_as_full_read(self):
        codex = [dict(type='event_msg', timestamp=stamp(50), payload=dict(type='task_started', turn_id='t')),
                 dict(type='response_item', timestamp=stamp(49), payload=dict(
                     type='message', role='user', content=[dict(type='input_text', text='修复页面')])),
                 dict(type='response_item', payload=dict(type='function_call_output', output='x' * 3 * BIG))]
        agy = [dict(source='USER_EXPLICIT', type='USER_INPUT', status='DONE', created_at=stamp(50), step_index=0,
                    content='<USER_REQUEST>修复页面</USER_REQUEST>'),
               dict(source='MODEL', type='GENERIC', status='DONE', content='x' * 3 * BIG)]
        quoted = [user('解释 "tool_result" 和 "user"', 50), *tool(3 * BIG)]
        for name, records in dict(codex=codex, agy=agy, quoted=quoted).items():
            with self.subTest(name):
                data = encode(user('更早', 900), *records) if name == 'quoted' else encode(*records)
                self.path.write_bytes(data)
                full = observer._signals(data.split(b'\n'), 0)
                self.assertIsNotNone(full.turn)
                found = observer_signals.find_turn(self.path, len(data))
                self.assertEqual((found.turn, found.req_text), (full.turn, full.req_text))

    def test_missing_start_is_searched_once_and_bounded(self):
        self.path.write_bytes(encode(user('修复页面', 40), *tool(BIG), *tool()))
        reader = self.reader()
        with (patch.object(observer_signals, 'TURN_SEARCH', 600 * 1024),
              patch.object(observer, 'find_turn', wraps=observer.find_turn) as search):
            self.assertIsNone(self.scan(reader)['percent'])
            for _ in range(3):
                with self.path.open('ab') as stream:
                    stream.write(encode(*tool()))
                self.assertIsNone(self.scan(reader)['percent'])
        search.assert_called_once()

    def test_leftover_todo_counts_only_after_it_moves(self):
        def listed(done, total=3):
            return dict(done=done, total=total, current='')

        def shown(todo=None):
            return calibration.estimate(int(time.time() - began), todo)[0]
        began = time.time() - 40
        self.path.write_bytes(encode(user('上一轮', 900), user('数数', 40), *tool()))
        reader = self.reader()
        self.assertAlmostEqual(self.scan(reader, listed(2))['percent'], shown(), delta=1)
        with self.path.open('ab') as stream:
            stream.write(encode(*tool()))
        self.assertAlmostEqual(self.scan(reader, listed(2))['percent'], shown(), delta=1)
        self.assertAlmostEqual(self.scan(reader, listed(3))['percent'], shown(listed(3)), delta=1)
        began = time.time() - 5
        with self.path.open('ab') as stream:
            stream.write(encode(user('下一轮', 5), *tool()))
        self.assertAlmostEqual(self.scan(reader, listed(3))['percent'], shown(), delta=1)  # 换轮后又算旧清单

    def test_leftover_todo_stays_out_after_midturn_text(self):
        self.path.write_bytes(encode(user('数数', 40), *tool()))
        reader, todo = self.reader(), dict(done=3, total=3, current='')
        before = self.scan(reader, todo)['percent']
        text = dict(type='assistant', message=dict(role='assistant', content=[dict(type='text', text='继续')]))
        with self.path.open('ab') as stream:
            stream.write(encode(text))
        self.assertIsNone(self.scan(reader, todo)['percent'])
        with self.path.open('ab') as stream:
            stream.write(encode(*tool()))
        self.assertAlmostEqual(self.scan(reader, todo)['percent'], before, delta=1)

    def test_list_created_during_turn_counts(self):
        self.path.write_bytes(encode(user('修复页面', 40), *tool()))
        reader = self.reader()
        before = self.scan(reader)['percent']
        todo = dict(done=3, total=3, current='')
        self.assertGreater(self.scan(reader, todo)['percent'], before + 5)


if __name__ == '__main__':
    unittest.main()
