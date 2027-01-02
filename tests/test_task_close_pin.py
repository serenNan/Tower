"""真实 pin-refresh/shell 链，只用临时 HOME 和假 curl，绝不联网。"""
import contextlib
import fcntl
import io
import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.task_close_fixture import CloseFixture
from tower_app import tasks
from tower_plugins.hub.ledger.task_close_protocol import SCRIPTS, checker

FAKE_CURL = '''
import json, os, sys, time
from pathlib import Path
root=Path(os.environ['FAKE_TG_ROOT'])
method=next(a.rsplit('/',1)[-1] for a in sys.argv if a.startswith('https://api.telegram.org/'))
message=next((a.split('=',1)[1] for a in sys.argv if a.startswith('message_id=')),None)
with (root/'calls').open('a') as f: f.write(json.dumps(dict(method=method,message=message))+'\\n')
if method=='sendMessage':
    n=1
    while True:
        try:
            fd=os.open(root/f'sent-{n}',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
            break
        except FileExistsError: n+=1
    if n==1:
        deadline=time.monotonic()+8
        while not (root/'release').exists():
            if time.monotonic()>deadline: sys.exit('test release timeout')
            time.sleep(.02)
    result=dict(message_id=n,chat=dict(id=123))
elif method in ('pinChatMessage','unpinChatMessage','deleteMessage'): result=True
else: sys.exit('unexpected fake API '+method)
print(json.dumps(dict(ok=True,result=result)))
'''


