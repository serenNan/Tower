"""生产 CLI 适配器在临时台账上执行，所有真实外部动作 mock。"""
import contextlib
import io
import json
import os
import sys
import unittest
from tests import PRIVATE
from tests.feature_file import needs
from tests.task_close_fixture import block_external_actions
from pathlib import Path
from unittest import mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
import close_line
from tower_app import tasks
from tests.task_close_fixture import CloseFixture


class ProtocolTests(CloseFixture, unittest.TestCase):
    def invoke(self, argv=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = tasks.main(argv or self.argv())
        return code, output.getvalue()

    def test_direct_cli_pin_lock_binds_data_root_and_preserves_explicit(self):
        from tower_plugins.hub.ledger import task_close_protocol as protocol
        default=str(self.data_root/'.local/pin-refresh.lock')
        for configured in (None,'',str(self.root/'explicit-pin.lock')):
            with self.subTest(configured=configured),mock.patch.dict(os.environ,self.env):
                if configured is None:os.environ.pop('TOWER_PIN_LOCK',None)
                else:os.environ['TOWER_PIN_LOCK']=configured
                old_file=str(self.root/'previous-ledger.json')
                os.environ['TOWER_TASKS_FILE']=old_file
                captured=[]
                def locked(api,args,root,data):
                    captured.append((api._tasks_file(),api._pin_lock_path()))
                    return dict(protocol=protocol.PROTOCOL,complete=True,exit_code=0)
                with mock.patch.object(protocol,'locked',side_effect=locked):
                    code,out=self.invoke()  # 公开 tasks CLI，完全绕过 adapter。
                self.assertEqual(code,0,out)
                self.assertEqual(captured,[(str(self.ledger),configured or default)])
                self.assertEqual(os.environ.get('TOWER_PIN_LOCK'),configured)
                self.assertEqual(os.environ['TOWER_TASKS_FILE'],old_file)

    def test_direct_cli_pin_lock_environment_restored_on_failure(self):
        from tower_plugins.hub.ledger import task_close_protocol as protocol
        default=str(self.data_root/'.local/pin-refresh.lock')
        for configured in (None,'',str(self.root/'explicit-pin.lock')):
            with self.subTest(configured=configured),mock.patch.dict(os.environ,self.env):
                if configured is None:os.environ.pop('TOWER_PIN_LOCK',None)
                else:os.environ['TOWER_PIN_LOCK']=configured
                old_file=str(self.root/'previous-ledger.json')
                os.environ['TOWER_TASKS_FILE']=old_file
                captured=[]
                def fail(api,args,root,data):
                    captured.append((api._tasks_file(),api._pin_lock_path()))
                    raise RuntimeError('injected locked failure')
                args=tasks.build_parser().parse_args(self.argv())
                with mock.patch.object(protocol,'locked',side_effect=fail):
                    with self.assertRaisesRegex(RuntimeError,'injected locked failure'):
                        args.func(args)
                self.assertEqual(os.environ.get('TOWER_PIN_LOCK'),configured)
                self.assertEqual(os.environ['TOWER_TASKS_FILE'],old_file)
                self.assertEqual(captured,[(str(self.ledger),configured or default)])

    def test_cli_production_flow_and_closed_retry(self):
        from tower_plugins.hub.ledger import task_close_protocol as protocol
        events = []
        def pane(*args):
            data=json.loads(self.ledger.read_text())
            self.assertEqual(data['tasks'][0]['state'],'closed')
            self.assertIn('| K |',self.md.read_text().split('## 已关')[0])  # 退役文件原样保留
            events.append('herdr')
        with mock.patch.dict(os.environ,self.env), \
             mock.patch.object(close_line.git,'verify',return_value='证据已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane',side_effect=pane):
            code,out=self.invoke()
            self.assertEqual(code,0,out)
            self.assertTrue(json.loads(out)['complete'])
            once=self.md.read_bytes()
            code,out=self.invoke()
            self.assertEqual(code,0,out)
            self.assertEqual(self.md.read_bytes(),once)
        self.assertEqual(events,['herdr'])
        self.assertEqual(json.loads(out)['protocol'],protocol.PROTOCOL)

    def test_malformed_pane_never_closes_ledger(self):
        self.task['pane'] = 'invalid-pane'
        self.manifest['identity']['pane'] = 'invalid-pane'
        self.ledger.write_text(json.dumps(dict(id_schema_version=2, next_id=1, tasks=[self.task])))
        self.save_manifest()
        before = self.ledger.read_bytes()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(close_line.git, 'verify', return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            code, out = self.invoke()
        self.assertEqual(code, 2, out)
        self.assertEqual(self.ledger.read_bytes(), before)
        pane.assert_not_called()

    def test_identity_mismatch_no_writes_or_effects(self):
        from tower_plugins.hub.ledger import task_close_protocol
        argv=self.argv();argv[argv.index('--expected-created')+1]='old'
        before=(self.ledger.read_bytes(),self.md.read_bytes())
        with mock.patch.dict(os.environ,self.env),mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            code,out=self.invoke(argv)
        self.assertEqual(code,3,out)
        self.assertEqual(before,(self.ledger.read_bytes(),self.md.read_bytes()))
        pane.assert_not_called()

    def test_partial_failure_resumes_same_closed_identity(self):
        from tower_plugins.hub.ledger import task_close_protocol
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane',side_effect=[RuntimeError('offline'),None]) as pane:
            code,out=self.invoke()
            self.assertEqual(code,4,out)
            self.assertEqual(json.loads(out)['pending'],['herdr'])
            self.assertEqual(json.loads(self.ledger.read_text())['tasks'][0]['state'],'closed')
            self.assertEqual(pane.call_count,1)  # 最后一步失败即已尝试一次
            code,out=self.invoke()
            self.assertEqual(code,0,out)
            self.assertEqual(pane.call_count,2)

    def test_reuse_after_partial_never_touches_new_line(self):
        from tower_plugins.hub.ledger import task_close_protocol
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane',side_effect=RuntimeError('offline')):
            self.assertEqual(self.invoke()[0],4)
        data=json.loads(self.ledger.read_text())
        data['tasks'].append(self.task|dict(pane='wTEST:p3',created='new'))
        self.ledger.write_text(json.dumps(data))
        with mock.patch.dict(os.environ,self.env),mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            self.assertEqual(self.invoke()[0],3)
        pane.assert_not_called()

    def test_unknown_protocol_and_manifest_lock_claim_block(self):
        from tower_plugins.hub.ledger import task_close_protocol
        argv=self.argv();argv[argv.index('--protocol')+1]='fake'
        with mock.patch.dict(os.environ,self.env):
            self.assertEqual(self.invoke(argv)[0],2)
        self.manifest['lock_held']=True
        self.manifest['identity']['created']='old'
        self.save_manifest()
        with mock.patch.dict(os.environ,self.env):
            self.assertEqual(self.invoke()[0],3)

    def test_apply_wrapper_uses_code_root_not_data_root(self):
        from tower_plugins.hub.ledger import task_close_protocol
        code_root=self.root/'implementation'
        (code_root/'.local').mkdir(parents=True)
        (code_root/'tower_app').mkdir()
        code_cli=code_root/'tower_app/tasks.py'
        code_cli.write_text('# unit fixture; subprocess is mocked\n')
        code_ledger=code_root/'.local/tasks.json'
        code_ledger.write_text('{"sentinel":"existing code-root ledger"}\n')
        before=(code_ledger.exists(),code_ledger.read_bytes(),code_ledger.stat().st_mtime_ns)
        capability=task_close_protocol.capabilities()|dict(code_root=str(code_root))
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch.object(close_line.adapter,'CODE_ROOT',code_root), \
             mock.patch.object(close_line.adapter,'CLI',code_cli), \
             mock.patch.object(close_line,'capabilities',return_value=capability), \
             mock.patch.object(close_line.subprocess,'run') as run:
            os.environ.pop('TOWER_PIN_LOCK',None)
            run.return_value.returncode=0
            run.return_value.stdout=json.dumps(dict(protocol=task_close_protocol.PROTOCOL,complete=True))
            run.return_value.stderr=''
            code=close_line.main(['K','--tower',str(self.data_root),'--manifest',str(self.manifest_path),
                                  '--apply','--actor','想法总管'])
            self.assertEqual(code,0)
        command=run.call_args.args[0]
        self.assertEqual(Path(command[2]),code_cli)
        self.assertEqual(run.call_args.kwargs['env']['TOWER_TASKS_FILE'],str(self.ledger))
        self.assertEqual(run.call_args.kwargs['env']['TOWER_PIN_LOCK'],str(self.data_root/'.local/pin-refresh.lock'))
        self.assertNotEqual(code_ledger,self.ledger)
        self.assertEqual((code_ledger.exists(),code_ledger.read_bytes(),code_ledger.stat().st_mtime_ns),before)

    def test_reopened_closed_task_is_not_reported_complete(self):
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane'):
            self.assertEqual(self.invoke()[0],0)
            data=json.loads(self.ledger.read_text())
            data['tasks'][0]['state']='running'
            self.ledger.write_text(json.dumps(data))
            self.assertEqual(self.invoke()[0],3)

    def test_topic_pending_then_pin_uses_fixed_command(self):
        data=json.loads(self.ledger.read_text());data['tasks'][0]['topic']=123
        self.ledger.write_text(json.dumps(data))
        env=self.env|dict(TOWER_PIN_CMD='$(must-never-execute)')
        with mock.patch.dict(os.environ,env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch.object(tasks,'_delete_topic',side_effect=[False,True]) as topic, \
             mock.patch.object(tasks,'tg_chat',return_value='test-chat'), \
             mock.patch.object(tasks,'_with_lock',wraps=tasks._with_lock) as locked, \
             mock.patch('tower_plugins.hub.ledger.task_close_flow.subprocess.run') as run, \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            run.return_value.returncode=0
            code,out=self.invoke();self.assertEqual(code,4,out)
            pane.assert_not_called()
            code,out=self.invoke();self.assertEqual(code,0,out)
            self.assertEqual(topic.call_count,2)
            self.assertEqual(locked.call_count,6)  # 两次入口各一次锁内；锁外短取：清 topic、读 pin 台账、记 tasks、记 herdr。
            self.assertEqual(run.call_args.args[0][0],'/bin/sh')
            self.assertTrue(run.call_args.args[0][1].endswith('/skills/central-hub/scripts/tg_board.sh'))
            self.assertNotIn('shell',run.call_args.kwargs)
            self.assertEqual(run.call_args.kwargs['env']['TG_BOARD_STATE'],str(self.data_root/'.local/tg-board.json'))

    def test_shared_company_done_blocks_before_any_external(self):
        task=self.task|dict(id=1,hub='work',company='测试公司')
        peer=task|dict(id=2,pane='wTEST:p4')
        self.ledger.write_text(json.dumps(dict(id_schema_version=2,next_id=3,tasks=[task,peer])))
        self.manifest['identity']['id']=1
        self.manifest['origin']=dict(parent='工作总管',source=str(self.root/'review.md'))
        self.manifest['company']=dict(action='done',reason='已了结',source=str(self.root/'review.md'))
        self.save_manifest()
        argv=self.argv();argv[1]='1';argv[-1]='工作总管'
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.ledger.task_close_flow.subprocess.run') as run:
            code,out=self.invoke(argv)
        self.assertEqual(code,2,out)
        self.assertIn('其他未关闭线',out)
        run.assert_not_called()

    def test_new_owner_can_close_reused_id_but_old_request_cannot(self):
        old=self.task|dict(state='closed')
        new=self.task|dict(pane='wTEST:p3',created='new',legacy_id=25)
        self.ledger.write_text(json.dumps(dict(id_schema_version=2,next_id=1,tasks=[old,new])))
        self.md.write_text('## 在跑\n| K | 新线 | wTEST:p3 | 25 |\n## 已关\n'
                           '| K | 旧线 | wTEST:p1 | 24 | <!-- close-line-created:2026-10-28T17:54 -->\n')
        with mock.patch.dict(os.environ,self.env):
            self.assertEqual(self.invoke()[0],3)
        self.task=new
        self.manifest['identity']={k:new[k] for k in ('id','pane','created')}
        self.save_manifest()
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane'):
            self.assertEqual(self.invoke()[0],0)

    @needs('company')
    def test_company_wait_uses_fixed_code_and_covers_peer(self):
        task=self.task|dict(id=1,hub='work',company='测试公司')
        peer=task|dict(id=2,pane='wTEST:p4',state='running')
        self.ledger.write_text(json.dumps(dict(id_schema_version=2,next_id=3,tasks=[task,peer])))
        self.manifest['identity']['id']=1
        source=str(self.root/'review.md')
        self.manifest['origin']=dict(parent='工作总管',source=source)
        self.manifest['company']=dict(action='wait',lamp='黄',text='另一线继续等客户',reason='已核共享状态',
                                      source=source,covers=[dict(id='2',pane=peer['pane'],created=peer['created'])])
        self.save_manifest()
        argv=self.argv();argv[1]='1';argv[-1]='工作总管'
        events=[]
        def company(argv,**kwargs):
            self.assertEqual(json.loads(self.ledger.read_text())['tasks'][0]['state'],'running')
            self.assertEqual(Path(argv[2]),PRIVATE/'scripts/company_page.py')
            self.assertEqual(kwargs['env']['TOWER_COMPANIES_FILE'],str(self.data_root/'.local/companies.md'))
            events.append('公司')
            return mock.Mock(returncode=0)
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.ledger.task_close_flow.subprocess.run',side_effect=company), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane',side_effect=lambda *a:events.append('herdr')):
            code,out=self.invoke(argv)
            self.assertEqual(code,0,out)
        self.assertEqual(events,['公司','herdr'])
        self.assertEqual(json.loads(self.ledger.read_text())['tasks'][1],peer)

    def test_same_id_history_with_empty_pane_does_not_block_locked_protocol(self):
        history=self.task|dict(pane='',created='2026-09-21T17:19',state='closed')
        self.ledger.write_text(json.dumps(dict(id_schema_version=2,next_id=1,tasks=[history,self.task])))
        with mock.patch.dict(os.environ,self.env),mock.patch.object(close_line.git,'verify',return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane'):
            code,out=self.invoke()
        self.assertEqual(code,0,out)
        tasks_=json.loads(self.ledger.read_text())['tasks']
        self.assertEqual([t['state'] for t in tasks_],['closed','closed'])
        self.assertEqual(tasks_[0],history)


if __name__=='__main__': unittest.main()
