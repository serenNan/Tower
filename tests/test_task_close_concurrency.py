"""真实 CLI 子进程和旧 writer 争同一锁；代码/数据全在临时目录。"""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from tests.task_close_fixture import block_external_actions
from pathlib import Path

from tests.task_close_fixture import CloseFixture


MOCK_EXTERNAL = '''
import json, os, subprocess, time
from pathlib import Path
real_run = subprocess.run
root = Path(os.environ['TEST_CLOSE_ROOT'])
def run(argv, *args, **kwargs):
    name = str(argv[0])
    if (name.endswith('/herdr') or name == os.environ.get('HERDR_BIN_PATH')) or name == 'osascript' or (len(argv)>2 and str(argv[2]).endswith('company_page.py')) or name=='/bin/sh':
        with (root/'external.jsonl').open('a') as f: f.write(json.dumps(argv)+'\\n')
        out = ''
        if (name.endswith('/herdr') or name == os.environ.get('HERDR_BIN_PATH')):
            if argv[-1]=='list':
                panes=[] if (root/'pane-closed').exists() else [dict(pane_id='wTEST:p1')]
                out=json.dumps(dict(result=dict(panes=panes)))
            else:
                (root/'pane-closed').touch()
                (root/'at-pane').touch()
                if os.environ.get('TEST_BLOCK'):
                    deadline=time.monotonic()+15
                    while not (root/'release').exists():
                        if time.monotonic()>deadline: raise RuntimeError('test release timeout')
                        time.sleep(.02)
        if name=='osascript':
            out='remaining=0'
        return subprocess.CompletedProcess(argv,0,out,'')
    if name != 'git' and not Path(name).name.startswith('python'):
        raise AssertionError('子进程未mock外部命令')
    return real_run(argv,*args,**kwargs)
subprocess.run=run
'''


class ProcessTests(CloseFixture, unittest.TestCase):
    def prepare(self):
        from tower_plugins.hub.ledger.task_close_protocol import checker
        checker()  # 独立运行不依赖其他测试预先修改 sys.path。
        self.real_git_evidence()
        source = Path(__file__).resolve().parents[1]
        self.code = self.root / 'implementation'
        package = self.code / 'tower_app'
        scripts = self.code / 'skills/central-hub/scripts'
        scripts.mkdir(parents=True)
        shutil.copytree(source/'tower_app', package, ignore=shutil.ignore_patterns('__pycache__', 'vendor'))  # 安装代码根：整包拷贝，不含数据根
        shutil.copytree(source/'tower_plugins', self.code/'tower_plugins', ignore=shutil.ignore_patterns('__pycache__'))
        for path in (source/'skills/central-hub/scripts').glob('close_line*.py'):
            shutil.copy2(path,scripts/path.name)
        injection=self.root/'test-injection';injection.mkdir()
        (injection/'sitecustomize.py').write_text(MOCK_EXTERNAL)
        self.process_env = dict(os.environ, **self.env, PYTHONPATH=str(injection),
                                PYTHONDONTWRITEBYTECODE='1', TEST_CLOSE_ROOT=str(self.root),
                                TOWER_TG_ENV=str(self.root/'nonexistent.env'))
        return scripts/'close_line.py'

    def launch(self, script, block=False):
        env=dict(self.process_env)
        if block:env['TEST_BLOCK']='1'
        return subprocess.Popen([sys.executable,str(script),'K','--tower',str(self.data_root),
                                 '--manifest',str(self.manifest_path),'--apply','--actor','想法总管'],
                                env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)

    def finish(self, process):
        self.addCleanup(lambda: process.kill() if process.poll() is None else None)
        return process.communicate(timeout=20)

    def test_true_cli_separate_code_and_data_roots(self):
        script=self.prepare()
        poison=self.root/'wrong.json';poison.write_text('do not touch')
        self.process_env['TOWER_TASKS_FILE']=str(poison)
        proc=self.launch(script)
        out,err=self.finish(proc)
        self.assertEqual(proc.returncode,0,out+err)
        self.assertIn('"complete": true',out)
        self.assertEqual(poison.read_text(),'do not touch')
        self.assertFalse((self.code/'.local').exists())
        record=json.loads(self.ledger.read_text())['tasks'][0]
        self.assertEqual(record['close_line']['done'],['公司','Markdown','tasks','herdr'])
        log=[json.loads(line) for line in (self.root/'external.jsonl').read_text().splitlines()]
        self.assertNotIn('osascript',[entry[0] for entry in log])

    def test_successful_check_and_dryrun_default_python_write_nothing(self):
        script=self.prepare()
        env=dict(self.process_env)
        for key in ('PYTHONPATH','PYTHONDONTWRITEBYTECODE','PYTHONPYCACHEPREFIX'):
            env.pop(key,None)
        def snapshot():
            return {str(p.relative_to(self.root)):(p.is_dir(),p.stat().st_mtime_ns,
                    p.read_bytes() if p.is_file() else None) for p in [self.root,*self.root.rglob('*')]}
        before=snapshot()
        self.assertFalse(list(self.code.rglob('__pycache__')))
        for mode in ('--check','--dry-run'):
            result=subprocess.run([sys.executable,str(script),'K','--tower',str(self.data_root),
                                   '--manifest',str(self.manifest_path),mode],env=env,
                                  capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(snapshot(),before)

    def test_old_add_and_set_not_blocked_while_pane_closing(self):
        script=self.prepare()
        data=json.loads(self.ledger.read_text())
        data['tasks'] += [dict(id=chr(65+i),hub='personal',pane=f'other:{i}',created='c',
                              state='running',title='其他线') for i in range(10)]
        self.ledger.write_text(json.dumps(data))
        proc=self.launch(script,True)
        self.addCleanup(lambda: proc.kill() if proc.poll() is None else None)
        deadline=time.monotonic()+10
        while not (self.root/'at-pane').exists():
            if proc.poll() is not None: self.fail(str(proc.communicate()))
            if time.monotonic()>deadline:self.fail('CLI 未到 pane close')
            time.sleep(.02)
        writers=[]
        for argv in (['add','--title','新个人','--hub','personal','--pane','wTEST:p3'],
                     ['set','K','--brief','旧writer']):
            child=subprocess.Popen([sys.executable,'-B',str(self.code/'tower_app/tasks.py'),*argv],
                                   env=self.process_env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            writers.append(child)
            self.addCleanup(lambda child=child: child.kill() if child.poll() is None else None)
        # 现行设计：关线只在锁内写 closed/receipt，进 pane 前已放锁，旧 add/set 不再被卡住
        for child in writers:
            child.wait(timeout=20)
        original=json.loads(self.ledger.read_text())['tasks'][0]
        self.assertEqual(original['close_line']['done'],['公司','Markdown','tasks'])
        (self.root/'release').touch()
        out,err=self.finish(proc)
        self.assertEqual(proc.returncode,0,out+err)
        for child in writers:
            out,err=self.finish(child)
            self.assertEqual(child.returncode,0,out+err)
        records=json.loads(self.ledger.read_text())['tasks']
        self.assertTrue(any(t['id']=='K' and t.get('pane')=='wTEST:p3' for t in records))


if __name__=='__main__':unittest.main()
