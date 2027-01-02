"""资格证据：三种运行时的记录形状各不相同，不能拿 Claude 的判据去套 pi/codex；取不到就是证据不足。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.sessions.session_evidence as pe


def claude_row(kind, blocks):
    return {'type': kind, 'message': {'role': kind, 'content': blocks}}


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, rows):
        p = self.dir / name
        p.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
        return str(p)

    # ---------- 运行时识别 ----------
    def test_detects_three_runtimes(self):
        c = self.write('a.jsonl', [{'type': 'agent-setting'}, claude_row('assistant', [{'type': 'text', 'text': 'hi'}])])
        x = self.write('b.jsonl', [{'type': 'session_meta'}, {'type': 'turn_context'},
                                   {'type': 'response_item', 'payload': {'type': 'message'}}])
        p = self.write('c.jsonl', [{'type': 'session'}, {'type': 'model_change'},
                                   {'type': 'message', 'message': {'role': 'assistant', 'content': []}}])
        self.assertEqual(pe.detect_runtime(c), 'claude')
        self.assertEqual(pe.detect_runtime(x), 'codex')
        self.assertEqual(pe.detect_runtime(p), 'pi')

    def test_unknown_runtime_is_none(self):
        u = self.write('d.jsonl', [{'type': 'whatever'}])
        self.assertIsNone(pe.detect_runtime(u))
        self.assertIsNone(pe.detect_runtime(str(self.dir / 'missing.jsonl')))

    # ---------- 未配对工具调用 ----------
    def test_claude_pending_counts_unpaired_tool_use(self):
        path = self.write('c.jsonl', [
            claude_row('assistant', [{'type': 'tool_use', 'id': 'a'}]),
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'a'}]),
            claude_row('assistant', [{'type': 'tool_use', 'id': 'b'}]),
        ])
        self.assertEqual(pe.pending_calls(path), 1)

    def test_codex_pending_counts_function_call_without_output(self):
        path = self.write('x.jsonl', [
            {'type': 'response_item', 'payload': {'type': 'function_call', 'call_id': 'c1'}},
            {'type': 'response_item', 'payload': {'type': 'function_call_output', 'call_id': 'c1'}},
            {'type': 'response_item', 'payload': {'type': 'custom_tool_call', 'call_id': 'c2'}},
            {'type': 'response_item', 'payload': {'type': 'custom_tool_call_output', 'call_id': 'c2'}},
            {'type': 'response_item', 'payload': {'type': 'function_call', 'call_id': 'c3'}},
        ])
        self.assertEqual(pe.pending_calls(path), 1)

    def test_pi_pending_counts_tool_call_without_result(self):
        path = self.write('p.jsonl', [
            {'type': 'message', 'message': {'role': 'assistant',
                                            'content': [{'type': 'toolCall', 'id': 't1'}]}},
            {'type': 'message', 'message': {'role': 'toolResult', 'toolCallId': 't1', 'content': []}},
            {'type': 'message', 'message': {'role': 'assistant',
                                            'content': [{'type': 'toolCall', 'id': 't2'}]}},
        ])
        self.assertEqual(pe.pending_calls(path), 1)

    def test_pending_is_none_when_unreadable(self):
        self.assertIsNone(pe.pending_calls(str(self.dir / 'missing.jsonl')))

    # ---------- 后台任务 ----------
    def test_claude_background_launched_without_notice_is_running(self):
        path = self.write('c.jsonl', [claude_row('user', [
            {'type': 'tool_result', 'tool_use_id': 'a',
             'content': [{'type': 'text', 'text': 'Command running in background with ID: bg1'}]}])])
        self.assertTrue(pe.background_running(path))

    def test_claude_background_with_notice_is_finished(self):
        path = self.write('c.jsonl', [
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'a',
                                 'content': [{'type': 'text', 'text': 'Command running in background with ID: bg1'}]}]),
            claude_row('user', [{'type': 'text', 'text': '<task-notification><tool-use-id>bg1</tool-use-id><status>completed</status>'
                                                        '</task-notification>'}]),
        ])
        self.assertFalse(pe.background_running(path))

    def test_claude_notice_with_distinct_background_and_tool_ids_is_finished(self):
        """真实格式：启动回的后台 id（b3vd4）与完成通知的 <tool-use-id>（toolu_01）不是一个值。"""
        path = self.write('c.jsonl', [
            claude_row('assistant', [{'type': 'tool_use', 'id': 'toolu_01'}]),
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'toolu_01',
                                 'content': [{'type': 'text',
                                              'text': 'Command running in background with ID: b3vd4'}]}]),
            claude_row('user', [{'type': 'text', 'text': (
                '<task-notification>\n<task-id>b3vd4</task-id>\n<tool-use-id>toolu_01</tool-use-id>\n'
                '<status>completed</status>\n</task-notification>')}]),
        ])
        self.assertFalse(pe.background_running(path))

    def test_claude_notice_for_another_task_keeps_it_running(self):
        path = self.write('c.jsonl', [
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'toolu_01',
                                 'content': [{'type': 'text',
                                              'text': 'Command running in background with ID: b3vd4'}]}]),
            claude_row('user', [{'type': 'text', 'text': (
                '<task-notification><task-id>other99</task-id>'
                '<tool-use-id>toolu_99</tool-use-id><status>completed</status></task-notification>')}]),
        ])
        self.assertTrue(pe.background_running(path))

    def test_codex_started_turn_without_complete_is_running(self):
        path = self.write('x.jsonl', [
            {'type': 'event_msg', 'payload': {'type': 'task_started'}},
            {'type': 'event_msg', 'payload': {'type': 'task_complete'}},
            {'type': 'event_msg', 'payload': {'type': 'task_started'}},
        ])
        self.assertTrue(pe.background_running(path))

    def test_codex_all_turns_completed_is_finished(self):
        path = self.write('x.jsonl', [
            {'type': 'event_msg', 'payload': {'type': 'task_started'}},
            {'type': 'event_msg', 'payload': {'type': 'task_complete'}},
        ])
        self.assertFalse(pe.background_running(path))

    def test_pi_has_no_async_concept_but_readable_means_false(self):
        path = self.write('p.jsonl', [{'type': 'model_change'},
                                      {'type': 'message', 'message': {'role': 'assistant', 'content': []}}])
        self.assertFalse(pe.background_running(path))

    def test_background_is_none_when_record_unreadable_or_too_big(self):
        self.assertIsNone(pe.background_running(str(self.dir / 'missing.jsonl')))
        big = self.dir / 'big.jsonl'
        big.write_text('x' * 400 + '\n', encoding='utf-8')
        self.assertIsNone(pe.background_running(str(big), limit=100))

    # ---------- 合起来的资格判定 ----------
    def test_check_passes_on_clean_idle_record(self):
        path = self.write('c.jsonl', [claude_row('assistant', [{'type': 'text', 'text': '等你'}] )])
        got = pe.check({'transcript': path})
        self.assertEqual(got['verdict'], 'ok', got)
        self.assertEqual(got['runtime'], 'claude')
        self.assertEqual(got['pending_calls'], 0)
        self.assertFalse(got['background'])

    def test_check_refuses_on_pending_calls_with_reason(self):
        path = self.write('c.jsonl', [claude_row('assistant', [{'type': 'tool_use', 'id': 'a'}])])
        got = pe.check({'transcript': path})
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('子任务', got['reason'])

    def test_check_refuses_on_background_running(self):
        path = self.write('c.jsonl', [claude_row('user', [
            {'type': 'tool_result', 'tool_use_id': 'a',
             'content': [{'type': 'text', 'text': 'Async agent launched'}]}])])
        got = pe.check({'transcript': path})
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('后台', got['reason'])

    def test_check_refuses_when_evidence_insufficient(self):
        got = pe.check({'transcript': str(self.dir / 'missing.jsonl')})
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('证据不足', got['reason'])

    def test_check_refuses_unsupported_runtime(self):
        path = self.write('d.jsonl', [{'type': 'whatever'}])
        got = pe.check({'transcript': path, 'runtime': 'opencode'})
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('不支持', got['reason'])

    def test_check_reports_runtime_from_record_when_given(self):
        path = self.write('p.jsonl', [{'type': 'session'},
                                      {'type': 'message', 'message': {'role': 'assistant', 'content': []}}])
        got = pe.check({'transcript': path, 'runtime': 'pi'})
        self.assertEqual((got['verdict'], got['runtime']), ('ok', 'pi'))

    def test_check_refuses_when_declared_runtime_contradicts_record(self):
        path = self.write('p.jsonl', [{'type': 'session'},
                                      {'type': 'message', 'message': {'role': 'assistant', 'content': []}}])
        got = pe.check({'transcript': path, 'runtime': 'codex'})
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('不一致', got['reason'])

    def test_check_refuses_open_subagents_dir(self):
        path = self.write('c.jsonl', [claude_row('assistant', [{'type': 'text', 'text': 'ok'}])])
        sub = Path(path).with_suffix('') / 'subagents'
        sub.mkdir(parents=True)
        (sub / 'agent-1.jsonl').write_text('{}\n', encoding='utf-8')
        got = pe.check({'transcript': path}, park_at=None)
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('子', got['reason'])

    def test_check_ignores_subagents_older_than_park_time(self):
        path = self.write('c.jsonl', [claude_row('assistant', [{'type': 'text', 'text': 'ok'}])])
        sub = Path(path).with_suffix('') / 'subagents'
        sub.mkdir(parents=True)
        f = sub / 'agent-1.jsonl'
        f.write_text('{}\n', encoding='utf-8')
        old = os.path.getmtime(f) - 3600
        os.utime(f, (old, old))
        got = pe.check({'transcript': path}, park_at=os.path.getmtime(f) + 1)
        self.assertEqual(got['verdict'], 'ok', got)

    # ---------- 真实 Agent 工具的异步启动结果 ----------
    def test_async_agent_launch_by_agent_id_is_matched_by_task_id_notice(self):
        """真实格式：启动结果写 agentId: a78523dfb5c55ed67，完成通知只有 <task-id>，没有 <tool-use-id>。"""
        path = self.write('c.jsonl', [
            claude_row('assistant', [{'type': 'tool_use', 'id': 'toolu_01', 'name': 'Agent'}]),
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'toolu_01', 'content': [{'type': 'text', 'text': (
                'Async agent launched successfully.\nagentId: a78523dfb5c55ed67 (internal ID, do not mention)')}]}]),
            claude_row('user', [{'type': 'text', 'text': (
                '<task-notification>\n<task-id>a78523dfb5c55ed67</task-id>\n'
                '<output-file>/tmp/x.output</output-file>\n<status>completed</status>\n</task-notification>')}]),
        ])
        self.assertFalse(pe.background_running(path))

    def test_async_agent_launched_without_notice_is_running(self):
        path = self.write('c.jsonl', [claude_row('user', [
            {'type': 'tool_result', 'tool_use_id': 'toolu_01', 'content': [{'type': 'text', 'text': (
                'Async agent launched successfully.\nagentId: a78523dfb5c55ed67 (internal ID)')}]}])])
        self.assertTrue(pe.background_running(path))

    def test_claude_replayed_request_blob_is_not_a_new_call(self):
        """请求快照行把整段历史重放一遍：里面的工具调用早已有结果，不能再算成新发起（真事故：停放判「还有子任务」而按钮点不了）。"""
        path = self.write('c.jsonl', [
            claude_row('api-request-blob', [{'type': 'tool_use', 'id': 'old1'},
                                             {'type': 'tool_use', 'id': 'old2'}]),
            claude_row('assistant', [{'type': 'tool_use', 'id': 'new1'}]),
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'new1'}]),
        ])
        self.assertEqual(pe.pending_calls(path), 0)
        self.assertEqual(pe.check({'transcript': path, 'runtime': 'claude'})['verdict'], 'ok')

    def test_claude_api_request_row_is_also_ignored(self):
        """REPLAY 的第二项：api-request 请求元数据同样不带新发起，不能拿来配对。"""
        path = self.write('c.jsonl', [
            claude_row('api-request', [{'type': 'tool_use', 'id': 'old1'},
                                       {'type': 'tool_result', 'tool_use_id': 'old2'}]),
            claude_row('assistant', [{'type': 'tool_use', 'id': 'new1'}]),
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'new1'}]),
        ])
        self.assertEqual(pe.pending_calls(path), 0)

    def test_claude_blob_does_not_fake_a_running_background_task(self):
        """快照里带着老的后台启动串，但它早就通知完成了：不能因此判有后台任务。"""
        path = self.write('c.jsonl', [
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 't9',
                                 'content': [{'type': 'text', 'text': 'Command running in background with ID: bg9'}]}]),
            claude_row('user', [{'type': 'text', 'text': '<task-notification><task-id>bg9</task-id><status>completed</status></task-notification>'}]),
            claude_row('api-request-blob', [{'type': 'tool_result', 'tool_use_id': 't9',
                                             'content': [{'type': 'text', 'text': 'Command running in background with ID: bg9'}]}]),
        ])
        self.assertFalse(pe.background_running(path))

    def test_claude_real_unpaired_call_still_refuses(self):
        """真发起、真没回结果：过滤快照不能把这类真忙碌一起放过。"""
        path = self.write('c.jsonl', [
            claude_row('api-request-blob', [{'type': 'tool_use', 'id': 'old1'}]),
            claude_row('assistant', [{'type': 'tool_use', 'id': 'live1'}]),
        ])
        self.assertEqual(pe.pending_calls(path), 1)
        got = pe.check({'transcript': path, 'runtime': 'claude'})
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('未结束的内部子任务', got['reason'])

    def test_claude_notice_in_blob_still_counts_as_finished(self):
        """快照行不参与配对，但里面的完成通知照样算数：不然真写进来的通知会被漏掉、白白判在跑。"""
        path = self.write('c.jsonl', [
            claude_row('user', [{'type': 'tool_result', 'tool_use_id': 't9',
                                 'content': [{'type': 'text', 'text': 'Command running in background with ID: bg9'}]}]),
            claude_row('api-request-blob', [{'type': 'text', 'text': '<task-notification><task-id>bg9</task-id><status>completed</status></task-notification>'}]),
        ])
        self.assertFalse(pe.background_running(path))

    def test_agent_id_without_space_and_long_id_are_matched(self):
        """id 可能很长、也可能紧贴冒号没空格：两种写法都要认出来。"""
        for text, task in (('agentId:a78523dfb5c55ed67', 'a78523dfb5c55ed67'),
                           ('agentId: ' + 'a' * 40, 'a' * 40)):
            with self.subTest(text=text):
                path = self.write('c.jsonl', [
                    claude_row('user', [{'type': 'tool_result', 'tool_use_id': 'toolu_01',
                                         'content': [{'type': 'text', 'text': text}]}]),
                    claude_row('user', [{'type': 'text', 'text': '<task-notification><task-id>' + task +
                                                               '</task-id><status>completed</status></task-notification>'}]),
                ])
                self.assertFalse(pe.background_running(path))


if __name__ == '__main__':
    unittest.main()
