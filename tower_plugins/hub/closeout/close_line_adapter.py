"""固定代码根的版本化 CLI 适配器；与 --tower 数据根分离。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import json
import subprocess
from pathlib import Path

PROTOCOL = 'tower.tasks.close-line/v1'
CODE_ROOT = Path(__file__).resolve().parents[3]
CLI = CODE_ROOT / 'tower_app/tasks.py'


def capabilities():
    if not CLI.is_file():
        raise ValueError('受安全关闭接口缺失阻断：安装代码根无 tasks CLI')
    result = subprocess.run([sys.executable, '-B', str(CLI), 'close-line-capabilities'],
                            capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise ValueError('受安全关闭接口缺失阻断：固定 tasks CLI 不支持版本化协议')
    return validate(json.loads(result.stdout))


def validate(value):
    expected = dict(protocol=PROTOCOL, scope='company-through-tasks-lock',
                    code_root=str(CODE_ROOT), id_schema_version=2)
    if value != expected:
        raise ValueError('受安全关闭接口缺失阻断：协议/全流程原子语义/固定代码根不匹配')
    return value


def apply(args, data):
    identity = data['identity']
    root = args.tower.resolve()
    env = dict(os.environ, TOWER_TASKS_FILE=str(root / '.local/tasks.json'),
               TOWER_PIN_LOCK=os.environ.get('TOWER_PIN_LOCK') or str(root / '.local/pin-refresh.lock'))
    argv = [sys.executable, '-B', str(CLI), 'close-line', str(identity['id']),
            '--protocol', PROTOCOL, '--expected-pane', str(identity['pane']),
            '--expected-created', str(identity['created']), '--manifest', str(args.manifest.resolve()),
            '--data-root', str(root), '--actor', args.actor]
    # 不以外层总超时杀死持锁 CLI；固定外部步骤各自有界，CLI 负责确认/报告部分完成。
    result = subprocess.run(argv, env=env, capture_output=True, text=True)
    print(result.stdout.strip())
    if result.stderr:
        print(result.stderr.strip(), file=sys.stderr)
    if result.returncode == 0:
        value = json.loads(result.stdout)
        if value.get('protocol') != PROTOCOL or value.get('complete') is not True:
            raise ValueError('关闭 CLI 未确认完整完成')
    return result.returncode