class PinRaceTests(CloseFixture, unittest.TestCase):
    def test_old_pin_serializes_without_deadlock_or_orphan(self):
        check=checker()
        home=self.root/'home'
        config=home/'.claude/channels/telegram/.env'
        config.parent.mkdir(parents=True)
        config.write_text('TELEGRAM_BOT_TOKEN=fake-token\nTELEGRAM_CHAT_ID=123\n')
        curl=self.root/'fake-curl'
        curl.write_text('#!'+sys.executable+'\n'+FAKE_CURL)
        curl.chmod(0o700)
        env=dict(os.environ,**(self.env|dict(HOME=str(home),TOWER_TG_ENV=str(config),
                 TOWER_TG_CHAT='123',CURL=str(curl),FAKE_TG_ROOT=str(self.root),
                 TG_BOARD_STATE=str(self.data_root/'.local/tg-board.json'),
                 TOWER_PIN_LOCK=str(self.root/'pin-refresh.lock'),
                 TOWER_PIN_CMD="printf '%s' 'old board' | /bin/sh "+shlex.quote(str(SCRIPTS/'tg_board.sh')))))
        old=subprocess.Popen([sys.executable,'-B',str(Path(tasks.__file__).resolve()),'pin-refresh'],
                             env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+5
            while not (self.root/'sent-1').exists():
                if old.poll() is not None:self.fail(str(old.communicate()))
                if time.monotonic()>deadline:self.fail('旧 pin 未进入 sendMessage')
                time.sleep(.02)
            with mock.patch.dict(os.environ,env),mock.patch.object(check.git,'verify',return_value='已核'), \
                 mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
                started=time.monotonic()
                stream=io.StringIO()
                with contextlib.redirect_stdout(stream): code=tasks.main(self.argv())
                elapsed=time.monotonic()-started
                result=json.loads(stream.getvalue())
                first_calls=(pane.call_count,)
        finally:
            (self.root/'release').touch()
            try: out,err=old.communicate(timeout=12)
            except subprocess.TimeoutExpired:
                old.kill();out,err=old.communicate()
                self.fail('旧 pin 退出超时：'+out+err)
        evidence=dict(sent=len(list(self.root.glob('sent-*'))),
                      calls=[json.loads(s) for s in (self.root/'calls').read_text().splitlines()],
                      state=json.loads((self.data_root/'.local/tg-board.json').read_text()))
        self.assertEqual(old.returncode,0,out+err)
        self.assertEqual(code,4,str(evidence))
        self.assertLess(elapsed,2,'新 flow 不得持 tasks 阻塞等 pin')
        self.assertEqual(result['pending'],['tasks','herdr'])
        self.assertEqual(first_calls,(0,))
        self.assertEqual(evidence['sent'],1)
        self.assertEqual(evidence['state']['message_id'],1)
        with mock.patch.dict(os.environ,env),mock.patch.object(check.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream): code=tasks.main(self.argv())
            self.assertEqual(code,0,stream.getvalue())
            pane.assert_called_once()
        calls=[json.loads(s) for s in (self.root/'calls').read_text().splitlines()]
        pinned=set()
        for call in calls:
            if call['method']=='pinChatMessage':pinned.add(int(call['message']))
            elif call['method'] in ('unpinChatMessage','deleteMessage'):pinned.discard(int(call['message']))
        self.assertEqual(pinned,{2})
        self.assertEqual([c['method'] for c in calls].count('unpinChatMessage'),1)
        self.assertEqual([c['method'] for c in calls].count('deleteMessage'),1)
        self.assertEqual(json.loads((self.data_root/'.local/tg-board.json').read_text())['message_id'],2)
        self.assertEqual(json.loads(self.ledger.read_text())['tasks'][0]['close_line']['done'][-1],'herdr')


class LockReleasedTests(CloseFixture, unittest.TestCase):
    def ledger_lock_free(self):
        with open(str(self.ledger)+'.lock','a+') as handle:
            try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return False
            fcntl.flock(handle,fcntl.LOCK_UN)
            return True

    def test_topic_delete_and_pin_run_after_ledger_lock_released(self):
        check=checker()
        data=json.loads(self.ledger.read_text());data['tasks'][0]['topic']=123
        self.ledger.write_text(json.dumps(data))
        seen=[]
        real_run=subprocess.run
        def topic(thread):
            seen.append(('topic',self.ledger_lock_free()));return True
        def run(cmd,*args,**kwargs):
            if not str(cmd[-1]).endswith('tg_board.sh'):return real_run(cmd,*args,**kwargs)
            seen.append(('pin',self.ledger_lock_free()))
            return subprocess.CompletedProcess(cmd,0,'','')
        env=self.env|dict(TOWER_PIN_CMD='x')
        with mock.patch.dict(os.environ,env),mock.patch.object(check.git,'verify',return_value='已核'), \
             mock.patch.object(tasks,'_delete_topic',side_effect=topic), \
             mock.patch.object(tasks,'tg_chat',return_value='123'), \
             mock.patch('tower_plugins.hub.ledger.task_close_flow.subprocess.run',side_effect=run), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream):code=tasks.main(self.argv())
            self.assertEqual(code,0,stream.getvalue())
        self.assertEqual(seen,[('topic',True),('pin',True)])
        saved=json.loads(self.ledger.read_text())['tasks'][0]
        self.assertEqual((saved['state'],saved['topic']),('closed',''))
        self.assertEqual(saved['close_line']['done'],['公司','Markdown','tasks','herdr'])
        pane.assert_called_once()

    def test_pin_failure_keeps_closed_and_reports_pending(self):
        check=checker()
        env=self.env|dict(TOWER_PIN_CMD='x')
        def run(cmd,*args,**kwargs):
            return subprocess.CompletedProcess(cmd,1,'','boom')
        with mock.patch.dict(os.environ,env),mock.patch.object(check.git,'verify',return_value='已核'), \
             mock.patch.object(tasks,'tg_chat',return_value='123'), \
             mock.patch('tower_plugins.hub.ledger.task_close_flow.subprocess.run',side_effect=run), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream):code=tasks.main(self.argv())
        result=json.loads(stream.getvalue())
        self.assertEqual((code,result['pending']),(4,['tasks','herdr']))
        pane.assert_not_called()
        saved=json.loads(self.ledger.read_text())['tasks'][0]
        self.assertEqual(saved['state'],'closed')
        self.assertTrue(saved['close_line']['closed_receipt'])


