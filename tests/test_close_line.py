"""共用检查器零写入和当前真实执行闸。"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from tests.task_close_fixture import block_external_actions
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import close_line


class CheckTests(unittest.TestCase):
    def setUp(self):
        block_external_actions(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.task = dict(id=24, pane='wTEST:p1', created='today', title='test', hub='personal', state='working')
        (self.root / '.local').mkdir()
        (self.root / '.local/tasks.json').write_text(json.dumps(dict(tasks=[self.task])))
        (self.root / '.local/想法总管会话台账.md').write_text(
            '## 在跑\n| K | test | p1 | 24 |\n## 已关\n')
        source = self.root / 'review.txt'
        source.write_text('明确核对无遗留。')
        self.data = dict(version=1, identity={k: self.task[k] for k in ('id', 'pane', 'created')},
                         handoffs=dict(reviewed_by='审核人', source=str(source), items=[]),
                         user_words='关掉本会话')
        self.manifest = self.root / 'manifest.json'

    def invoke(self, mode):
        self.manifest.write_text(json.dumps(self.data))
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()}
        out = io.StringIO()
        with mock.patch.object(close_line, 'capabilities', side_effect=ValueError('受安全关闭接口缺失阻断')), \
                mock.patch.object(close_line.git, 'verify', return_value='Git 已核，人工复核'), \
                mock.patch.object(close_line.subprocess, 'run') as run, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = close_line.main([str(self.task['id']), '--tower', str(self.root), '--manifest', str(self.manifest), *mode])
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns)
                                 for p in self.root.rglob('*') if p.is_file()})
        run.assert_not_called()
        return code, out.getvalue()

    def test_check_dryrun_and_apply_fail_closed_without_cas(self):
        for mode in (['--check'], ['--dry-run'], ['--apply', '--actor', '想法总管']):
            with self.subTest(mode=mode):
                code, out = self.invoke(mode)
                self.assertNotEqual(code, 0)
                self.assertIn('受安全关闭接口缺失阻断', out)
                self.assertNotIn('· 请求关线 ·', out)

    def test_dryrun_shows_order_and_dependency(self):
        code, out = self.invoke(['--dry-run'])
        self.assertNotEqual(code, 0)
        for item in ('公司', 'Markdown', 'tasks', 'herdr'):
            self.assertIn(item, out)

    def test_personal_default_company_needs_no_company_decision(self):
        self.task['company'] = '通用'
        (self.root / '.local/tasks.json').write_text(json.dumps(dict(tasks=[self.task])))
        _, out = self.invoke(['--check'])
        self.assertIn('公司共享状态 | 通过', out)

    def test_user_handoff_needs_real_acceptance_not_self_written_note(self):
        source = self.root / 'review.txt'
        item = dict(kind='等用户', text='已合 03daca58，等用户说「部」', to='用户', accepted_source=str(source))
        self.data['handoffs']['items'] = [item]
        _, out = self.invoke(['--check'])
        self.assertIn('遗留交接 | 阻断', out)
        source.write_text('用户与部署台均未接受，仍待「部」')
        self.data['handoffs']['items'] = [item | dict(accepted_words='用户原话：我接手')]
        _, out = self.invoke(['--check'])
        self.assertIn('遗留交接 | 阻断', out)
        source.write_text('用户 10-29 在会话明确接手，等其说「部」')
        _, out = self.invoke(['--check'])
        self.assertIn('遗留交接 | 通过', out)

    def test_user_acceptance_mentioning_deploy_not_yet_run_passes(self):
        source = self.root / 'review.txt'
        source.write_text('用户：我接手后续部署，尚未运行部署命令，等我说部。')
        self.data['handoffs']['items'] = [dict(kind='等用户', text='待部', to='用户', accepted_source=str(source),
                                              accepted_words='我接手后续部署，等我说部')]
        _, out = self.invoke(['--check'])
        self.assertIn('遗留交接 | 通过', out)

    def test_deploy_desk_acceptance_record_passes_and_denial_blocks(self):
        source = self.root / 'review.txt'
        item = dict(kind='未部署', text='新功能', to='部署台', accepted_source=str(source))
        self.data['handoffs']['items'] = [item]
        source.write_text('部署台已接收，待部署')
        _, out = self.invoke(['--check'])
        self.assertIn('遗留交接 | 通过', out)
        source.write_text('部署台尚未接收')
        _, out = self.invoke(['--check'])
        self.assertIn('遗留交接 | 阻断', out)

    def test_unaccepted_handoff_blocks(self):
        self.data['handoffs']['items'] = [dict(kind='未部署', text='新功能', to='部署台')]
        _, out = self.invoke(['--check'])
        self.assertIn('接受', out)

    def test_no_implicit_none_handoffs(self):
        del self.data['handoffs']
        _, out = self.invoke(['--check'])
        self.assertIn('遗留', out)

    def test_no_code_terminated_with_stale_markdown_passes_without_writes(self):
        repo = self.root / 'repo'; repo.mkdir()
        for args in (('init', '-b', 'main'), ('config', 'user.email', 't@example.invalid'),
                     ('config', 'user.name', 'Test')):
            subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)
        (repo / 'a').write_text('base')
        for args in (('add', 'a'), ('commit', '-m', 'base')):
            subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)
        self.task['repo'] = str(repo.resolve())
        (self.root / '.local/tasks.json').write_text(json.dumps(dict(tasks=[self.task])))
        source = self.root / 'review.txt'
        source.write_text('纯本机诊断未解决，用户明确终止；子任务已停止，升级成果保留，无活动遗留。')
        self.data.update(mode='no-code', outcome='terminated',
                         review=dict(by='审核人', source=str(source),
                                     no_code='无 Git 工作树、分支或代码改动'))
        (self.root / '.local/想法总管会话台账.md').write_text(
            '## 在跑\n| K | 旧线 | stale:p1 | 24 |\n## 已关\n')
        self.manifest.write_text(json.dumps(self.data))
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in self.root.rglob('*') if p.is_file()}
        for mode in ('--check', '--dry-run'):
            output = io.StringIO()
            with self.subTest(mode=mode), \
                 mock.patch.object(close_line, 'capabilities', return_value={'protocol': 'mock-capability'}), \
                 contextlib.redirect_stdout(output):
                code = close_line.main(['24', '--tower', str(self.root),
                                        '--manifest', str(self.manifest), mode])
            self.assertEqual(code, 0, output.getvalue())
            self.assertIn('no-code', output.getvalue())
            self.assertIn('未解决但用户终止', output.getvalue())
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns)
                                 for p in self.root.rglob('*') if p.is_file()})

    def test_snapshot_never_reads_retired_markdown(self):
        # Path.read_text 走 io.open，不经过 builtins.open，所以在这里打桩并主动抛错：
        # 只要有人读退役台账就当场失败，不靠 chmod / uid 生效与否。
        retired = self.root / '.local/想法总管会话台账.md'
        retired.write_text('这不是台账\n| 乱 | 行 |\n')
        self.data['repo'] = str(self.root)
        self.manifest.write_text(json.dumps(self.data))
        opened = []
        real_io_open = io.open

        def traced(file, *args, **kwargs):
            path = Path(str(file))
            opened.append(str(path))
            if path.name == retired.name:
                raise AssertionError(f'snapshot 读取了退役台账：{file}')
            return real_io_open(file, *args, **kwargs)

        output = io.StringIO()
        with mock.patch('io.open', traced), \
                mock.patch.object(close_line.git, 'snapshot', return_value={'ok': True}), \
                contextlib.redirect_stdout(output):
            code = close_line.main(['24', '--tower', str(self.root),
                                    '--manifest', str(self.manifest), '--snapshot'])
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn('"ok": true', output.getvalue())
        self.assertEqual([p for p in opened if Path(p).name == retired.name], [])
        # 真 manifest 仍透传：manifest 自身必须被真实读过。
        self.assertIn(str(self.manifest), opened)

    def test_finish_preflight_rejects_invalid_plan_without_external_actions(self):
        self.data['finish'] = dict(cleanup=[dict(path='/untrusted', authorized=False)])
        _, out = self.invoke(['--check'])
        self.assertIn('授权收尾 | 阻断', out)

    def test_malformed_pane_blocks_preflight_before_close(self):
        self.task['pane'] = 'not-a-pane'
        self.data['identity']['pane'] = 'not-a-pane'
        (self.root / '.local/tasks.json').write_text(json.dumps(dict(tasks=[self.task])))
        _, out = self.invoke(['--check'])
        self.assertIn('授权收尾 | 阻断', out)
        self.assertIn('pane', out)

    def test_actor_and_current_pane_checks(self):
        with mock.patch.dict(os.environ, {'HERDR_PANE_ID': 'wTEST:p1'}):
            _, out = self.invoke(['--apply', '--actor', '工作总管'])
        self.assertIn('当前 pane', out)
        self.assertIn('上级', out)

    def test_fake_expected_help_never_enables(self):
        import close_line_adapter
        with self.assertRaises(ValueError):
            close_line_adapter.validate(dict(help='--expected-pane --expected-created atomic=true'))

    def test_scope_rename_rejects_old_chrome_scope(self):
        """scope 改名后旧安装（含 chrome 的 scope）必须被拒，新 scope 必须通过。"""
        import close_line_adapter
        from tower_plugins.hub.ledger import task_close_protocol
        good = dict(protocol=close_line_adapter.PROTOCOL,
                    scope='company-through-tasks-lock',
                    code_root=str(close_line_adapter.CODE_ROOT),
                    id_schema_version=2)
        self.assertEqual(close_line_adapter.validate(dict(good)), good)
        self.assertEqual(task_close_protocol.capabilities()['scope'], 'company-through-tasks-lock')
        for bad_scope in ('company-through-chrome-under-tasks-lock', 'company-through-chrome', ''):
            with self.subTest(bad_scope=bad_scope):
                with self.assertRaises(ValueError):
                    close_line_adapter.validate(dict(good, scope=bad_scope))

    def test_no_code_manifest_reaches_git_verifier_with_task(self):
        """no-code 必须带台账 task 进 Git 核验；漏传会让所有纯数据线关不掉（#9）。"""
        self.manifest.write_text(json.dumps(self.data | {'mode': 'no-code'}))
        seen = []

        def verify(data, *, task=None):
            seen.append(task)
            if task is None:
                raise ValueError('no-code 须台账明确规范 repo；不能由当前目录猜测')
            return 'no-code 已核'

        with mock.patch.object(close_line.git, 'verify', side_effect=verify):
            results = close_line.check(self.root, '24', self.data | {'mode': 'no-code'},
                                       ledger=dict(tasks=[self.task]))
        self.assertEqual(seen[0]['id'], 24)
        row = dict((name, (ok, detail)) for name, ok, detail in results)['Git 与人工收尾复核']
        self.assertEqual(row, (True, 'no-code 已核'))

    def test_fresh_cli_dryrun_creates_no_bytecode_or_other_files(self):
        self.manifest.write_text(json.dumps(self.data))
        isolated = self.root / 'fresh-scripts'
        isolated.mkdir()
        for source in Path(close_line.__file__).parent.glob('close_line*.py'):
            shutil.copy2(source, isolated / source.name)
        self.assertFalse((isolated / '__pycache__').exists())

        def state():
            return {str(p.relative_to(self.root)): (p.is_dir(), p.stat().st_mtime_ns,
                    p.read_bytes() if p.is_file() else None)
                    for p in [self.root, *self.root.rglob('*')]}

        before = state()
        env = dict(os.environ)
        for key in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX'):
            env.pop(key, None)
        env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])  # 隔离目录里的入口要能 import tower_app.features
        result = subprocess.run([sys.executable, str(isolated / 'close_line.py'), str(self.task['id']), '--dry-run',
                                 '--tower', str(self.root), '--manifest', str(self.manifest)],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('缺失', result.stdout)
        self.assertEqual(before, state())


if __name__ == '__main__':
    unittest.main()
