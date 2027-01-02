import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.forecast import session_observer as observer


def pane(identity='one', status='在跑', **extra):
    return dict(id=identity, sid='session-' + identity, name='私密项目', status=status, agent='codex', **extra)


def event(kind, **fields):
    return json.dumps(dict(type='response_item', payload=dict(type=kind, **fields))).encode()


class ObserverTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.dict(os.environ, TOWER_LOCAL_ENV=str(self.root / 'tower.env'), TOWER_PREVIEW='0',
                                     TOWER_SESSION_ESTIMATE='on'))

    def test_compact_pi_and_private_context(self):
        def record(kind, role, content, **fields):
            return json.dumps(dict(type=kind, message=dict(role=role, content=content), **fields)).encode()
        lines = [record('user', 'user', '先排查'), record('user', 'user', '修复页面。后文不外发'),
                 record('system', 'user', '摘要', subtype='compact_boundary'),
                 record('user', 'user', '压缩摘要', isCompactSummary=True)]
        lines += [event('function_call', name='read')] * 15
        lines += [event('message', role='assistant', content=text) for text in
                  ['开始', '定位', '修改', '复测', 'token=abc', 'key:xyz', '密码 abc', 'cookie abc',
                   'Bearer xx', '13800138000', 'a@b.com', '/Users/name/private/file', 'C:\\Users\\name\\file']]
        lines += [event('function_call_output', output='原始输出'),
                  record('message', 'assistant', [dict(type='toolCall', name='read')])]
        facts = observer._signals(lines, 0)
        self.assertEqual((facts.req_text, facts.prev_turn, facts.recent_updates), ('修复页面', '先排查', ('定位','修改','复测')))
        self.assertEqual((facts.ops_total, len(facts.labels), facts.ended), (16, 12, False))
        for answer, expected in [('你拍上线', True), ('无', False)]:
            self.assertEqual(observer._signals(lines + [record('message','assistant','AWAITING: '+answer)], 0)[-2:], (True, expected))

    def test_budget_and_no_tools(self):
        gateway = Mock(return_value=('{"0":{"stage":"开发","percent":51,"confidence":"高"}}', {}, 1))
        for clue in [dict(req_text='写报告'), dict(recent_updates=['正在核对']), dict(todo=dict(done=1,total=2))]:
            self.assertEqual(observer.classify([clue], gateway)[0][1], 51)
            with patch('tower_plugins.forecast.observer_estimate.fail_log.note') as note:  # 失败要留下时间和原因
                self.assertEqual(observer.classify([clue], Mock(side_effect=OSError('x'))), [])
            note.assert_called_once()
            self.assertIsNone(observer.classify([dict(clue, warning=True)], gateway)[0][1])
        text = '"' * 1000
        observer.classify([dict(req_text=text, recent_updates=[text]*4, ops=['编辑']*30, ops_total=30,
                                todo=dict(done=1,total=3,current=text), prev_turn=text, raw='不可外发')], gateway)
        body = gateway.call_args.args[0][1]['content']
        self.assertLessEqual(len(body), 1000)
        self.assertNotIn('不可外发', body)
        self.assertEqual(len(json.loads(body)['0']['ops_recent']), 12)

    def test_cooldown_retry_todo_backtrack_and_metrics(self):
        from tower_plugins.forecast import observer_metrics
        path = self.root / 'record'
        user = dict(type='user', timestamp='2026-01-01T00:00:00Z', message=dict(role='user', content='请核对'))
        path.write_bytes(json.dumps(user).encode()+b'\n'+event('function_call_output',output='x'*140000) + b'\n')
        model = Mock(side_effect=[[('开发', None, '')], [('开发', 51, '1分钟内')], TimeoutError()])
        reader = observer.Observer(lambda member: path, model)
        groups = [('work',[pane()])]
        key = observer.identity(pane())
        plan = dict(items=[dict(content='检查'*30, status='in_progress')])
        def scan():
            reader.next_scan = 0
            reader.snapshot(groups)
            self.drain(reader)
            return reader.snapshot(groups)[0]
        with patch('tower_plugins.live_progress.mirror_todo_tail.load', return_value=plan), patch.object(observer.time, 'monotonic', return_value=100) as clock:
            row = scan()
            self.assertEqual((row['percent'], row['eta'], row['assessment']), (95, '', ''))
            self.assertEqual(reader.samples[key].assessment, '依据不足')
            self.assertEqual(reader.next_scan, 102)
            evidence = model.call_args.args[0][0]
            self.assertIsNotNone(evidence['elapsed'])
            self.assertEqual(evidence['todo'], dict(done=0,total=1,current='检查'*20))
            plan['items'][0]['content'] = '密码 secret'
            clock.return_value = 104.99
            scan()
            self.assertEqual(model.call_count, 1)
            clock.return_value = 105
            scan()
            self.assertEqual(reader.samples[key].percent, 51)
            self.assertNotIn('secret', str(model.call_args))
            clock.return_value = 110
            scan()
            self.assertEqual(model.call_count, 2)
            with path.open('ab') as stream:
                stream.write(event('function_call', name='read') + b'\n')
            scan()
            self.assertEqual(reader.samples[key].eta, '1分钟内')
            self.assertEqual(model.call_count, 3)
            self.assertEqual(reader.samples[key].expires, 230)
            with path.open('ab') as stream:
                stream.write(event('message', role='assistant', phase='final', content='AWAITING: 你拍上线') + b'\n')
            self.assertEqual(scan()['percent'], 100)
            scan()
        metrics = self.root / 'observer-metrics.jsonl'
        self.assertEqual([json.loads(line)['event'] for line in metrics.read_text().splitlines()], ['pred','end'])
        self.assertNotRegex(metrics.read_text(), '私密|核对|secret|session-one')
        self.assertEqual(observer_metrics.summary(metrics)['coverage'], 1)
        self.assertEqual(observer_metrics.summary(metrics)['errors'], {'0-10': 1, '10-25': 0, '>25': 0})
        with patch.dict(os.environ, TOWER_PREVIEW='1'):
            metrics.unlink()
            reader.samples.clear()
            scan()
            self.assertFalse(metrics.exists())

    def test_idle_final_and_rotation(self):
        from tower_plugins.forecast import observer_metrics
        path = self.root / 'record'
        path.write_bytes(event('message', role='user', content='核对页面') + b'\n')
        reader = observer.Observer(lambda member: path, Mock(return_value=[('验证', 55, '')]))
        member = pane()
        groups = [('work', [member])]
        reader.snapshot(groups)
        self.drain(reader)
        with path.open('ab') as stream:
            stream.write(event('message', role='assistant', phase='final', content='AWAITING: 你拍发布') + b'\n')
        member['status'] = '空闲'
        with patch.object(observer_metrics, 'LIMIT', 1):
            reader.snapshot(groups)
            self.drain(reader)
        metrics = self.root / 'observer-metrics.jsonl'
        self.assertEqual(json.loads(metrics.read_text())['event'], 'end')
        self.assertEqual(observer_metrics.summary(metrics)['coverage'], 1)
        reader.model.assert_called_once()

    def test_private_blocks_never_become_progress(self):
        records = [event('message', role='user', content='检查入口'),
                   event('message', role='assistant', phase='analysis', content='内部推理'),
                   event('reasoning', role='assistant', content='隐藏内容'),
                   event('custom_tool_call_output', role='assistant', content='原始结果'),
                   event('message', role='assistant', content=[dict(type='thinking', text='思考'),
                                                              dict(type='output_text', text='已定位。其余对话')])]
        self.assertEqual(observer._signals(records, 0).recent_updates, ('已定位',))

    def test_development_sentences_reach_gateway(self):
        gateway = Mock(return_value=('{}', {}, 1))
        for text in ('修改 parser.py 处理空列表异常', '更新 README.md', '修复排序错误',
                     '检查 stats.py 和 mod_a.py', '核对 config.json', '兼容 3.10 和 v4.1'):
            with self.subTest(text=text):
                facts = observer._signals([event('message', role='user', content=text)], 0)
                observer.classify([dict(req_text=facts.req_text)], gateway)
                self.assertEqual(json.loads(gateway.call_args.args[0][1]['content'])['0'].get('req_text'), text)

    def test_previous_percent_reaches_gateway_only_for_valid_integers(self):
        gateway = Mock(return_value=('{}', {}, 1))
        for value in (None, 0, 51, 99, -1, 100, False, 2.5, '42'):
            with self.subTest(value=value):
                evidence = observer.Sample((), ('测试',), '', percent=value).evidence()
                self.assertEqual('prev_percent' in evidence, value is not None)
                observer.classify([evidence], gateway)
                payload = json.loads(gateway.call_args.args[0][1]['content'])['0']
                if type(value) is int and 0 <= value <= 99:
                    self.assertEqual(payload['prev_percent'], value)
                else:
                    self.assertNotIn('prev_percent', payload)

    def test_private_sentences_never_reach_gateway(self):
        gateway = Mock(return_value=('{}', {}, 1))
        for text in ('客户星河商贸的需求', '星河商贸有限公司', '来自 #星河（w1:p2）：转交',
                     '来自 星河：\n请核对', '[飞书] 星河', '[Image #1] 星河', '[附 2 个文件] 星河',
                     '[Telegram] 星河', '【微信】星河', '<channel source="tg">星河</channel>',
                     '附件：星河', '星河.docx', '看 `secret.py`', '请看下文\n```py\nprint(1)\n```',
                     '星河.example.org', '星河。com.cn', '地址 10.0.0.1', '地址 2001:db8::1',
                     '账号 abc', '单号 AB42', '订单 12345', '编号 １２３４５', '检查 aBcd1234EFgh',
                     '短串 abcd12\u200bef3456', 'File "parser.py", line 3', 'Traceback (most recent call last)',
                     '访问example.com查看', '地址10.0.0.1可用', '星河。org', '星河.pdf',
                     'RuntimeException: 星河', 'ValueError: 星河', '错误堆栈：星河'):
            with self.subTest(text=text):
                facts = observer._signals([event('message', role=role, content=text)
                                           for role in ('user', 'assistant')], 0)
                observer.classify([dict(req_text=facts.req_text, recent_updates=facts.recent_updates,
                                        prev_turn=text, todo=dict(done=0, total=1, current=text), ops=['阅读'])], gateway)
                payload = json.loads(gateway.call_args.args[0][1]['content'])['0']
                self.assertEqual((payload.get('req_text'), payload['recent_updates'], payload.get('prev_turn'),
                                  payload['todo']['current']), (None, [], None, ''))
        blocks = [dict(type='text', text='星河报价'), dict(type='input_file', filename='报价')]
        self.assertFalse(observer._signals([event('message', role='user', content=blocks)], 0).req_text)
        attached = dict(type='user', attachments=['报价'], message=dict(role='user', content='星河报价'))
        self.assertFalse(observer._signals([json.dumps(attached).encode()], 0).req_text)
        with patch('tower_plugins.forecast.observer_estimate.mask', return_value='已遮盖'):
            self.assertFalse(observer.short_text('核对页面', 40))
        self.assertEqual(observer.short_text('已核对页面。准备验收', 40), '已核对页面')

    def test_short_credentials_blocked_at_all_gateway_inputs(self):
        gateway = Mock(return_value=('{}', {}, 1))
        examples = ['验证码 4821', '访问码 Ab3xY9', '令牌 abc123', '我的PIN是4821']
        examples += [word + ' 4821' for word in '校验码 授权码 私钥 公钥 凭据 凭证 秘钥 密匙 通行码 安全码 PIN码 OTP passcode authcode'.split()]
        for text in examples:
            with self.subTest(text=text):
                observer.classify([dict(req_text=text, recent_updates=[text], prev_turn=text,
                                        todo=dict(done=0, total=1, current=text), ops=['阅读'])], gateway)
                body = gateway.call_args.args[0][1]['content']
                self.assertNotIn(text.split()[-1], body)
                data = json.loads(body)['0']
                self.assertEqual((data.get('req_text'), data['recent_updates'], data.get('prev_turn'),
                                  data['todo']['current']), (None, [], None, ''))

    def test_meta_user_does_not_reset_request_or_operations(self):
        records = [event('message', role='user', content='核对页面'), event('function_call', name='read')]
        before = observer._signals(records, 0)
        meta = dict(type='user', isMeta=True, message=dict(role='user', content='系统提醒'))
        after = observer._signals(records + [json.dumps(meta).encode()], 0)
        self.assertEqual((after.turn, after.req_text, after.ops_total, after.labels),
                         (before.turn, '核对页面', 1, ['阅读']))

    def test_insufficient_dedup_and_transient_retry(self):
        path = self.root / 'record'
        path.write_bytes(event('message', role='user', content='核对页面') + b'\n')
        model = Mock(side_effect=[[('验证', None, '')], TimeoutError(), [('验证', 42, '')]])
        reader = observer.Observer(lambda member: path, model)
        groups = [('work', [pane()])]
        with patch.object(observer.time, 'monotonic', return_value=100) as clock:
            for stamp, expected in [(100, 1), (108, 1), (116, 2), (120, 2), (121, 3)]:
                if stamp == 116:
                    with path.open('ab') as stream:
                        stream.write(event('message', role='assistant', content='已复测') + b'\n')
                clock.return_value = stamp
                reader.next_scan = 0
                reader.snapshot(groups)
                self.drain(reader)
                self.assertEqual(model.call_count, expected)
        self.assertEqual(next(iter(reader.samples.values())).percent, 42)

    def test_late_predictions_do_not_replace_current_or_mark_new_evidence(self):
        for percent in (None, 87):
            with self.subTest(percent=percent):
                self.check_late_prediction(percent)

    def check_late_prediction(self, percent):
        path = self.root / 'record'
        path.write_bytes(event('message', role='user', content='核对页面') + b'\n')
        started, release = threading.Event(), threading.Event()
        def slow(batch):
            started.set()
            release.wait(3)
            return [('验证', percent, '3–5分钟' if percent else '')]
        model = Mock(return_value=[('开发', 41, '1分钟内')])
        reader = observer.Observer(lambda member: path, model)
        groups = [('work', [pane()])]
        key = observer.identity(pane())
        plan = dict(items=[dict(status='in_progress', content='核对页面')])
        with patch('tower_plugins.live_progress.mirror_todo_tail.load', return_value=plan), \
                patch.object(observer.time, 'monotonic', return_value=100) as clock:
            reader.snapshot(groups)
            self.drain(reader)
            original = reader.samples[key]
            model.side_effect = slow
            clock.return_value = 108
            plan['items'][0]['content'] = '验证页面'
            reader.snapshot(groups)
            try:
                self.assertTrue(started.wait(2))
                clock.return_value = 112
                plan['items'][0]['content'] = '核对回归'
                reader.snapshot(groups)
                reader.worker.join(2)
            finally:
                release.set()
                self.drain(reader)
            current = reader.samples[key]
            self.assertEqual((current.percent, current.eta, current.expires), (41, '1分钟内', 225))
            self.assertEqual(current.estimated, original.estimated)
            self.assertNotEqual(current.estimated, current.fingerprint())
            model.side_effect = None
            clock.return_value = 116
            reader.snapshot(groups)
            self.drain(reader)
            self.assertEqual(model.call_count, 3)
            self.assertEqual(model.call_args.args[0][0]['todo']['current'], '核对回归')

    def test_insufficient_evidence_preserves_live_estimate_without_repeating(self):
        path = self.root / 'record'
        model = Mock(side_effect=[[('验证', 82, '1–3分钟')], [('验证', None, '')],
                                  TimeoutError(), [('验证', 88, '1分钟内')]])
        reader = observer.Observer(lambda member: path, model)
        groups = [('work', [pane()])]
        key = observer.identity(pane())
        clock = self.enterContext(patch.object(observer.time, 'monotonic'))

        def scan(now, record=None):
            clock.return_value = now
            if record:
                with path.open('ab') as stream:
                    stream.write(record + b'\n')
            reader.snapshot(groups)
            self.drain(reader)
            return reader.snapshot(groups)[0]

        self.assertEqual(scan(100, event('message', role='user', content='验证页面'))['percent'], 82)
        operation = event('function_call', name='read')
        row = scan(105, operation)
        self.assertEqual((row['percent'], row['eta'], row['assessment']), (82, '1–3分钟', ''))
        current = reader.samples[key]
        self.assertEqual((current.expires, current.assessment, current.estimated), (225, '', current.fingerprint()))
        self.assertEqual(scan(110)['percent'], 82)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(scan(115, operation)['percent'], 82)
        self.assertEqual(model.call_count, 3)
        self.assertEqual(scan(120)['percent'], 88)
        final = event('message', role='assistant', phase='final_answer', content='已答复')
        self.assertIsNone(scan(125, final)['percent'])
        self.assertEqual(model.call_count, 4)

    def test_frozen_elapsed_and_stable_turn(self):
        line = json.dumps(dict(type='user', timestamp='1970-01-01T00:01:40Z',
                               message=dict(role='user', content='核对页面'))).encode()
        path = self.root / 'record'
        path.write_bytes(line + b'\n')
        def model(batch):
            self.assertEqual(batch[0]['elapsed'], 12)
            clock.return_value = 121
            return [('开发', 31, '')]
        reader = observer.Observer(lambda member: path, model)
        with patch.object(observer.time, 'time', return_value=112) as clock:
            reader.snapshot([('work', [pane()])])
            self.drain(reader)
        row = json.loads((self.root / 'observer-metrics.jsonl').read_text())
        self.assertEqual(row['elapsed'], 12)
        turn = observer._signals([line], 0).turn
        self.assertEqual(turn[1], hashlib.sha256(line).hexdigest()[:20])
        self.assertEqual(row['turn'], hashlib.sha256(str(turn).encode()).hexdigest()[:20])
        self.assertEqual(row['turn'], observer._turn_token(reader.samples[observer.identity(pane())], {}))

    def test_prompt_guides_progress_without_fixed_milestones(self):
        from tower_plugins.forecast.observer_estimate import PROMPT
        self.assertNotRegex(PROMPT, r'20|50|85')
        for term in ('开发', '排障', '调研', '文档', '整理', '问答', '固定指令词',
                     '一般不要超过65%', '最终验证验收', '80–95%', '温和递增', '避免单次大跳变'):
            self.assertIn(term, PROMPT)

    def test_continuous_trial_isolated_and_turn_bound(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0', TOWER_LOCAL_ENV=directory+'/tower.env'):
            path = Path(directory, 'record')
            user = event('message', role='user', content='分析')
            path.write_bytes(b'\n'.join([user, event('function_call_output', output='x' * 150000),
                                         event('function_call', name='read')]) + b'\n')
            groups = [('work', [pane(), pane('two')])]
            trial = Path(directory, 'observer-pi.json')
            now = observer.time.time()
            data = dict(anchor=observer.observer_ui.anchor(pane()), until=now+500, at=now,
                        turn=[len(user)+1, None], percent=37, eta='1–3分钟')
            trial.write_text(json.dumps(data))
            model = Mock(return_value=[('验证', 58, '')])
            reader = observer.Observer(lambda member: path, model)
            def current(**updates):
                trial.write_text(json.dumps(dict(data, **updates)))
                return {row['id']:row for row in reader.snapshot(groups)}
            initial = current(turn=None, percent=None)
            self.assertEqual(initial['one']['assessment'], '空心环')
            self.drain(reader)
            rows = current()
            self.assertEqual(model.call_count, 1)
            self.assertEqual((rows['one']['percent'], rows['one']['eta'], rows['two']['percent']), (37, '1–3分钟', 58))
            for change in [dict(turn=[1,None]), dict(at=now-130), dict(percent=100), dict(percent=False), dict(percent=None)]:
                row = current(**change)['one']
                self.assertEqual((row['percent'], row['eta'], row['assessment']), (None, '', '空心环'))
            self.assertEqual(current(percent=0)['one']['percent'], 0)
            self.assertNotEqual(current(until=now-1)['one']['assessment'], '空心环')
            groups[0][1][0]['status'] = '等确认'
            self.assertEqual(current()['one']['percent'], 100)

    def test_identical_idle_handoffs_have_distinct_main_turns(self):
        groups = [('work', [pane(status='空闲', line='you')])]
        record = dict(awaiting='你拍上线', transcript='private', offsets={'private': 100}, _mt=1)
        with patch.object(observer.mirror_priority, 'state_of', return_value=record):
            first = observer.rows(groups, {})[0]
            record['offsets']['child'] = 300
            record['_mt'] = 2
            self.assertEqual(observer.rows(groups, {})[0]['turn'], first['turn'])
            record['offsets']['private'] = 500
            second = observer.rows(groups, {})[0]
        self.assertEqual((first['percent'], second['percent']), (100, 100))
        self.assertNotEqual(first['turn'], second['turn'])
        self.assertNotIn('private', str(second))

    def test_agy_public_progress_errors_and_final(self):
        lines = []

        def append(kind, content, source='MODEL', **fields):
            lines.append(json.dumps(dict(step_index=len(lines), source=source, type=kind, content=content,
                                         created_at='2026-01-01T00:00:00Z', **fields)).encode())

        append('USER_INPUT', '<USER_REQUEST>修复页面</USER_REQUEST>隐藏信息', 'USER_EXPLICIT')
        append('PLANNER_RESPONSE', '正在检查页面。后文', thinking='内部推理', tool_calls=[
            dict(name='run_command', args=dict(CommandLine='pytest')), dict(name='read_file')])
        append('GENERIC', '工具原始输出', status='ERROR')
        append('PLANNER_RESPONSE', 'token=secret', tool_calls=[dict(name='edit_file')])
        facts = observer._signals(lines, 0)
        self.assertEqual((facts.req_text, facts.recent_updates), ('修复页面', ('正在检查页面',)))
        self.assertEqual((facts.labels, facts.ops_total, facts.failures), (['测试', '阅读', '编辑'], 3, 1))
        self.assertEqual(facts.turn[2], 1767225600)
        self.assertFalse(facts.ended)
        append('PLANNER_RESPONSE', '完成\nAWAITING:\n1. 你拍上线')
        final = observer._signals(lines, 0)
        self.assertTrue(final.ended and final.asks_owner)
        append('USER_INPUT', '<USER_REQUEST>token=secret</USER_REQUEST>', 'USER_EXPLICIT')
        fresh = observer._signals(lines, 0)
        self.assertNotEqual(fresh.turn, facts.turn)
        self.assertFalse(fresh.req_text or fresh.ended or fresh.asks_owner or fresh.ops_total)

    def test_agy_empty_and_attachment_only_requests_start_new_turn(self):
        previous = [json.dumps(dict(step_index=0, source='USER_EXPLICIT', type='USER_INPUT', content='开发')),
                    json.dumps(dict(step_index=1, source='MODEL', type='PLANNER_RESPONSE', content='检查',
                                    tool_calls=[dict(name='read_file')]))]
        before = observer._signals(previous, 0)
        self.assertEqual(before.ops_total, 1)
        for fields in [dict(content=''), dict(attachments=['附件']), dict(content='<USER_REQUEST> </USER_REQUEST>')]:
            with self.subTest(fields=fields):
                request = dict(step_index=2, source='USER_EXPLICIT', type='USER_INPUT', **fields)
                after = observer._signals(previous + [json.dumps(request)], 0)
                self.assertIsNotNone(after.turn)
                self.assertNotEqual(after.turn, before.turn)
                self.assertEqual((after.req_text, after.ops_total, after.recent_updates), ('', 0, ()))

    def test_real_scan_does_not_cache_incomplete_new_request(self):
        path = self.root / 'record'
        groups = [('work', [pane()])]
        first = event('message', role='user', content='开发') + b'\n'
        second = event('message', role='user', content='验证')
        key = observer.identity(pane())
        for tail in (second[:20], second, second[:20] + b'\n\n'):
            with self.subTest(tail=tail):
                path.write_bytes(first)
                model = Mock(side_effect=[[('开发', 50, '1分钟内')], [('验证', 72, '')]])
                reader = observer.Observer(lambda member: path, model)
                reader.snapshot(groups)
                self.drain(reader)
                self.assertEqual(reader.snapshot(groups)[0]['percent'], 50)
                with path.open('ab') as stream:
                    stream.write(tail)
                held = None if tail.endswith(b'\n') else 50
                self.assertEqual(reader.snapshot(groups)[0]['percent'], held)
                self.drain(reader)
                self.assertEqual(reader.snapshot(groups)[0]['percent'], held)
                with patch.object(observer.time, 'time', return_value=time.time() + 4):
                    self.assertIsNone(reader.snapshot(groups)[0]['percent'])
                self.drain(reader)
                self.assertFalse(observer._unchanged(reader.samples[key]))
                self.assertEqual(model.call_count, 1)
                with path.open('r+b') as stream:
                    stream.seek(len(first) + len(tail.rstrip(b'\n')))
                    stream.write(second[len(tail.rstrip(b'\n')):] + b'\n')
                reader.snapshot(groups)
                self.drain(reader)
                self.assertEqual(reader.snapshot(groups)[0]['percent'], 72)
                self.assertEqual(model.call_args.args[0][0]['req_text'], '验证')

    def test_slow_scan_rejects_partial_or_invalid_appends(self):
        path = self.root / 'record'
        groups = [('work', [pane()])]
        user = event('message', role='user', content='开发')
        tool = event('function_call', name='apply_patch')
        final = event('message', role='assistant', phase='final_answer', content='完成')
        original = user + b'\n' + tool + b'\n'
        path.write_bytes(original)
        reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', 50, '1分钟内')]))
        reader.snapshot(groups)
        self.drain(reader)
        self.assertEqual(reader.snapshot(groups)[0]['percent'], 50)
        with patch.object(reader, '_scan'):
            for record in (user, final, tool):
                path.write_bytes(original + record[:20])
                self.assertEqual(reader.snapshot(groups)[0]['percent'], 50)
                with path.open('ab') as stream:
                    stream.write(record[20:])
                self.assertEqual(reader.snapshot(groups)[0]['percent'], 50)
                with patch.object(observer.time, 'time', return_value=time.time() + 4):
                    self.assertIsNone(reader.snapshot(groups)[0]['percent'])
                with path.open('ab') as stream:
                    stream.write(b'\n')
                self.assertEqual(reader.snapshot(groups)[0]['percent'], 50 if record == tool else None)
            path.write_bytes(original + b'{bad}\n' + tool + b'\n')
            self.assertIsNone(reader.snapshot(groups)[0]['percent'])

    def test_slow_scan_keeps_curve_when_model_gives_no_percent(self):
        from datetime import datetime, timedelta, timezone
        path = self.root / 'record'
        groups = [('work', [pane()])]
        started = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat().replace('+00:00', 'Z')
        user = json.dumps(dict(type='user', timestamp=started, message=dict(role='user', content='开发'))).encode()
        tool = event('function_call', name='apply_patch')
        path.write_bytes(user + b'\n' + tool + b'\n')
        reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', None, '')]))
        reader.snapshot(groups)
        self.drain(reader)
        shown = reader.snapshot(groups)[0]['percent']
        self.assertIsNotNone(shown)
        with patch.object(reader, '_scan'):
            for change, keep in [(tool, True), (tool, True), (user, False)]:
                with path.open('ab') as stream:
                    stream.write(change + b'\n')
                self.assertEqual(reader.snapshot(groups)[0]['percent'] is not None, keep)

        final = event('message', role='assistant', phase='final_answer', content='完成')
        for bad in (final + b'\n', b'{bad}\n' + tool + b'\n', final[:20] + b'\n', final + b'\n' + tool[:20], b'{bad}\n' + tool[:20]):
            path.write_bytes(user + b'\n' + tool + b'\n')
            reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', None, '')]))
            reader.snapshot(groups)
            self.drain(reader)
            self.assertIsNotNone(reader.snapshot(groups)[0]['percent'])
            with patch.object(reader, '_scan'):
                with path.open('ab') as stream:
                    stream.write(bad)
                self.assertIsNone(reader.snapshot(groups)[0]['percent'])

        path.write_bytes(user + b'\n' + tool + b'\n')
        reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', None, '')]))
        reader.snapshot(groups)
        self.drain(reader)
        shown = reader.snapshot(groups)[0]['percent']
        with patch.object(reader, '_scan'):
            with path.open('ab') as stream:
                stream.write(tool[:20])
            self.assertGreaterEqual(reader.snapshot(groups)[0]['percent'], shown)
            with patch.object(observer.time, 'time', return_value=time.time() + 4):
                self.assertIsNone(reader.snapshot(groups)[0]['percent'])

    def test_real_scan_drops_estimate_on_bad_line_before_tool(self):
        path = self.root / 'record'
        groups = [('work', [pane()])]
        user = event('message', role='user', content='开发')
        tool = event('function_call', name='apply_patch')
        original = user + b'\n' + tool + b'\n'
        path.write_bytes(original)
        reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', 50, '1分钟内')]))
        reader.snapshot(groups)
        self.drain(reader)
        self.assertEqual(reader.snapshot(groups)[0]['percent'], 50)
        path.write_bytes(original + b'{bad}\n' + tool + b'\n')
        reader.snapshot(groups)
        self.drain(reader)
        row = reader.snapshot(groups)[0]
        self.assertEqual((row['percent'], row['eta']), (None, ''))
        self.assertEqual(reader.samples[observer.identity(pane())].ops_total, 2)
        self.assertEqual(reader.model.call_count, 1)

    def test_slow_scan_retains_only_live_same_turn(self):
        path = self.root / 'record'
        groups = [('work', [pane()])]
        user = event('message', role='user', content='开发')
        tool = event('function_call', name='apply_patch')
        path.write_bytes(user + b'\n' + tool + b'\n')
        reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', 50, '1分钟内')]))
        reader.snapshot(groups)
        self.drain(reader)
        with patch.object(reader, '_scan'):
            for change, expected in [(tool, 50), (tool, 50), (user, None)]:
                with path.open('ab') as stream:
                    stream.write(b'\n' + change + b'\n')
                self.assertEqual(reader.snapshot(groups)[0]['percent'], expected)

    def test_poll_clears_after_three_consecutive_failures(self):
        self.assertEqual(self.poll_values('[good,false,false,good,false,false,false]'), [50] * 6 + [None])

    def test_poll_validates_entire_response_before_replacing_cache(self):
        values = self.poll_values('[good,{},[null],good,[{anchor:"one",percent:1},null],[42],[[]]]')
        self.assertEqual(values, [50] * 6 + [None])

    def test_poll_rejects_invalid_anchor_and_eta_before_render(self):
        values = self.poll_values('[good,[{}],[{anchor:""}],good,[{anchor:1}],[{anchor:"one",eta:5}],[{}]]')
        self.assertEqual(values, [50] * 6 + [None])

    def test_visible_poll_interval(self):
        self.assertEqual(self.run_observer('''
(async()=>{
  response=good;await poll();document.hidden=true;await poll();
  console.log(JSON.stringify(intervals));
})();
'''), [2500])

    def test_sidebar_only_shows_active_integer_progress(self):
        self.assertEqual(self.run_observer('''
const dot={dataset:{},'aria-label':'在跑',style:{setProperty(key,value){this[key]=value},removeProperty(key){delete this[key]}},
  getAttribute(key){return this[key]??null},setAttribute(key,value){this[key]=value},removeAttribute(key){delete this[key]}};
const link={dataset:{pid:'one'},style:{setProperty(key,value){this[key]=value},removeProperty(key){delete this[key]}},querySelector:key=>key.includes('.dot')?dot:null};
document.querySelector=key=>key==='#sidelist'?{querySelectorAll:()=>[link]}:null;
const values=[];
for(const [state,percent] of [['推进中',0],['后台运行',99],['空闲',50],['推进中',42],
    ['推进中',null],['待你指示',100],['推进中',-1],['推进中',1.5],['推进中','5'],['推进中',100]]){
  render([{id:'one',anchor:'new',state,percent,eta:'1分钟内'}],0,++pollId);
  const fill=link.style['--obs-bar'];
  if(('obsFill' in dot.dataset)!==!!fill)throw Error('stale fill');
  if(('obsBar' in link.dataset)!==!!fill||link.style['--obs-bar']!==fill)throw Error('stale bar');
  if(fill){
    if(dot.title!=='本轮预计1分钟内需要你介入，'+fill||dot['aria-label']!=='在跑，'+dot.title)throw Error('missing hint');
  }else if('title' in dot||dot['aria-label']!=='在跑')throw Error('stale hint');
  values.push(fill);
}
console.log(JSON.stringify(values));
'''), ['0%', '99%', None, '42%'] + [None] * 6)

    def run_composer(self, actions):
        return self.run_observer('''
(async()=>{
let now=0,send,box;
Date.now=()=>now;
const main={dataset:{pid:'one'},contains:()=>true,querySelector:()=>form};
const form={dataset:{observer:'stale'},querySelector:()=>null,insertBefore(node){box=node}};
document.getElementById=id=>id==='main'?main:null;
document.querySelector=key=>key==='#main'?main:key.includes('#say')?form:key.includes('.obs-estimate')?box:null;
document.createElement=()=>({querySelector:()=>null,replaceChildren(node){this.ring=node},
  remove(){box=null},style:{setProperty(){}},setAttribute(){}});
globalThis.MutationObserver=class{constructor(callback){send=callback}observe(){}};
listeners.DOMContentLoaded();
const values=[];
function update(anchor,percent,started=epoch){
  render([{id:'one',anchor,turn:'same',state:'推进中',percent}],started,++pollId);
  values.push(box?.ring.textContent);
}
update('new',40);
''' + actions + '''
console.log(JSON.stringify(values));
})();
''')

    def test_new_form_rejects_cached_and_inflight_pid_fallback(self):
        self.assertEqual(self.run_composer('''
response=[{id:'one',anchor:'new',state:'推进中',percent:41}];
const inflight=poll();
form.dataset.observer='replacement';send([{target:main}]);
values.push(box?.ring.textContent);
await inflight;values.push(box?.ring.textContent);
response=false;await poll();syncComposer();values.push(box?.ring.textContent);
response=[{id:'one',anchor:'updated',state:'推进中',percent:7}];
await poll();values.push(box?.ring.textContent);
form.dataset.observer='updated';send([{target:main}]);values.push(box?.ring.textContent);
'''), ['40%', None, None, None, '7%', '7%'])

    def test_changed_anchor_and_same_turn_send_timeout(self):
        self.assertEqual(self.run_composer('''
const interrupt=()=>send([{target:{id:'chat'},addedNodes:[{matches:()=>true}]}]);
interrupt();values.push(box?.ring.textContent);now=5000;interrupt();
now=12000;update('newer',50);now=15001;update('newer',55,0);update('newer',60);
'''), ['40%', None, None, None, '60%'])

    def run_observer(self, run):
        script = observer.observer_ui.HTML.split('<script>')[1].split('</script>')[0]
        harness = '''
const listeners={},document={addEventListener(key,fn){listeners[key]=fn},querySelector(){return null}};
const intervals=[],setTimeout=(callback,delay)=>{if(callback.name==='poll')intervals.push(delay);return 0};
const good=[{anchor:'one',percent:50}];
let response;
const fetch=async()=>({ok:response!==false,json:async()=>response});
'''
        script = script.replace('\npoll();', run)
        return json.loads(subprocess.check_output(['node', '-e', harness + script]))

    def poll_values(self, responses):
        run = '''
(async()=>{
  const values=[];
  for(response of RESPONSES){
    await poll();values.push(bySession.get('one')?.percent);
  }
  console.log(JSON.stringify(values));
})();
'''
        return self.run_observer(run.replace('RESPONSES', responses))

    def test_first_snapshot_rejects_changed_turn_before_scan(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            path = Path(directory, 'record')
            groups = [('work', [pane()])]
            user = event('message', role='user', content='开发')
            path.write_bytes(user + b'\n' + event('function_call', name='apply_patch') + b'\n')
            reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', 50, '1分钟内')]))
            reader.snapshot(groups)
            self.drain(reader)
            for expected, change in [(50, event('message', role='assistant', phase='final_answer', content='AWAITING: 你拍上线')), (100, user)]:
                self.assertEqual(reader.snapshot(groups)[0]['percent'], expected)
                path.write_bytes(path.read_bytes() + change + b'\n')
                with patch.object(reader, '_scan'):
                    row = reader.snapshot(groups)[0]
                self.assertEqual((row['percent'], row['eta']), (None, ''))
                self.drain(reader)
                reader.snapshot(groups)
                self.drain(reader)

    def test_claude_final_with_background_and_tool_continuation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'record')
            member = dict(pane(status='空闲', own_bg=True), agent='claude')
            groups = [('work', [member])]
            def reply(content, stop=None):
                return json.dumps(dict(type='assistant', message=dict(role='assistant', content=content, stop_reason=stop))).encode()
            tool = reply([dict(type='tool_use', name='Read')], 'tool_use')
            for text, stop, expected in [('无', 'end_turn', None), ('你拍上线', None, 100), ('客户回复', 'end_turn', None)]:
                final = reply([dict(type='text', text='答复\nAWAITING: '+text)], stop)
                path.write_bytes(b'\n'.join([tool, final]) + b'\n')
                reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', 50, '')]))
                reader.snapshot(groups)
                self.drain(reader)
                row = reader.snapshot(groups)[0]
                self.assertEqual((row['percent'], row['assessment']), (expected, ''))
                reader.model.assert_not_called()
            self.assertFalse(observer._signals([reply([dict(type='text', text='下一步')]), tool], 0)[-2])

    def test_final_owner_request_overrides_lingering_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'record')
            model = Mock()
            reader = observer.Observer(lambda member: path, model)
            groups = [('work', [pane(status='空闲', own_bg=True)])]
            for text, expected in [('你拍上线', 100), ('客户回复', None), ('无', None)]:
                final = event('message', role='assistant', phase='final_answer',
                              content=[dict(type='output_text', text='答复\nAWAITING: '+text)])
                path.write_bytes(final + b'\n' + json.dumps(dict(type='event_msg', payload=dict(type='task_complete'))).encode() + b'\n')
                reader.next_scan = 0
                reader.snapshot(groups)
                self.drain(reader)
                self.assertEqual(reader.snapshot(groups)[0]['percent'], expected)
            model.assert_not_called()

    def test_only_confirmed_owner_wait_gets_full_ring(self):
        groups = [('work', [pane('prompt','等确认'), pane('ask','空闲',line='you'),
                            pane('peer','空闲',line='you'), pane('done','空闲',line='you'), pane('run')])]
        def record(sid):
            return {'awaiting': {'session-ask':'你拍上线', 'session-peer':'客户回复'}.get(sid, '无')}
        with patch.object(observer.mirror_priority, 'state_of', side_effect=record):
            rows = observer.rows(groups, {})
        self.assertEqual({row['id']:row['percent'] for row in rows},
                         dict(prompt=100, ask=100, peer=None, done=None, run=None))

    def test_time_range_is_allowlisted_and_never_authorizes_intervention(self):
        for percent, eta, expected in [(85,'1–3分钟','1–3分钟'),(100,'1–3分钟',''),(85,'立即批准','')]:
            gateway = Mock(return_value=(json.dumps({'0':dict(stage='验证', percent=percent, eta=eta, confidence='高')}), {}, 1))
            result = observer.classify([{'ops':['测试']}], gateway)[0]
            self.assertEqual(result, ('验证', percent if percent < 100 else None, expected))
            self.assertIn('用户介入',gateway.call_args.args[0][0]['content'])

    def test_terminal_turn_beats_active_pane_and_late_result(self):
        def lifecycle(kind):
            return json.dumps(dict(type='event_msg', payload=dict(type=kind))).encode()
        user = event('message', role='user', content='修复')
        edit = event('function_call', name='apply_patch')
        final = event('message', role='assistant', phase='final_answer', content='已答复')
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            path = Path(directory, 'record')
            member = pane()
            groups = [('work', [member])]
            for ending in [final, lifecycle('task_complete'), lifecycle('turn_aborted')]:
                reader = observer.Observer(lambda member: path, Mock(return_value=[('开发', 50, '')]))
                def scan(records):
                    path.write_bytes(b'\n'.join(records) + b'\n')
                    reader.next_scan = 0
                    reader.snapshot(groups)
                    self.drain(reader)
                    return reader.snapshot(groups)[0]
                self.assertEqual(scan([user, edit])['percent'], 50)
                original = reader.samples[observer.identity(member)]
                row = scan([user, edit, ending])
                self.assertEqual((row['percent'], row['assessment']), (None, ''))
                key = observer.identity(member)
                reader.pending[key] = threading.current_thread()
                reader._estimate(key, original, reader.active[key])
                self.assertIsNone(reader.snapshot(groups)[0]['percent'])
                reader.last.clear()
                self.assertEqual(scan([user, edit, ending, lifecycle('task_started'), user, edit])['percent'], 50)

    def test_refresh_expired_and_discard_result_during_append(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            path = Path(directory, 'record')
            path.write_bytes(event('message', role='user', content='开发') + b'\n' + event('function_call', name='apply_patch') + b'\n')
            groups = [('work', [pane()])]
            key = observer.identity(pane())
            release = threading.Event()
            def model(batch):
                release.wait(3)
                return [('开发', 32, '')]
            reader = observer.Observer(lambda member: path, Mock(side_effect=model))
            reader.snapshot(groups)
            reader.worker.join(2)
            path.write_bytes(path.read_bytes() + event('function_call', name='apply_patch') + b'\n')
            read = reader._read
            def interleaved(*args):
                sample = read(*args)
                worker = reader.pending[key]
                release.set()
                worker.join(2)
                return sample
            with patch.object(reader, '_read', interleaved):
                reader.next_scan = 0
                reader.snapshot(groups)
                self.drain(reader)
            self.assertEqual((reader.samples[key].percent, reader.samples[key].assessment), (None, '评估中'))
            for _ in range(2):
                reader.samples[key] = observer.replace(reader.samples[key], expires=1)
                reader.last.clear()
                reader.next_scan = 0
                reader.snapshot(groups)
                self.drain(reader)
                self.assertEqual(reader.snapshot(groups)[0]['percent'], 32)

    def test_bounded_calls_retry_and_refresh(self):
        release = threading.Event()
        def wait(batch):
            release.wait(3)
            return [('开发', 35, '')]
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            path = Path(directory, 'record')
            path.write_bytes(event('function_call', name='apply_patch') + b'\n')
            reader = observer.Observer(lambda member: path, Mock(side_effect=wait))
            groups = [('work', [pane(str(index)) for index in range(13)])]
            reader.snapshot(groups)
            reader.worker.join(2)
            try:
                self.assertEqual(len(reader.pending), 12)
            finally:
                release.set()
                self.drain(reader)
            for expected in (13, 13, 26):
                if expected == 26:
                    path.write_bytes(path.read_bytes() + event('function_call', name='apply_patch') + b'\n')
                reader.last.clear()
                for _ in range(2):
                    reader.next_scan = 0
                    reader.snapshot(groups)
                    self.drain(reader)
                self.assertEqual(reader.model.call_count, expected)

    def drain(self, reader):
        reader.worker.join(2)
        with reader.lock:
            pending = list(reader.pending.values())
        for worker in pending:
            worker.join(2)

    def test_independent_calls_without_plan(self):
        slow, fast, release = threading.Event(), threading.Event(), threading.Event()
        def model(batch):
            if batch[0]['ops'] == ['编辑']:
                slow.set()
                release.wait(3)
            else:
                fast.set()
            return [('开发', 65, '')]
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            for key, name in [('one','apply_patch'), ('two','exec_command')]:
                Path(directory, key).write_bytes(b'\n'.join([
                    event('message', role='user', content=[dict(type='input_text', text='修复私密问题')]),
                    event('message', role='assistant', content='开发私密代码'),
                    event('function_call', name=name, arguments={'cmd':'pytest'})]) + b'\n')
            reader = observer.Observer(lambda member: Path(directory, member['id']), Mock(side_effect=model))
            groups = [('work', [pane(), pane('two')])]
            try:
                self.assertEqual(reader.snapshot(groups)[0]['assessment'], '评估中')
                self.assertTrue(slow.wait(1) and fast.wait(1))
                reader.snapshot([])
                reader.next_scan = 0
                reader.snapshot(groups)
            finally:
                release.set()
                self.drain(reader)
            self.assertEqual(reader.model.call_count, 2)
            for call in reader.model.call_args_list:
                self.assertEqual(len(call.args[0]), 1)
                evidence = call.args[0][0]
                self.assertEqual(evidence['request'], '开发')
                self.assertEqual(evidence['updates'], ['开发'])
                self.assertNotIn('steps', evidence)
                self.assertNotIn('target', evidence)
                self.assertNotIn('私密', str(evidence))
                gateway = Mock(return_value=('{"0":{"stage":"开发","percent":65,"confidence":"高"}}', {}, 1))
                self.assertEqual(observer.classify([evidence], gateway), [('开发', 65, '')])
            self.assertIsNone(reader.snapshot(groups)[0]['percent'])

    def test_long_command_completion_resets_error_streak(self):
        header = 'Chunk ID: abcd\nWall time: 1 seconds\nProcess '
        call = event('function_call', call_id='run', name='exec_command', arguments={'cmd': 'pytest'})
        fail = event('function_call_output', call_id='run', output=header + 'exited with code 1\n')
        pending = event('function_call_output', call_id='run', output=header + 'running with session ID 234\n')
        poll = event('function_call', call_id='poll', name='write_stdin', arguments='{"session_id":234}')
        ok = event('function_call_output', call_id='poll', output=header + 'exited with code 0\n')
        prefix = [call, fail] * 2 + [call, pending]
        self.assertFalse(observer.signals(prefix + [poll, ok, call, fail])[1])
        unrelated = event('function_call', call_id='poll', name='write_stdin', arguments='{"session_id":567}')
        self.assertTrue(observer.signals(prefix + [unrelated, ok, call, fail])[1])

    def test_local_context_is_not_a_model_input(self):
        plan = {'items': [{'content': '已读', 'status': 'completed'},
                          {'content': '验证手机页面', 'status': 'in_progress', 'activeForm': ''}]}
        with patch('tower_plugins.live_progress.mirror_todo_tail.load', return_value=plan):
            self.assertEqual(observer.context(pane(), '推进中'), ('推进中', '清单 1/2 · 验证手机页面'))
        with patch.object(observer.mirror_priority, 'state_of', return_value={'awaiting': '客户回复'}):
            self.assertEqual(observer.context(pane(), '待你指示'), ('等别人', '客户回复'))
            self.assertEqual(observer.context(pane(), '等你点选'), ('等你点选', '权限或选项待确认'))

    def test_stopped_error_not_reported_as_waiting(self):
        with patch.object(observer.mirror_priority, 'state_of', return_value={'last_line': 'API Error: private'}):
            self.assertEqual(observer.context(pane(), '待你指示'), ('建议关注', '接口报错'))

    def test_individual_facts_not_inherited_line(self):
        groups = [('work', [pane(line='old'), pane('two', '等确认', line='old'),
                            pane('three', '空闲', line='you'), pane('four', '空闲', own_bg=True)])]
        original = copy.deepcopy(groups)
        rows = observer.rows(groups, {})
        self.assertEqual(rows[0]['id'], 'two')
        self.assertEqual({row['id']: row['state'] for row in rows},
                         {'one': '推进中', 'two': '等你点选', 'three': '本轮已停', 'four': '后台运行'})
        self.assertEqual(groups, original)
        self.assertNotIn('session-one', str(rows))

    def test_only_explicit_questions_count(self):
        groups = [('work', [pane(str(index), '空闲', line='you') for index in range(22)])]
        with patch.object(observer.mirror_priority, 'state_of', return_value=None):
            self.assertEqual([row['state'] for row in observer.rows(groups, {})], ['本轮已停'] * 22)
        with patch.object(observer.mirror_priority, 'state_of', return_value={'awaiting_items': ['你拍是否合并']}):
            self.assertEqual(observer.rows(groups, {})[0]['state'], '待你指示')

    def test_excludes_steward(self):
        groups = [('personal', [pane(hub='aside')])]
        reader = observer.Observer(Mock(), Mock())
        self.assertEqual(reader.snapshot(groups), [])
        self.assertIsNone(reader.worker)

    def test_private_operation_vocabulary_and_recovery(self):
        call = event('function_call', call_id='test', name='exec_command', arguments=json.dumps({'cmd': 'pytest private-data'}))
        header = 'Chunk ID: abcd\nWall time: 1 seconds\nProcess exited with code '
        failed = event('function_call_output', call_id='test', output=header + '1\nOutput:\nprivate-data')
        lines = [call, failed] * 3
        labels, warning = observer.signals(lines)
        self.assertEqual(labels, ['测试'] * 3)
        self.assertTrue(warning)
        ok = event('function_call_output', call_id='test', output=header + '0\nOutput:\nProcess exited with code 1')
        self.assertFalse(observer.signals(lines + [call, ok])[1])
        self.assertFalse(observer.signals([call, event('function_call_output', call_id='test', output='Output:\nProcess exited with code 1')] * 3)[1])
        search = event('function_call', call_id='test', name='exec_command', arguments={'cmd': 'rg missing'})
        self.assertFalse(observer.signals([search, failed] * 3)[1])
        self.assertFalse(observer.signals([failed] * 3)[1])
        self.assertFalse(observer.signals(lines + [event('message', role='user', content=[])])[1])

    def test_only_enum_and_no_raw_inputs(self):
        data = [{'steps': ['开发:完成', '测试:进行'], 'ops': ['测试']}]
        gateway = Mock(return_value=('{"0":{"stage":"等你点选","percent":50,"confidence":"高"}}', {}, 1))
        self.assertEqual(observer.classify(data, gateway), [('', None, '')])
        for value in [True, -1, 100, 101, '85', 55.5, None, 0, 86]:
            gateway.return_value = (json.dumps({'0':dict(stage='验证', percent=value, confidence='高')}), {}, 1)
            expected = value if type(value) is int and 0 <= value < 100 else None
            self.assertEqual(observer.classify(data, gateway), [('验证', expected, '')])
        self.assertEqual(observer.classify([{'steps':[], 'ops':['测试']}], gateway), [('验证', 86, '')])
        gateway.return_value = ('{"0":{"stage":"验证","percent":85,"confidence":"低"}}', {}, 1)
        self.assertEqual(observer.classify(data, gateway), [('验证', 85, '')])
        self.assertNotIn('私密项目', str(gateway.call_args))
        self.assertEqual(observer.classify(data, Mock(side_effect=TimeoutError)), [])
        gateway.return_value = (json.dumps({'0':dict(stage='问答', percent=70, confidence='低')}), {}, 1)
        self.assertEqual(observer.classify(data, gateway), [('', None, '')])

    def test_expired_estimate_is_not_displayed(self):
        member = pane()
        sample = observer.Sample((), ('测试',), '', percent=85, expires=125)
        with patch.object(observer.time, 'monotonic', return_value=125):
            result = observer.rows([('work', [member])], {observer.identity(member): sample})
        self.assertIsNone(result[0]['percent'])

    def test_new_turn_drops_estimate_even_with_identical_message_and_plan(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            path = Path(directory) / 'record'
            user = event('message', role='user', content=[])
            edit = event('function_call', name='apply_patch')
            for new_turn in ([user], [user, edit]):
                reader = observer.Observer(lambda member: path, Mock(side_effect=[[('验证', 85, '1–3分钟')], [('开发', 20, '')]]))
                groups = [('work', [pane()])]
                for records, expected in [([user, edit], 85), ([user, edit, edit], 85),
                                          ([user, edit, edit, *new_turn], 20 if len(new_turn)>1 else None)]:
                    path.write_bytes(b'\n'.join(records) + b'\n')
                    reader.next_scan = 0
                    reader.snapshot(groups)
                    self.drain(reader)
                    self.assertEqual(reader.snapshot(groups)[0]['percent'], expected)
                self.assertEqual(reader.model.call_count, len(new_turn))
                self.assertEqual(reader.snapshot(groups)[0]['eta'], '')

    def test_plan_changes_do_not_drive_turn_prediction(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'), \
                patch('tower_plugins.live_progress.mirror_todo_tail.load', return_value=None), \
                patch('tower_plugins.task_list.mirror_goal_card._read') as read:
            path = Path(directory) / 'record'
            path.write_bytes(event('function_call', name='apply_patch') + b'\n')
            goals = [{'title':'开发私密项目', 'done_at':'today'}, {'title':'测试私密项目', 'doing':True}]
            read.return_value = {'main':'开发私密项目', 'goals':goals}
            model = Mock(side_effect=[[('验证', 85, '')], [('开发', 55, '')], []])
            reader = observer.Observer(lambda member: path, model)
            groups = [('work', [pane()])]
            for expected in [85, 85, 85]:
                reader.next_scan = 0
                reader.last.clear()
                reader.snapshot(groups)
                self.drain(reader)
                self.assertEqual(reader.snapshot(groups)[0]['percent'], expected)
                self.assertNotIn('私密', str(model.call_args))
                goals.append({'title':'修复私密问题', 'doing':True})
            self.assertEqual(model.call_count, 1)
            read.assert_not_called()

    def test_async_single_flight_and_discard_reused_pane(self):
        started, release = threading.Event(), threading.Event()
        def slow(labels):
            started.set()
            release.wait(3)
            return [('验证', 80, '')]
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            path = Path(directory) / 'record'
            path.write_bytes(event('function_call', name='apply_patch') + b'\n')
            reader = observer.Observer(lambda member: path, slow)
            groups = [('work', [pane()])]
            reader.snapshot(groups)
            self.assertTrue(started.wait(2))
            try:
                self.assertEqual(reader.snapshot(groups)[0]['state'], '推进中')
                groups[0][1][0].update(sid='new', status='空闲')
                self.assertEqual(reader.snapshot(groups)[0]['detail'], '')
            finally:
                release.set()
                self.drain(reader)
            self.assertEqual(reader.snapshot(groups)[0]['detail'], '')

    def test_per_session_budget_across_restart_and_redaction(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='0'):
            path = Path(directory) / 'record'
            path.write_bytes(event('function_call', name='exec_command', arguments={'cmd': 'pytest private-data'}) + b'\n')
            model = Mock(return_value=[('验证', None, '')])
            reader = observer.Observer(lambda member: path, model)
            groups = [('work', [pane(), pane('two')])]
            reader.snapshot(groups)
            self.drain(reader)
            reader.snapshot([])
            reader.next_scan = 0
            reader.snapshot(groups)
            reader.worker.join(2)
            self.assertEqual(model.call_count, 2)
            self.assertEqual([call.args[0][0]['ops'] for call in model.call_args_list], [['测试'], ['测试']])
            self.assertNotIn('private-data', str(model.call_args))

    def test_queued_member_disappears_before_read(self):
        started, release = threading.Event(), threading.Event()
        def locate(member):
            started.set()
            release.wait(3)
        lookup = Mock(side_effect=locate)
        reader = observer.Observer(lookup, Mock())
        reader.snapshot([('work', [pane(), pane('two')])])
        self.assertTrue(started.wait(2))
        reader.snapshot([])
        release.set()
        reader.worker.join(2)
        self.assertEqual(lookup.call_count, 1)

    def test_preview_and_unchanged_version(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TOWER_PREVIEW='1'):
            path = Path(directory) / 'record'
            path.write_bytes(event('function_call', name='apply_patch') + b'\n')
            model = Mock(return_value='开发')
            reader = observer.Observer(lambda member: path, model)
            groups = [('work', [pane()])]
            reader.snapshot(groups)
            reader.worker.join(2)
            self.assertIn('编辑', reader.snapshot(groups)[0]['detail'])
            reader.worker.join(2)
            model.assert_not_called()

    def test_estimate_off_by_default(self):
        """估时占了 DeepSeek 请求的大头：默认一条都不发、圆环显示空心；tower.env 写 on 才发，改了不用重启。"""
        settings = self.root / 'tower.env'
        del os.environ['TOWER_SESSION_ESTIMATE']
        groups, key = [('work', [pane()])], observer.identity(pane())
        waiting = observer.Sample((1, 1, 1), ('read',), '')
        def shown(assessment):
            return observer.rows(groups, {key: observer.replace(waiting, assessment=assessment)}, {key})[0]['assessment']
        with patch.object(observer, 'classify', return_value=[('开发', 51, '1分钟内')]) as ask:
            for text in ('', 'TOWER_SESSION_ESTIMATE=\n', 'TOWER_SESSION_ESTIMATE=off\n'):
                settings.write_text(text)
                self.assertEqual(observer.SERVICE.model([dict(req_text='写报告')]), [])
                self.assertEqual([shown('评估中'), shown('暂不可用'), shown('依据不足')], ['空心环', '空心环', '依据不足'])
            ask.assert_not_called()
            settings.write_text('TOWER_SESSION_ESTIMATE=on\n')
            self.assertEqual(observer.SERVICE.model([dict(req_text='写报告')])[0][1], 51)
            self.assertEqual(shown('评估中'), '评估中')
            ask.assert_called_once()

    def test_owner_only_mount_and_route(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        from tower_app.features.web.core import mirror_route_table
        self.assertEqual(mirror_route_table.GET_EXACT['/observer/m'], '_g_plugin')
        with patch.object(mirror_sessions, 'sessions', return_value=None):
            page = mirror_sessions.page()
            self.assertNotIn('id="observer"', page)
            self.assertIn('/observer/m', page)
            self.assertIn('obs-ring', page)
            for page in (mirror_sessions.page(guest=True), mirror_sessions.page(embed=True)):
                self.assertNotIn('/observer/m', page)
