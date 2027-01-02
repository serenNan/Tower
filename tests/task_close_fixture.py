"""关线协议临时数据夹具；不读取生产台账。"""
import json
import os
import subprocess
import tempfile
import socket
import urllib.request
from unittest import mock
from pathlib import Path

from tower_app import tasks


def block_external_actions(test):
    """默认封死真实外部动作；专门的动作测试须显式 mock 替代。"""
    temporary = tempfile.TemporaryDirectory(prefix='close-line-test-guard-')
    test.addCleanup(temporary.cleanup)
    safe_root = Path(temporary.name).resolve()
    temp_root = Path(tempfile.gettempdir()).resolve()
    def safe(path):
        return Path(path).resolve().is_relative_to(temp_root)
    environment = dict(TOWER_TASKS_FILE=str(safe_root / 'tasks.json'), TOWER_TG_CHAT='',
                       TOWER_TG_ENV=str(safe_root / 'no-network.env'), TOWER_PIN_CMD='',
                       HERDR_BIN_PATH=str(safe_root / 'FORBIDDEN-HERDR'), HERDR_PANE_ID='wTEST:p0')
    patcher = mock.patch.dict(os.environ, environment); patcher.start(); test.addCleanup(patcher.stop)
    real_popen, real_file, real_save = subprocess.Popen, tasks._tasks_file, tasks._save
    def popen(argv, *args, **kwargs):
        if kwargs.get('shell') or not isinstance(argv, (list, tuple)) or not argv:
            raise AssertionError('测试禁止shell或不明外部命令')
        command = [str(value) for value in argv]
        executable = Path(command[0]).name
        if executable == 'git':
            if any(word in command for word in ('fetch', 'push', 'pull', 'clone', 'ls-remote', 'submodule')):
                raise AssertionError('测试Git禁止网络命令')
            if '-C' not in command or not safe(command[command.index('-C') + 1]):
                raise AssertionError('测试Git只能操作TEMP夹具')
        elif executable.startswith('python'):
            env = kwargs.get('env') or os.environ
            if not safe(env.get('TOWER_TASKS_FILE', '/FORBIDDEN')):
                raise AssertionError('测试子进程禁止真实台账')
            herdr = env.get('HERDR_BIN_PATH', '')
            if herdr and not safe(herdr):
                raise AssertionError('测试子进程禁止真实herdr')
        elif executable in ('sh', 'bash', 'zsh'):
            # pin 竞争测试需真实 /bin/sh 串行化；只拦真正会碰 Herdr/osascript 的脚本。
            text = Path(command[1]).read_text(errors='ignore') if len(command) > 1 else ''
            if 'herdr' in text or 'osascript' in text:
                raise AssertionError('测试禁止shell调用Herdr/osascript')
            if any(word in text for word in ('api.telegram.org',)) and not 'CURL' in text:
                raise AssertionError('测试shell禁止直连Telegram')
        else:
            raise AssertionError(f'测试未mock外部动作：{executable}')
        return real_popen(argv, *args, **kwargs)
    def task_file():
        target = real_file()
        if not safe(target):
            raise AssertionError('测试禁止访问真实台账')
        return target
    def save(path, data):
        if not safe(path):
            raise AssertionError('测试禁止写真实台账')
        return real_save(path, data)
    for patcher in (mock.patch.object(subprocess, 'Popen', popen),
                    mock.patch.object(tasks, '_tasks_file', task_file), mock.patch.object(tasks, '_save', save),
                    mock.patch.object(urllib.request, 'urlopen', side_effect=AssertionError('测试禁止网络')),
                    mock.patch.object(socket, 'create_connection', side_effect=AssertionError('测试禁止网络'))):
        patcher.start(); test.addCleanup(patcher.stop)


class CloseFixture:
    def setUp(self):
        block_external_actions(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.data_root = self.root / 'data'
        self.data_root.mkdir()
        (self.data_root / '.local').mkdir()
        self.ledger = self.data_root / '.local/tasks.json'
        self.task = dict(id='K', legacy_id=24, pane='wTEST:p1', created='2026-10-28T17:54',
                         hub='personal', title='测试线', state='running', topic='')
        self.ledger.write_text(json.dumps(dict(id_schema_version=2, next_id=1, tasks=[self.task])))
        self.md = self.data_root / '.local/想法总管会话台账.md'
        self.md.write_text('## 在跑\n| K | 测试线 | wTEST:p1 | 24 |\n## 已关\n')
        source = self.root / 'review.md'
        source.write_text('人工核对干净、清理、来源及无遗留。')
        self.manifest = dict(version=1, identity={k:self.task[k] for k in ('id','pane','created')},
                             user_words='关掉本会话',
                             handoffs=dict(reviewed_by='审核人', source=str(source), items=[]))
        self.manifest_path = self.root / 'manifest.json'
        self.save_manifest()
        self.env = dict(TOWER_TASKS_FILE=str(self.ledger), TOWER_TG_CHAT='', TOWER_PIN_CMD='',
                        TOWER_PIN_LOCK=str(self.data_root / '.local/pin-refresh.lock'),
                        HERDR_PANE_ID='wTEST:p0', HERDR_BIN_PATH=str(self.root / 'FORBIDDEN-HERDR'))

    def save_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest))

    def argv(self):
        return ['close-line', 'K', '--protocol', 'tower.tasks.close-line/v1',
                '--expected-pane', self.task['pane'], '--expected-created', self.task['created'],
                '--manifest', str(self.manifest_path), '--data-root', str(self.data_root),
                '--actor', '想法总管']

    def real_git_evidence(self):
        import tower_plugins.hub.closeout.close_line_git as close_line_git
        repo, wt = self.root / 'repo', self.root / 'line'
        repo.mkdir()
        def git(*args):
            return subprocess.run(['git','-C',str(repo),*args],check=True,
                                  capture_output=True,text=True).stdout.strip()
        git('init','-b','main'); git('config','user.email','test@example.invalid')
        git('config','user.name','Test')
        (repo / 'a').write_text('base')
        git('add','a'); git('commit','-m','base')
        self.manifest.update(repo=str(repo), worktree=str(wt), branch='line', base=git('rev-parse','HEAD'))
        git('worktree','add','-b','line',str(wt))
        snap = close_line_git.snapshot(self.manifest)
        source = self.root / 'snapshot.json'
        source.write_text(json.dumps(snap))
        self.manifest.update(snapshot=str(source), review=dict(by='审核人', source=str(self.root/'review.md'), ignored={}))
        git('worktree','remove',str(wt)); git('branch','-D','line')
        self.save_manifest()