class PinRetryTests(CloseFixture, unittest.TestCase):
    def test_pin_failure_rerun_skips_topic_and_pins_again_until_done(self):
        """锁外段 pin 失败后重跑：清过的话题不再删，pin 再调一次，最终走到 done（含 herdr）。"""
        check=checker()
        data=json.loads(self.ledger.read_text());data['tasks'][0]['topic']=123
        self.ledger.write_text(json.dumps(data))
        env=self.env|dict(TOWER_PIN_CMD='x')
        runs=[]
        def run(cmd,*args,**kwargs):
            runs.append(cmd)
            return subprocess.CompletedProcess(cmd,1 if len(runs)==1 else 0,'','')
        with mock.patch.dict(os.environ,env),mock.patch.object(check.git,'verify',return_value='已核'), \
             mock.patch.object(tasks,'_delete_topic',return_value=True) as topic, \
             mock.patch.object(tasks,'tg_chat',return_value='123'), \
             mock.patch('tower_plugins.hub.ledger.task_close_flow.subprocess.run',side_effect=run), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            def invoke():
                stream=io.StringIO()
                with contextlib.redirect_stdout(stream):code=tasks.main(self.argv())
                return code,json.loads(stream.getvalue())
            code,result=invoke()
            self.assertEqual((code,result['pending']),(4,['tasks','herdr']))
            self.assertEqual(result['done'],['公司','Markdown'])
            topic.assert_called_once()
            pane.assert_not_called()
            code,result=invoke()
            self.assertEqual(code,0,result)
            topic.assert_called_once()
            self.assertEqual(len(runs),2,'重跑要再 pin 一次')
            pane.assert_called_once()
            saved=json.loads(self.ledger.read_text())['tasks'][0]
            self.assertEqual(saved['topic'],'')
            self.assertEqual(saved['close_line']['done'],['公司','Markdown','tasks','herdr'])


class ReceiptTests(CloseFixture, unittest.TestCase):
    def check_reopened_after_failure(self, failure):
        check=checker()
        from tower_plugins.hub.ledger.task_close_flow import CloseFlow
        data=json.loads(self.ledger.read_text())
        data['tasks'][0]['topic']=123 if failure=='topic' else ''
        self.ledger.write_text(json.dumps(data))
        with mock.patch.dict(os.environ,self.env),mock.patch.object(check.git,'verify',return_value='已核'), \
             mock.patch.object(tasks,'_delete_topic',side_effect=[False,True]) as topic, \
             mock.patch.object(CloseFlow,'pin',side_effect=[RuntimeError('pin offline'),None] if failure=='pin' else None) as pin, \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            def invoke():
                stream=io.StringIO()
                with contextlib.redirect_stdout(stream):code=tasks.main(self.argv())
                return code,json.loads(stream.getvalue())
            code,result=invoke()
            self.assertEqual(code,4)
            self.assertEqual(result['done'],['公司','Markdown'])
            saved=json.loads(self.ledger.read_text())['tasks'][0]
            self.assertEqual(saved['state'],'closed')
            args=tasks.build_parser().parse_args(['set','K','--state','running'])
            args.func(args)  # 真实旧 CLI 路径在同一临时台账重开。
            before=self.ledger.read_bytes()
            counts=[m.call_count for m in (topic,pin,pane)]
            code,result=invoke()
            self.assertEqual(code,3,result)
            self.assertEqual(self.ledger.read_bytes(),before)
            self.assertEqual([m.call_count for m in (topic,pin,pane)],counts)
            self.assertTrue(saved['close_line']['closed_receipt'])

    def test_topic_failure_then_old_set_reopen_blocks_retry(self):
        self.check_reopened_after_failure('topic')

    def test_pin_failure_then_old_set_reopen_blocks_retry(self):
        self.check_reopened_after_failure('pin')


if __name__=='__main__':unittest.main()
