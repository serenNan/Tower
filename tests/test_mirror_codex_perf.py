"""归属对照、增量读取及短缓存；不访问真实会话或发送消息。"""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.sessions.runtimes.mirror_codex as cx
from tests import mirror_codex_perf_reference as old
from tests.test_mirror_codex_parentage import launch, pane, record


def groups(panes):
    return [('测试', [dict(id=p['pane_id'], sid=p['agent_session']['value'], agent=p['agent'],
                         name=p['label'], status='空闲') for p in panes if p.get('agent_session')])]


class TestCodexPerf(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'parent.jsonl'
        self.path.write_bytes(b'')
        self.enterContext(mock.patch.dict(cx.mc._MC, {}, clear=True))
        for module in (cx, old):
            self.enterContext(mock.patch.object(module, 'transcript_path', side_effect=lambda p:
                str(self.path) if p.get('agent') == 'claude' else None))
        if hasattr(cx, '_ATTACH_CACHE'):
            cx._ATTACH_CACHE.clear()
            cx._names.cache_clear()
        proofs = sys.modules.get('tower_app.features.sessions.runtimes.mirror_codex_proofs')
        if proofs:
            proofs._CACHE.clear()

    def write(self, rows, newline=True):
        self.path.write_bytes(('\n'.join(json.dumps(r) for r in rows) + ('\n' if newline else '')).encode())

    def compare(self, rows, panes=None):
        self.write(rows)
        panes = panes or [pane('1'), pane('2', 'codex')]
        before, after = groups(panes), groups(panes)
        a = old.attach(copy.deepcopy(panes), before)
        b = cx.attach(copy.deepcopy(panes), after)
        self.assertEqual((b, after), (a, before))

    def test_frozen_reference_matches_normal_ambiguous_and_native_fixtures(self):
        fixtures = [launch(), launch(error=True), launch(sid='other-session'),
                    launch('echo "herdr agent start helper --kind codex --pane w1:p2"'),
                    launch("cat <<'EOF'\nherdr agent start helper --kind codex --pane w1:p2\nEOF"),
                    [record('user', 'herdr agent start helper --kind codex --pane w1:p2')], []]
        for rows in fixtures:
            with self.subTest(rows=rows):
                if hasattr(cx, '_ATTACH_CACHE'):
                    cx._ATTACH_CACHE.clear()
                self.compare(rows)
        self.compare(launch(), [pane('1'), pane('2', 'codex', parent_thread_id='sid-1'),
                                pane('3', 'codex', source='desktop', thread_source='subAgent')])
        self.compare(launch(), [pane('1'), pane('3'), pane('2', 'codex')])

    def test_append_only_parses_new_relevant_records(self):
        self.write([record('user', f'无关记录{i}') for i in range(120)] + launch())
        expected = old._launch_proofs(str(self.path))
        self.assertEqual(cx._launch_proofs(str(self.path)), expected)
        with self.path.open('ab') as stream:
            stream.write((json.dumps(record('user', '仅新增无关文字')) + '\n').encode())
        with mock.patch.object(cx.json, 'loads', wraps=json.loads) as loads:
            self.assertEqual(cx._launch_proofs(str(self.path)), expected)
            self.assertEqual(loads.call_count, 0)

    def test_unchanged_file_does_not_reparse_and_result_is_not_shared(self):
        self.write(launch())
        cx._launch_proofs(str(self.path))[0]['name'] = '不能污染缓存'
        with mock.patch.object(cx.json, 'loads', wraps=json.loads) as loads:
            self.assertEqual(cx._launch_proofs(str(self.path))[0]['name'], 'helper')
            self.assertEqual(loads.call_count, 0)

    def test_append_result_keeps_call_from_previous_read(self):
        rows = launch()
        self.write(rows[:1])
        self.assertEqual(cx._launch_proofs(str(self.path)), [])
        with self.path.open('ab') as stream:
            stream.write((json.dumps(rows[1]) + '\n').encode())
        self.assertEqual(cx._launch_proofs(str(self.path)), old._launch_proofs(str(self.path)))

    def test_partial_json_and_valid_unterminated_line_are_not_lost_or_duplicated(self):
        rows = launch()
        body = json.dumps(rows[1]).encode()
        self.path.write_bytes(json.dumps(rows[0]).encode() + b'\n' + body[:len(body)//2])
        self.assertEqual(cx._launch_proofs(str(self.path)), [])
        with self.path.open('ab') as stream:
            stream.write(body[len(body)//2:])
        self.assertEqual(cx._launch_proofs(str(self.path)), old._launch_proofs(str(self.path)))
        with self.path.open('ab') as stream:
            stream.write(b'\n')
        self.assertEqual(len(cx._launch_proofs(str(self.path))), 1)

    def test_truncation_inode_replacement_and_missing_file_reset_proofs(self):
        self.write(launch() + [record('user', '填充' * 1000)])
        self.assertEqual(len(cx._launch_proofs(str(self.path))), 1)
        self.write([])
        self.assertEqual(cx._launch_proofs(str(self.path)), [])
        self.write(launch())
        self.assertEqual(len(cx._launch_proofs(str(self.path))), 1)
        replacement = self.path.with_suffix('.new')
        replacement.write_text('{}\n')
        replacement.replace(self.path)
        self.assertEqual(cx._launch_proofs(str(self.path)), [])
        self.path.unlink()
        self.assertEqual(cx._launch_proofs(str(self.path)), [])

    def test_warm_read_is_bounded_by_append_and_anchor(self):
        self.write(launch() + [record('user', '填充' * 10000)])
        cx._launch_proofs(str(self.path))
        delta = (json.dumps(record('user', '追加')) + '\n').encode()
        with self.path.open('ab') as stream:
            stream.write(delta)
        real_open, reads = open, []

        def tracked_open(*args, **kwargs):
            stream = real_open(*args, **kwargs)
            proxy = mock.MagicMock(wraps=stream)
            proxy.__enter__.return_value = proxy
            proxy.__exit__.side_effect = stream.__exit__
            proxy.read.side_effect = lambda size=-1: (reads.append(size), stream.read(size))[1]
            return proxy

        with mock.patch('tower_app.features.sessions.runtimes.mirror_codex_proofs.open', side_effect=tracked_open):
            cx._launch_proofs(str(self.path))
        self.assertEqual(reads, [128, len(delta)])
        with mock.patch('tower_app.features.sessions.runtimes.mirror_codex_proofs.open') as opened:
            cx._launch_proofs(str(self.path))
            opened.assert_not_called()

    def test_cold_tail_is_limited_but_accumulated_proofs_survive_appends(self):
        self.write([record('user', '前缀' * 1000)] + launch())
        with mock.patch.object(cx, 'TAIL_MAX', 2048), mock.patch.object(old, 'TAIL_MAX', 2048):
            self.assertEqual(cx._launch_proofs(str(self.path)), old._launch_proofs(str(self.path)))
            with self.path.open('ab') as stream:
                stream.write((json.dumps(record('user', '追加' * 2000)) + '\n').encode())
            self.assertEqual(len(cx._launch_proofs(str(self.path))), 1)

    def test_command_memo_has_a_bound_and_skips_oversized_keys(self):
        for index in range(520):
            cx._start_names(f'herdr agent start helper-{index} --kind codex')
        self.assertEqual(cx._names.cache_info().currsize, 512)
        before = cx._names.cache_info()
        cx._start_names(' ' * 17000 + 'herdr agent start large --kind codex')
        self.assertEqual(cx._names.cache_info(), before)

    def test_command_memo_reuses_parse_without_sharing_mutable_set(self):
        command = 'herdr agent start memo-helper --kind codex --pane w1:p9'
        with mock.patch.object(cx.shlex, 'shlex', wraps=cx.shlex.shlex) as parse:
            cx._start_names(command).clear()
            for _ in range(10):
                self.assertEqual(cx._start_names(command), {'memo-helper'})
            self.assertEqual(parse.call_count, 1)

    def test_attach_cache_reuses_decisions_but_keeps_fresh_child_fields(self):
        self.write(launch())
        panes = [pane('1'), pane('2', 'codex')]
        clock = self.enterContext(mock.patch.object(cx.time, 'monotonic', return_value=100.0))
        with mock.patch.object(cx, '_launch_proofs', wraps=cx._launch_proofs) as scan:
            first = groups(panes)
            self.assertEqual(cx.attach(panes, first), set())
            second = groups(panes)
            second[0][1][1].update(name='最新名称', status='在跑')
            cx.attach(panes, second)
            self.assertEqual(second[0][1][0]['codex'][0]['name'], '最新名称')
            self.assertEqual(second[0][1][0]['codex'][0]['status'], '在跑')
            self.assertEqual(scan.call_count, 1)
            clock.return_value = 103.0
            cx.attach(panes, groups(panes))
            self.assertEqual(scan.call_count, 2)

    def test_new_child_invalidates_attach_snapshot_and_finds_appended_launch(self):
        self.write([])
        panes = [pane('1')]
        cx.attach(panes, groups(panes))
        with self.path.open('ab') as stream:
            stream.write(('\n'.join(json.dumps(r) for r in launch()) + '\n').encode())
        panes.append(pane('2', 'codex'))
        result = groups(panes)
        self.assertEqual(cx.attach(panes, result), set())


if __name__ == '__main__':
    unittest.main()
