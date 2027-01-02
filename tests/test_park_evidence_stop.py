"""后台任务启动与结束的认法：停掉的不再发通知、转后台的提示语不同、监视只播报、正文会引用提示语。

记录行照真实会话的形状写（命令内容已脱敏），只认工具自己给的结构，不认正文里引用的话。
"""
import json
import tempfile
import unittest
from pathlib import Path

import tower_app.features.sessions.session_evidence as pe

TASK = 'b2zg1mp6x'
LAUNCHED = ('Command running in background with ID: %s. Output is being written to: /tmp/tasks/%s.output. '
            'You will be notified when it completes')
TIMED_OUT = ('Command did not complete within its 120s timeout and was moved to the background (ID: %s). '
             'Output is being written to: /tmp/tasks/%s.output.')


def use(tool_id, name, **args):
    return {'type': 'assistant', 'isSidechain': False, 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': tool_id, 'name': name, 'input': args}]}}


def result(tool_id, text, error=None, extra=None):
    block = {'type': 'tool_result', 'tool_use_id': tool_id, 'content': text}
    if error is not None:
        block['is_error'] = error
    return {'type': 'user', 'isSidechain': False, 'message': {'role': 'user', 'content': [block]},
            'toolUseResult': extra if extra is not None else text}


def launch(task=TASK, text=LAUNCHED):
    return [use('toolu_run', 'Bash', command='npm test'),
            result('toolu_run', text % (task, task), False, {'stdout': '', 'stderr': '', 'backgroundTaskId': task})]


def stopped_text(task=TASK, said=None):
    return json.dumps({'message': 'Successfully stopped task: %s (npm test)' % (said or task),
                       'task_id': task, 'task_type': 'local_bash', 'command': 'npm test'})


def notice(task):
    return {'type': 'user', 'message': {'role': 'user', 'content':
            '<task-notification>\n<task-id>%s</task-id>\n<status>completed</status>\n</task-notification>' % task}}


def agent_launch(task):
    """真实启动结果：任务号以工具字段为准，正文里不一定找得到。"""
    return [use('toolu_a', 'Agent'), result('toolu_a', 'Async agent launched successfully.', None,
                                            {'status': 'async_launched', 'agentId': task})]


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def verdict(self, rows):
        path = Path(self._tmp.name) / 'c.jsonl'
        path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
        got = pe.check({'transcript': str(path), 'runtime': 'claude'})
        self.assertEqual(pe.background_running(str(path)), got['background'])
        return got

    def assertBlocked(self, rows):
        got = self.verdict(rows)
        self.assertEqual((got['verdict'], got['background']), ('refuse', True), got)
        self.assertIn('后台任务', got['reason'])

    def assertClear(self, rows):
        self.assertEqual(self.verdict(rows)['verdict'], 'ok')


class StoppedTaskTest(Base):
    def test_successful_stop_without_notice_is_finished(self):
        self.assertClear(launch() + [use('toolu_stop', 'TaskStop', task_id=TASK),
                                     result('toolu_stop', stopped_text())])

    def test_failed_stop_keeps_it_running(self):
        for text in ('<tool_use_error>No task found with ID: %s</tool_use_error>' % TASK, stopped_text()):
            with self.subTest(text=text):
                self.assertBlocked(launch() + [use('toolu_stop', 'TaskStop', task_id=TASK),
                                               result('toolu_stop', text, True)])

    def test_stop_without_success_wording_keeps_it_running(self):
        text = json.dumps({'message': 'Failed to stop task: ' + TASK, 'task_id': TASK})
        self.assertBlocked(launch() + [use('toolu_stop', 'TaskStop', task_id=TASK), result('toolu_stop', text)])

    def test_stopping_another_task_keeps_it_running(self):
        self.assertBlocked(launch() + [use('toolu_stop', 'TaskStop', task_id='bother123'),
                                       result('toolu_stop', stopped_text('bother123'))])

    def test_message_and_id_must_name_the_same_task(self):
        for task, said in ((TASK, 'bother123'), ('bother123', TASK), (TASK, TASK + 'zz')):
            with self.subTest(task=task, said=said):
                self.assertBlocked(launch() + [use('toolu_stop', 'TaskStop', task_id=TASK),
                                               result('toolu_stop', stopped_text(task, said))])

    def test_quoted_success_is_not_a_stop(self):
        quotes = {
            '别的工具输出': [use('toolu_cat', 'Bash', command='cat x'), result('toolu_cat', stopped_text(), False)],
            '用户正文': [{'type': 'user', 'message': {'role': 'user', 'content': stopped_text()}}],
            '助手正文': [{'type': 'assistant', 'message': {'role': 'assistant', 'content': [
                {'type': 'text', 'text': stopped_text()}]}}],
            '找不到调用的结果': [result('toolu_gone', stopped_text())],
        }
        for name, rows in quotes.items():
            with self.subTest(name):
                self.assertBlocked(launch() + rows)

    def test_stop_call_without_result_yet_is_refused(self):
        self.assertEqual(self.verdict(launch() + [use('toolu_stop', 'TaskStop', task_id=TASK)])['verdict'], 'refuse')


class MovedToBackgroundTest(Base):
    WORDINGS = (
        TIMED_OUT,
        'Command was moved to the background (ID: %s) so that a message that arrived while it was running can reach '
        'you. Output is being written to: /tmp/tasks/%s.output.',
        'Command was manually backgrounded by user with ID: %s. Output is being written to: /tmp/tasks/%s.output.',
    )

    def test_moved_command_is_running_until_notice_or_stop(self):
        for text in self.WORDINGS:
            with self.subTest(text=text[:40]):
                rows = launch(text=text)
                self.assertBlocked(rows)
                self.assertClear(rows + [notice(TASK)])
                self.assertClear(rows + [use('toolu_stop', 'TaskStop', task_id=TASK),
                                         result('toolu_stop', stopped_text())])

    def test_notice_left_in_queue_counts_only_when_ended(self):
        """会话退出时被杀的任务，通知只留在排队行里；没有结束状态的是进度播报，用户排队的话也不算。"""
        def queued(text):
            return [{'type': 'queue-operation', 'operation': 'enqueue', 'content': text}]
        body = '<task-notification>\n<task-id>%s</task-id>\n%s</task-notification>'
        rows = launch(text=TIMED_OUT)
        for status in ('completed', 'failed', 'killed', 'stopped'):
            with self.subTest(status):
                self.assertClear(rows + queued(body % (TASK, '<status>%s</status>\n' % status)))
        ended = '<status>killed</status>\n'
        for name, text in (('进度播报', body % (TASK, '<event>ready</event>\n')),
                           ('别的任务', body % ('bother123', ended)),
                           ('用户引用', '看下这个 ' + body % (TASK, ended))):
            with self.subTest(name):
                self.assertBlocked(rows + queued(text))

    def test_id_comes_from_the_tool_not_from_earlier_output(self):
        """命令转后台前自己打印过带 id: 的内容，不能把那个当成任务号。"""
        rows = launch(text='user id: 12345\n' + LAUNCHED)
        self.assertBlocked(rows)
        self.assertBlocked(rows + [notice('12345')])
        self.assertClear(rows + [notice(TASK)])

    def test_quoted_timeout_wording_is_not_a_launch(self):
        self.assertClear([use('toolu_cat', 'Bash', command='cat x'),
                          result('toolu_cat', TIMED_OUT % (TASK, TASK), False, {'stdout': '', 'stderr': ''})])



class QuotedLaunchTest(Base):
    """查这类问题的会话会读到、打印出启动提示语；没真启动过任务就不该拦。"""

    def test_quoted_launch_wording_is_not_a_launch(self):
        said = LAUNCHED % ('toolu_x', 'toolu_x')
        quotes = {
            '命令输出': ('Bash', 'app.log:12: ' + said, {'stdout': 'app.log:12: ' + said, 'stderr': ''}),
            '读文件': ('Read', '1\t' + said, {'type': 'text', 'file': {}}),
            '命令报错': ('Bash', 'Exit code 1\n' + said, 'Error: Exit code 1\n' + said),
            '子会话回报': ('Agent', '结论：Async agent launched 后面跟着 agentId: abc123',
                      {'status': 'completed', 'agentId': 'abc123'}),
        }
        for name, (tool, text, extra) in quotes.items():
            with self.subTest(name):
                self.assertClear([use('toolu_q', tool), result('toolu_q', text, False, extra)])

    def test_real_launch_beside_a_quote_still_blocks(self):
        quote = [use('toolu_q', 'Bash'), result('toolu_q', 'x ' + LAUNCHED % ('zzz', 'zzz'), False, {'stdout': ''})]
        self.assertBlocked(quote + launch())
        self.assertClear(quote + launch() + [notice(TASK)])

    def test_old_record_without_tool_fields_still_blocks(self):
        row = result('toolu_run', LAUNCHED % (TASK, TASK))
        del row['toolUseResult']
        self.assertBlocked([use('toolu_run', 'Bash'), row])

    def test_async_agent_uses_its_own_id(self):
        rows = agent_launch('a78523dfb5c5')
        self.assertBlocked(rows)
        self.assertClear(rows + [notice('a78523dfb5c5')])


class SharedRowTest(Base):
    def test_notice_beside_another_launch_does_not_end_it(self):
        """快照行一条消息里既有刚启动的结果、又有别的任务的完成通知：不能把刚启动的也当结束。"""
        shared = {'type': 'api-request-blob', 'message': {'role': 'user', 'content': [
            {'type': 'tool_result', 'tool_use_id': 'toolu_run', 'content': LAUNCHED % (TASK, TASK)},
            {'type': 'text', 'text': notice('bother123')['message']['content']}]}}
        self.assertBlocked(launch() + [shared])


class WatchTest(Base):
    """监视任务、工作流：启动结果只有 taskId；监视的进度播报也是 task-notification，但不代表结束。"""
    MONITOR = [use('toolu_m', 'Monitor', command='tail -f x'),
               result('toolu_m', 'Monitor started (task %s, expires in 30m unless the source ends first)' % TASK,
                      None, {'taskId': TASK, 'timeoutMs': 1800000, 'persistent': False})]
    WORKFLOW = [use('toolu_w', 'Workflow'),
                result('toolu_w', 'Workflow launched in background. Task ID: %s' % TASK, None,
                       {'status': 'async_launched', 'taskId': TASK, 'runId': 'wf_1', 'taskType': 'local_workflow'})]
    OVER = ('[Monitor expired after 30m with 3 events delivered. Re-arm it if you still need the watch.]',
            '[Monitor stopped — too much output (12 events suppressed over 30s). Restart with a more selective source.]',
            'Monitor timed out.')

    def told(self, inner, task=TASK):
        body = '<task-notification>\n<task-id>%s</task-id>\n%s\n</task-notification>' % (task, inner)
        return ({'type': 'user', 'message': {'role': 'user', 'content': body}},
                {'type': 'queue-operation', 'operation': 'enqueue', 'content': body},
                {'type': 'api-request-blob', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': body}]}})

    def test_running_until_it_ends(self):
        for name, rows in (('监视', self.MONITOR), ('工作流', self.WORKFLOW)):
            with self.subTest(name):
                self.assertBlocked(rows)
                self.assertClear(rows + [use('toolu_stop', 'TaskStop', task_id=TASK),
                                         result('toolu_stop', stopped_text())])
                for status in ('completed', 'failed', 'killed', 'stopped'):
                    for row in self.told('<status>%s</status>' % status):
                        self.assertClear(rows + [row])

    def test_progress_event_is_not_the_end(self):
        for event in ('ready', '<status>completed</status>', '说明：[Monitor expired after 30m] 这句是日志里的\nnext'):
            for row in self.told('<summary>Monitor event: "x"</summary>\n<event>%s</event>' % event):
                with self.subTest(event=event, kind=row['type']):
                    self.assertBlocked(self.MONITOR + [row])

    def test_harness_closing_event_is_the_end(self):
        for event in self.OVER:
            for row in self.told('<summary>Monitor event: "x"</summary>\n<event>%s</event>' % event):
                with self.subTest(event=event, kind=row['type']):
                    self.assertClear(self.MONITOR + [row])

    def test_notice_without_an_ended_status_is_not_the_end(self):
        """子会话被重新唤起也发通知，说的是「又在跑了」；没见过的状态同样不当结束。"""
        resumed = '<summary>Agent "x" was resumed by the user</summary>\n<note>it is running again.</note>'
        for inner in (resumed, '<status>running</status>', '<status>running</status>\n<note>completed</note>'):
            for row in self.told(inner):
                with self.subTest(inner=inner, kind=row['type']):
                    self.assertBlocked(agent_launch(TASK) + [row])

    def test_every_notice_in_a_row_counts_and_trailing_text_does_not(self):
        body = [self.told(inner, task)[0]['message']['content'] for inner, task in (
            ('<status>completed</status>', 'bother123'), ('<status>completed</status>', TASK))]
        both = {'type': 'user', 'message': {'role': 'user', 'content': '\n'.join(body)}}
        self.assertClear(self.MONITOR + [both])
        trailing = body[0] + '\n<task-id>%s</task-id> <status>completed</status>' % TASK
        self.assertBlocked(self.MONITOR + [{'type': 'user', 'message': {'role': 'user', 'content': trailing}}])

    def test_other_task_ending_in_the_same_row_does_not_end_this_one(self):
        """快照行会把多条通知拼在一起：别的任务结束不能带着这个一起放行。"""
        progress = self.told('<event>ready</event>')[2]['message']['content']
        ended = self.told('<status>completed</status>', 'bother123')[2]['message']['content']
        self.assertBlocked(self.MONITOR + [{'type': 'api-request-blob',
                                            'message': {'role': 'user', 'content': progress + ended}}])


if __name__ == '__main__':
    unittest.main()
