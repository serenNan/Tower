"""只运行临时合成 pytest，用实际独立部署包布局核身份与插件来源。"""
import importlib.util
import sys
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PYTHON=Path(os.environ.get('TOWER_SYNTHETIC_PYTHON',sys.executable))
AVAILABLE=bool(os.environ.get('TOWER_SYNTHETIC_PYTHON')) or importlib.util.find_spec('pytest') is not None
SCRIPT=r'''
import hashlib,json,os,shutil,subprocess,sys,time,zipfile
from pathlib import Path
from unittest.mock import patch
root=Path(sys.argv[1]);(root/'pytest.ini').write_text('[pytest]\naddopts=--invalid-ancestor-option\n');(root/'conftest.py').write_text("raise RuntimeError('ancestor conftest loaded')\n")
os.environ['PYTEST_ADDOPTS']='--invalid-inherited-option';os.environ['PYTEST_PLUGINS']='missing_inherited_plugin'
sys.path.insert(0,str(root/'install'))
from remote_test import admission,execution,manifest,policy,protocol
from remote_test.service import WindowsService
installed=root/'install';state=root/'controller';state.mkdir()
profile={'profile_id':'synthetic','revision':1,'python':sys.executable,'plugins':[],
 'allowlists':{'test':['tests'],'source':['tower_app','remote_test'],'config':['pytest.ini'],
              'fixture':{'paths':[],'extensions':[]}}}
(state/'registry.json').write_text(json.dumps({'schema':1,'projects':[{'project_id':'synthetic','profile':profile}]}))
service=WindowsService(state)
policy.heartbeat(state,'synthetic-gui');policy.update(state,enabled=True)
files={'tests/test_dirty.py':"from pathlib import Path\nimport tower_app\nimport remote_test\nimport _tower_remote_test_controller_v2.pytest_report as plugin\ndef test_actual_dirty_bytes():\n assert tower_app.DIRTY == 'v2-dirty'\n assert remote_test.DIRTY == 'business-v3-dirty'\n assert str(plugin.__file__).startswith("+repr(str(installed.resolve()))+ ")\n Path('pollution.txt').write_text('only run')\n",
 'tower_app/__init__.py':"DIRTY='v2-dirty'\n",
 'remote_test/__init__.py':"DIRTY='business-v3-dirty'\n",'pytest.ini':'[pytest]\npythonpath=.\n'}
items=[{'path':p,'kind':'config' if p.endswith('.ini') else 'test' if p.startswith('tests/') else 'source',
        'size':len(text.encode()),'sha256':hashlib.sha256(text.encode()).hexdigest()} for p,text in sorted(files.items())]
m={'schema':1,'tool_protocol':2,'project_id':'synthetic','profile_id':'synthetic','profile_revision':1,
   'test':'tests/test_dirty.py','files':items,'config_set':['pytest.ini'],'head':'synthetic-head',
   'repo_root':'/synthetic/current-worktree','common_dir':'/synthetic/common','dirty_counts':{'tracked':1,'untracked':0}}
archive=root/'source.zip'
with zipfile.ZipFile(archive,'w') as z:
 for p,text in files.items():z.writestr(p,text)
class RealProcessJob:
 def __init__(self,*a,**kwargs):self.process=None;self.output=None
 def __enter__(self):return self
 def spawn(self,args,cwd,env,log):
  assert args[1]=='-P';assert env['PYTHONSAFEPATH']=='1'
  self.output=open(log,'wb');self.process=subprocess.Popen(args,cwd=cwd,env=env,stdout=self.output,stderr=subprocess.STDOUT)
 def poll(self):return self.process.poll()
 def set_cpu(self,p):pass
 def memory_exceeded(self):return False
 def stop(self):
  if self.process and self.process.poll() is None:self.process.kill()
 def __exit__(self,*a):
  self.stop()
  if self.process:self.process.wait(timeout=5)
  if self.output:self.output.close()
results=[]
for n in range(2):
 now=time.time();rid=protocol.new_request_id()
 request={'request_id':rid,'identity_digest':manifest.digest(m),'content_digest':manifest.digest(items),
  'archive_digest':hashlib.sha256(archive.read_bytes()).hexdigest(),'manifest':m,'project_id':'synthetic',
  'profile_id':'synthetic','profile_revision':1,'test':'tests/test_dirty.py','timeout':30,
  'reserve_send_at_utc':now,'reserve_not_after_utc':now+60}
 policy.heartbeat(state,'synthetic-gui')
 reserved=service.reserve(request);assert reserved['code']=='accepted',reserved
 shutil.copyfile(archive,reserved['upload_path'])
 with patch('remote_test.environment.verify',return_value={'synthetic':True}),patch.object(execution,'WinJob',RealProcessJob):
  chunks=[]
  result=service.execute(rid,reserved['token'],reserved['upload_path'],emit=chunks.append)
  if result['code']!='passed': print(b''.join(chunks).decode(),file=sys.stderr)
 assert result['code']=='passed',result
 protocol.validate(result,expected=request)
 assert result['counts']['passed']==1
 cached=state/'remote-test-state'/'snapshots'/request['content_digest']
 assert not (cached/'pollution.txt').exists()
 assert not (state/'remote-test-state'/'runs'/rid).exists()
 assert service.result(rid)['code']=='passed'
 results.append(result['code'])
print(json.dumps({'results':results}))
'''

@unittest.skipUnless(PYTHON.exists() and AVAILABLE,'set TOWER_SYNTHETIC_PYTHON to an existing pytest interpreter')
class StandaloneTests(unittest.TestCase):
    def test_real_pytest_in_copied_standalone_package_uses_dirty_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);install=root/'install';install.mkdir()
            package=Path(__file__).resolve().parents[1]/'tower_app'/'remote_test'
            shutil.copytree(package,install/'remote_test',ignore=shutil.ignore_patterns('__pycache__'))
            process=subprocess.run([str(PYTHON),'-I','-c',SCRIPT,temp],capture_output=True,text=True,timeout=30)
            self.assertEqual(process.returncode,0,process.stdout+process.stderr)
            self.assertEqual(json.loads(process.stdout)['results'],['passed','passed'])
