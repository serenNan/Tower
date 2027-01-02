"""审批包只写TEMP，不连接Windows、不改真实宿主配置。"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path, PureWindowsPath
from tower_app.remote_test import deployment_plan

class DeploymentPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'source';self.source.mkdir()
        for name,text in {'__init__.py':'','__main__.py':'pass\n','protocol.py':'VERSION=2\n'}.items():
            (self.source/name).write_text(text)
    def build(self,name='review',version='v2'):
        return deployment_plan.build(self.root/name,version,source=self.source)
    def test_exact_inventory_zip_hash_and_all_targets_under_ai_tools(self):
        plan=self.build()
        self.assertFalse(plan['executed']);self.assertTrue(plan['approval_required'])
        archive=Path(plan['archive']['path'])
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),plan['archive']['sha256'])
        with zipfile.ZipFile(archive) as package:
            self.assertEqual(set(package.namelist()),{i['path'] for i in plan['files']})
            for item in plan['files']:
                raw=package.read(item['path'])
                self.assertEqual(len(raw),item['size'])
                self.assertEqual(hashlib.sha256(raw).hexdigest(),item['sha256'])
                self.assertTrue(PureWindowsPath(item['target']).is_relative_to(PureWindowsPath(r'D:\Tools\AI-Tools')))
        self.assertEqual(sum(i['size'] for i in plan['files']),plan['uncompressed_bytes'])
    def test_deterministic_hash_versions_change_with_controller_bytes(self):
        first=self.build();second=self.build('second')
        self.assertEqual(first['archive']['sha256'],second['archive']['sha256'])
        (self.source/'protocol.py').write_text('VERSION=3\n')
        third=self.build('third')
        self.assertNotEqual(first['version'],third['version'])
    def test_no_non_temp_or_existing_output_and_no_source_links(self):
        with self.assertRaises(ValueError):deployment_plan.build(Path.cwd()/'bad-review',source=self.source)
        self.build()
        with self.assertRaises(ValueError):self.build()
        (self.source/'link.py').symlink_to(self.source/'protocol.py')
        with self.assertRaises(ValueError):self.build('linked')
    def test_launcher_isolation_protocol_and_backup_rollback_are_concrete(self):
        plan=self.build();folder=Path(plan['archive']['path']).parent
        with zipfile.ZipFile(plan['archive']['path']) as package:
            launcher=package.read('remote_test/launch.py').decode()
            cmd=package.read('为 Mac 分担测试.cmd').decode()
            profile=json.loads(package.read('remote_test/registry.template.json'))
            default=json.loads(package.read('remote_test/policy.default.json'))
        compile(launcher,'launch.py','exec')
        self.assertIn('-I -P',cmd);self.assertIn('module.__file__',launcher)
        self.assertIn('sys.path.insert(0, str(base))',launcher)
        self.assertIn('protocol.VERSION != 2',launcher)
        self.assertFalse(default['enabled']);self.assertTrue(profile['approval_required'])
        commands=(folder/'commands-for-review.ps1.txt').read_text()
        self.assertIn('stopped=true',commands);self.assertIn('present.json',commands)
        self.assertIn('rollback',commands);self.assertIn(plan['archive']['sha256'],commands)
        self.assertNotIn('ssh ',commands);self.assertNotIn('pip install',commands)
    def test_invalid_version_label_rejected_before_writing(self):
        for version in ('../escape','x; Remove-Item', '', 'x'*57):
            with self.subTest(version=version),self.assertRaises(ValueError):self.build(version=version)
        self.assertFalse((self.root/'review').exists())
    def test_generated_launcher_ignores_cwd_and_rejects_modified_package(self):
        (self.source/'__main__.py').write_text("print('controlled-package')\n")
        plan=self.build();tools=self.root/'tools'
        with zipfile.ZipFile(plan['archive']['path']) as package:
            package.extractall(tools)
        root=tools/'remote_test';launcher=root/'launch.py'
        source=launcher.read_text().replace('ROOT = Path(r"D:\\Tools\\AI-Tools\\remote_test")',
                                           'ROOT = Path('+repr(str(root.resolve()))+')')
        launcher.write_text(source)
        shadow=self.root/'old-cwd';(shadow/'remote_test').mkdir(parents=True)
        (shadow/'remote_test'/'__init__.py').write_text("raise RuntimeError('old cwd loaded')")
        env={**os.environ,'PYTHONPATH':str(shadow)}
        run=lambda:subprocess.run([sys.executable,'-I','-P',str(launcher),'status'],
                                  cwd=shadow,env=env,capture_output=True,text=True,timeout=10)
        first=run();self.assertEqual(first.returncode,0,first.stderr)
        self.assertEqual(first.stdout.strip(),'controlled-package')
        protocol=root/'versions'/plan['version']/'remote_test'/'protocol.py'
        protocol.write_text('VERSION=9\n')
        changed=run();self.assertNotEqual(changed.returncode,0)
        self.assertIn('controller byte mismatch',changed.stderr)
    def test_every_windows_python_command_forces_utf8_despite_isolated_mode(self):
        from tower_app.remote_test import deployment_templates
        plan=self.build();commands=deployment_templates.commands(plan['version'],plan['archive']['sha256'])
        self.assertIn('-I -P -X utf8',deployment_templates.CMD)
        self.assertIn('-I -P -X utf8',plan['new_entry'])
        python_commands=[line for line in commands.splitlines() if 'Python312' in line and '.exe' in line]
        self.assertEqual(len(python_commands),2)
        self.assertTrue(all('-I -P -X utf8' in line for line in python_commands))
    def test_legacy_without_stop_ack_only_requests_stop_and_halts_switch(self):
        from tower_app.remote_test.deployment_templates import commands
        text=commands('v2-review','a'*64)
        self.assertIn("hasattr(policy,'stop')",text)
        self.assertIn("policy.update(stop=True),stopped=False,code='stop_requested'",text)
        self.assertIn("old controller stop unconfirmed",text)
        self.assertNotIn('from remote_test.policy import stop;',text)
