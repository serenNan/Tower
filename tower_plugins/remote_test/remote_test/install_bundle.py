"""只生成 TEMP 审批包：源码逐项哈希、原配置备份和可执行安装/回退入口。"""
import hashlib
import json
import sys
import shlex
import tempfile
from pathlib import Path

from . import installation, install_launcher, install_shim


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)


def build(home=None, destination=None, version='2.0.0', python=None):
    home = Path(home or Path.home()).resolve()
    destination = Path(destination or tempfile.mkdtemp(prefix='remote-test-approval-')).resolve()
    if not destination.is_relative_to(Path(tempfile.gettempdir()).resolve()):
        raise ValueError('审批 bundle 只能生成到 TEMP')
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('bundle 目录必须为空')
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination.chmod(0o700)
    plan = installation.plan(home, version, python or Path(sys.executable))
    inventory = _payload(destination, Path(plan['tool_copy']), plan['python'])
    for index, entry in enumerate(plan['files']):
        before = Path(entry['path']).read_bytes() if entry['before_exists'] else b''
        backup = destination / 'backups' / str(index)
        if sha(before) != entry['before_sha256']:
            raise ValueError('生成包时配置并发变化，停止封存')
        _write(backup, before)
        entry['backup'] = str(backup)
        entry['backup_sha256'] = sha(before)
    package = Path(__file__).resolve().parent
    repo = next((p for p in package.parents if (p / 'skills/remote-test/SKILL.md').is_file()), package.parents[1])
    plan.update(inventory=inventory, bundle=str(destination),
                source_root=str(repo),
                copy_files=[{'source': str(package / name[len('tower_app/remote_test/'):]) if name.startswith('tower_app/remote_test/')
                             else str(repo / name) if name.startswith(('tower_app/', 'skills/')) else 'generated:' + name,
                             'target': str(Path(plan['tool_copy']) / name), 'sha256': digest}
                            for name, digest in inventory.items()],
                commands={'apply': [str(sys.executable), '-I', '-P', str(destination / 'payload/manage.py'), 'apply', str(destination)],
                          'rollback': [str(sys.executable), '-I', '-P', str(destination / 'payload/manage.py'), 'rollback', str(destination)]})
    plan['command_lines'] = {key: shlex.join(value) for key, value in plan['commands'].items()}
    raw = json.dumps(plan, ensure_ascii=False, sort_keys=True, indent=2).encode()
    _write(destination / 'plan.json', raw)
    _write(destination / 'seal.sha256', sha(raw).encode())
    verify(destination)
    return plan


def _payload(destination, install, python):
    package = Path(__file__).resolve().parent
    root = next((p for p in package.parents if (p / 'skills/remote-test/SKILL.md').is_file()), package.parents[1])
    files = [(root / 'tower_app/__init__.py', 'tower_app/__init__.py'),
             (root / 'tower_app/mcp_stdio.py', 'tower_app/mcp_stdio.py'),
             *((p, f'tower_app/remote_test/{p.name}') for p in sorted(package.glob('*.py'))),
             (root / 'skills/remote-test/SKILL.md', 'skills/remote-test/SKILL.md')]
    inventory = {}
    for path, relative in files:
        if path.is_symlink():
            raise ValueError('拒绝链接工具源码')
        raw = path.read_bytes()
        _write(destination / 'payload' / relative, raw)
        inventory[relative] = sha(raw)
    extras = {'launch.py': install_launcher.source(install).encode(), 'launch.sh': install_shim.source(python, install).encode(),
              'manage.py': b"import sys,pathlib\nsys.dont_write_bytecode=True\nsys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))\nfrom tower_app.remote_test.install_apply import main\nraise SystemExit(main())\n"}
    for relative, raw in extras.items():
        _write(destination / 'payload' / relative, raw)
        inventory[relative] = sha(raw)
    _write(destination / 'payload/inventory.json', json.dumps(inventory, sort_keys=True).encode())
    return inventory


def verify(destination):
    root = Path(destination)
    raw = (root / 'plan.json').read_bytes()
    if sha(raw) != (root / 'seal.sha256').read_text():
        raise ValueError('审批清单封存哈希不符')
    plan = json.loads(raw)
    paths = list((root / 'payload').rglob('*'))
    if any(path.is_symlink() for path in paths):
        raise ValueError('审批包不可含链接')
    actual = {p.relative_to(root / 'payload').as_posix() for p in paths if p.is_file()}
    if actual != set(plan['inventory']) | {'inventory.json'}:
        raise ValueError('工具文件清单不完整')
    for name, digest in plan['inventory'].items():
        path = root / 'payload' / name
        if path.is_symlink() or sha(path.read_bytes()) != digest:
            raise ValueError('工具源码哈希不符: ' + name)
    if json.loads((root / 'payload/inventory.json').read_text()) != plan['inventory']:
        raise ValueError('启动清单与审批清单不符')
    for entry in plan['files']:
        if sha(Path(entry['backup']).read_bytes()) != entry['backup_sha256']:
            raise ValueError('配置备份哈希不符')
    return plan
