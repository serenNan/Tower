"""新建会话扩 Pi / agy：固定起法、未就绪不发、客户端不能指定模型或命令。"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.sessions.launch.mirror_new_session as new

PI_ARGS = ['--model', 'wb-local/auto/deepseek-v4.1-flash', '--thinking', 'high']
AGY_ARGS = ['--model', 'gemini-4-neon-medium', '--dangerously-skip-permissions']
FULL = '--dangerously-skip-permissions'


class NewRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(new.ai_state, 'installed', return_value=True))  # 不看跑测试的电脑装了什么
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = os.path.realpath(self.tmp.name)
        new._RECENT.clear()
        self.calls = []
        self.runtime = None
        self.agent_name = None
        self.ready = True
        self.start_error = None
        self.reported_pane = 'w1:p2'
        self.panes = [{'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1', 'cwd': self.cwd}]
        self.enterContext(mock.patch.object(new.subprocess, 'run', side_effect=self.cli))

    def cli(self, args, **kwargs):
        self.calls.append(args)
        if args[1:3] == ['workspace', 'list']:
            result = {'workspaces': [{'workspace_id': 'w1', 'label': 'Tower'}]}
        elif args[1:3] == ['pane', 'list']:
            result = {'panes': self.panes}
        elif args[1:3] == ['tab', 'create']:
            self.panes.append({'pane_id': 'w1:p2', 'tab_id': 'w1:t2', 'workspace_id': 'w1', 'cwd': self.cwd})
            result = {'type': 'tab_created', 'tab': {'tab_id': 'w1:t2', 'workspace_id': 'w1'}, 'root_pane': self.panes[-1]}
        elif args[1:3] == ['agent', 'get']:
            result = {'agent': {'agent': self.runtime, 'name': self.agent_name, 'pane_id': 'w1:p2',
                                'interactive_ready': True, 'agent_session': {'value': None}}}
        else:
            if args[1:3] == ['agent', 'start']:
                self.runtime = args[args.index('--kind') + 1]
                self.agent_name = args[3]
                if self.start_error:
                    return subprocess.CompletedProcess(args, 1, '', json.dumps({'error': {'code': self.start_error}}))
            result = {'type': 'agent_started',
                      'agent': {'interactive_ready': self.ready, 'pane_id': self.reported_pane}}
        return subprocess.CompletedProcess(args, 0, json.dumps({'result': result}), '')

    def reset(self):
        self.calls.clear()
        self.panes = self.panes[:1]
        new._RECENT.clear()

    def data(self, runtime, **overrides):
        return dict(dict(runtime=runtime, workspace='w1', cwd=self.cwd, name='', prompt=''), **overrides)

    def response(self, data):
        code, body = new.create(data)
        return code, json.loads(body)

    def start_args(self):
        return next(a for a in self.calls if a[1:3] == ['agent', 'start'])

    def test_options_list_five_runtimes(self):
        code, body = new.options()
        self.assertEqual(code, 200)
        self.assertEqual([one['key'] for one in json.loads(body)['tools']], ['claude', 'codex', 'agy', 'opencode', 'pi'])

    def test_pi_uses_fixed_model_and_high_thinking(self):
        code, result = self.response(self.data('pi', prompt='第一条消息'))
        self.assertEqual(code, 201, result)
        self.assertEqual(result['pane'], 'w1:p2')
        self.assertEqual(self.start_args()[self.start_args().index('--') + 1:], PI_ARGS)
        prompts = [a for a in self.calls if a[1:3] == ['agent', 'prompt']]
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0][3], 'w1:p2')
        self.assertEqual(prompts[0][-1], '第一条消息')

    def test_agy_uses_gemini_4_neon_medium_like_open_line(self):
        code, result = self.response(self.data('agy', prompt='读任务书'))
        self.assertEqual(code, 201, result)
        start = self.start_args()
        self.assertEqual(start[start.index('--') + 1:], AGY_ARGS)
        self.assertEqual(start[start.index('--') + 1:].count(FULL), 1)
        self.assertNotIn('--conversation', start)
        self.assertEqual([a[3] for a in self.calls if a[1:3] == ['agent', 'prompt']], ['w1:p2'])

    def test_empty_prompt_does_not_send_anything(self):
        for runtime in ('pi', 'agy'):
            with self.subTest(runtime=runtime):
                self.reset()
                self.assertEqual(self.response(self.data(runtime))[0], 201)
                self.assertFalse([a for a in self.calls if a[1:3] == ['agent', 'prompt']])

    def test_not_ready_never_sends_and_keeps_pane(self):
        """未就绪（正确 pane）与 pane 不符两种情况都不发首条消息、不给链接。"""
        cases = (('pi', False, 'w1:p2'), ('agy', False, 'w1:p2'),
                 ('pi', True, 'w1:p9'), ('agy', True, 'w1:p9'))
        for runtime, ready, reported in cases:
            with self.subTest(runtime=runtime, ready=ready, reported=reported):
                self.reset()
                self.ready, self.reported_pane = ready, reported
                code, result = self.response(self.data(runtime, prompt='第一条消息'))
                self.assertEqual(code, 502, result)
                self.assertEqual(result['pane'], 'w1:p2')
                self.assertNotIn('url', result)
                self.assertFalse([a for a in self.calls if a[1:3] == ['agent', 'prompt']])
                self.assertEqual(sum(a[1:3] == ['agent', 'start'] for a in self.calls), 1)
        self.ready, self.reported_pane = True, 'w1:p2'

    def test_no_extra_readiness_polling_for_new_runtimes(self):
        """沿用 agent start 的就绪：pi/agy 不再另发 agent get。"""
        for runtime in ('pi', 'agy'):
            with self.subTest(runtime=runtime):
                self.reset()
                self.assertEqual(self.response(self.data(runtime, prompt='去'))[0], 201)
                self.assertEqual(sum(a[1:3] == ['agent', 'get'] for a in self.calls), 1)  # 只有 _identity
                self.assertEqual(sum(a[1:3] == ['agent', 'start'] for a in self.calls), 1)

    def test_existing_runtimes_unchanged(self):
        for runtime, tail in (('claude', ['--model', 'opus']),
                              ('codex', ['-m', 'gpt-6.1-sol', '-c', 'model_reasoning_effort=medium'])):
            with self.subTest(runtime=runtime):
                self.reset()
                self.assertEqual(self.response(self.data(runtime))[0], 201)
                start = self.start_args()
                self.assertEqual(start[start.index('--') + 1:], tail)

    def test_prompt_argv_is_one_plain_text_argument_for_every_runtime(self):
        """herdr agent prompt 只有 <TARGET> <TEXT> 两个位置参数：文本作为单个 argv，不加 --、不加选项。"""
        for runtime in ('claude', 'codex', 'pi', 'agy'):
            for text in ('--literal 开头的内容', '-x', '- hello', '正常换行\n第二行'):
                with self.subTest(runtime=runtime, text=text):
                    self.reset()
                    self.assertEqual(self.response(self.data(runtime, prompt=text))[0], 201)
                    prompts = [a for a in self.calls if a[1:3] == ['agent', 'prompt']]
                    self.assertEqual(prompts, [['herdr', 'agent', 'prompt', 'w1:p2', text]])

    def test_prompt_is_sent_once_even_for_hyphen_text(self):
        self.reset()
        self.assertEqual(self.response(self.data('agy', prompt='--wait'))[0], 201)
        prompts = [a for a in self.calls if a[1:3] == ['agent', 'prompt']]
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0][-1], '--wait')
        self.assertNotIn('--wait', prompts[0][1:4])

    def test_agy_directory_trust_failure_asks_a_human_without_typing(self):
        """agy 首次在隔离工作树启动会因目录信任停在确认：只报清楚提示，不代点、不发首条。"""
        self.reset()
        self.start_error = 'agent_not_ready'
        code, result = self.response(self.data('agy', prompt='读任务书'))
        self.assertEqual(code, 502, result)
        self.assertEqual(result['pane'], 'w1:p2')
        self.assertNotIn('url', result)
        self.assertIn('信任', result['error'])
        self.assertIn('Mac', result['error'])
        self.assertFalse([a for a in self.calls if a[1:3] in (['agent', 'prompt'], ['pane', 'send-text'], ['pane', 'send-keys'])])
        self.start_error = None

    def test_client_cannot_inject_model_or_command(self):
        for extra in ({'model': 'opus'}, {'command': 'rm -rf /'}, {'args': ['--yolo']}, {'thinking': 'max'}):
            with self.subTest(extra=extra):
                self.reset()
                self.assertEqual(self.response(dict(self.data('pi'), **extra))[0], 400)
                self.assertEqual(self.calls, [])
        self.assertEqual(self.response(self.data('pi'))[0], 201)
        self.assertEqual(self.start_args()[self.start_args().index('--') + 1:], PI_ARGS)


if __name__ == '__main__':
    unittest.main()
