"""显式审批后可执行的 CAS 安装与回退；测试只使用临时 home。"""
import argparse
import fcntl
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import install_bundle


def _current(path):
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ValueError('安装目标含链接')
    return install_bundle.sha(path.read_bytes()) if path.exists() else install_bundle.sha(b'')


def _matches(entry, after=False):
    path = Path(entry['path'])
    expected_exists = True if after else entry['before_exists']
    return path.exists() == expected_exists and _current(path) == entry['after_sha256' if after else 'before_sha256']


def _atomic(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.remote-test-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def _locked(root):
    with (Path(root) / 'apply.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def _installed(plan):
    root = Path(plan['tool_copy'])
    if root.is_symlink() or any(parent.is_symlink() for parent in root.parents) or not root.is_dir():
        return False
    inventory = root / 'inventory.json'
    if not inventory.is_file() or json.loads(inventory.read_text()) != plan['inventory']:
        return False
    return all((root / name).is_file() and not (root / name).is_symlink()
               and install_bundle.sha((root / name).read_bytes()) == digest
               for name, digest in plan['inventory'].items())


def _publish(root, plan):
    target = Path(plan['tool_copy'])
    if target.exists():
        if not _installed(plan):
            raise ValueError('目标版本已有不同内容，不覆盖稳定副本')
        return
    if any(parent.is_symlink() for parent in target.parents):
        raise ValueError('稳定安装父路径含链接')
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix='.remote-test-version-', dir=target.parent))
    try:
        shutil.copytree(Path(root) / 'payload', staged, dirs_exist_ok=True)
        for path in staged.rglob('*'):
            path.chmod(0o555 if path.is_dir() else 0o444)
        staged.chmod(0o555)
        os.rename(staged, target)
    finally:
        if staged.exists():
            _remove(staged)


def apply(root):
    root = Path(root)
    with _locked(root):
        plan = install_bundle.verify(root)
        if all(_matches(entry, True) for entry in plan['files']) and _installed(plan):
            return {'code': 'already_applied'}
        if not all(_matches(entry) for entry in plan['files']):
            raise ValueError('配置已并发变化，CAS安装拒绝；重新生成审批包')
        created = not Path(plan['tool_copy']).exists()
        _publish(root, plan)
        _atomic(root / 'receipt.json', json.dumps({'installed': True, 'created_version': created}).encode())
        for entry in plan['files']:
            if not _matches(entry):
                raise ValueError('配置写前CAS变化，停止并保留备份供核对')
            _atomic(Path(entry['path']), entry['after'].encode())
        return {'code': 'applied', 'tool_copy': plan['tool_copy']}


def _remove(root):
    for path in root.rglob('*'):
        if path.is_dir():
            path.chmod(0o755)
    root.chmod(0o755)
    shutil.rmtree(root)


def rollback(root):
    root = Path(root)
    with _locked(root):
        plan = install_bundle.verify(root)
        states = [(_matches(entry), _matches(entry, True)) for entry in plan['files']]
        if any(not before and not after for before, after in states):
            raise ValueError('配置并发变化，CAS回退拒绝，保留用户修改')
        receipt = json.loads((root / 'receipt.json').read_text()) if (root / 'receipt.json').exists() else {}
        if not receipt.get('installed'):
            if all(before for before, after in states):
                return {'code': 'already_rolled_back'}
            raise ValueError('缺本包安装回执，拒绝删除未知修改')
        if not _installed(plan):
            raise ValueError('稳定副本已变化，不删除未知版本')
        for entry, (before, after) in zip(plan['files'], states):
            if before:
                continue
            path = Path(entry['path'])
            if not _matches(entry, True):
                raise ValueError('回退写前CAS变化，停止')
            if entry['before_exists']:
                _atomic(path, Path(entry['backup']).read_bytes())
            else:
                path.unlink()
        if receipt.get('created_version'):
            _remove(Path(plan['tool_copy']))
        _atomic(root / 'receipt.json', json.dumps({'installed': False}).encode())
        return {'code': 'rolled_back'}


def main(argv=None):
    parser = argparse.ArgumentParser(description='仅在独立批准审批包后手动执行')
    parser.add_argument('action', choices=['apply', 'rollback'])
    parser.add_argument('bundle')
    args = parser.parse_args(argv)
    print(json.dumps(globals()[args.action](args.bundle), ensure_ascii=False))
    return 0
