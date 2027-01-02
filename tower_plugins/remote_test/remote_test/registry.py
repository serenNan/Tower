"""显式审批的项目与 Windows 执行环境；从不自动登记。"""
import json
import os
import subprocess
from pathlib import Path


class RegistryError(ValueError):
    def __init__(self, message, code='unregistered_project'):
        super().__init__(message)
        self.code = code


def git(repo, *args):
    try:
        return subprocess.check_output(
            ['git', '--no-optional-locks', '-C', str(repo), *args],
            stderr=subprocess.PIPE).decode('utf-8').strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RegistryError('不是可用的 Git 工作树') from exc


def _load(path):
    path = Path(path or os.environ.get(
        'TOWER_REMOTE_TEST_REGISTRY', '~/.config/tower/remote-test/registry.json')).expanduser()
    if path.is_dir():
        path /= 'registry.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if data['schema'] != 1 or not isinstance(data['projects'], list):
            raise ValueError('schema')
        return data['projects']
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RegistryError('注册表缺失或无效') from exc


def _profile(entry, rows):
    value = entry.get('profile')
    if (not isinstance(value, dict) or not isinstance(value.get('profile_id'), str)
            or not isinstance(value.get('revision'), (str, int))
            or not isinstance(value.get('allowlists'), dict)
            or not isinstance(value.get('plugins', []), list)
            or not isinstance(value.get('tools', {}), dict)
            or not isinstance(value.get('dependencies', {}), dict)):
        raise RegistryError('未批准或无效的 profile', 'unsupported_environment')
    if sum(isinstance(p.get('profile'), dict) and p['profile'].get('profile_id') == value['profile_id'] for p in rows) != 1:
        raise RegistryError('同一套执行环境只能归一个项目', 'unsupported_environment')
    return dict(value)


def profile(project_id, root=None):
    rows = _load(root)
    matches = [p for p in rows if p.get('project_id') == project_id]
    if len(matches) != 1:
        raise RegistryError('Windows 项目未独立批准')
    return _profile(matches[0], rows)


def resolve(repo, registry_path=None):
    if not isinstance(repo, (str, Path)) or not str(repo) or not Path(repo).is_absolute():
        raise RegistryError('repo 必须显式传绝对路径', 'invalid_request')
    root = Path(repo).resolve()
    if Path(git(root, 'rev-parse', '--show-toplevel')).resolve() != root:
        raise RegistryError('repo 必须等于真实工作树根', 'invalid_request')
    common = Path(git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')).resolve()
    rows = _load(registry_path)
    matches = [p for p in rows
               if Path(p.get('common_dir', '')).expanduser().resolve() == common]
    if len(matches) != 1:
        raise RegistryError('Git common-dir 未注册')
    entry = matches[0]
    trees = git(root, 'worktree', 'list', '--porcelain', '-z').split('\0')
    if root not in {Path(t[9:]).resolve() for t in trees if t.startswith('worktree ')}:
        raise RegistryError('不是真实登记的 Git worktree')
    parents = [Path(p).expanduser().resolve() for p in entry.get('allowed_worktree_parents', [])]
    if not any(root.is_relative_to(p) for p in parents):
        raise RegistryError('worktree 不在获批祖先目录内')
    approved = _profile(entry, rows)
    return {**entry, 'repo_root': str(root), 'common_dir': str(common),
            'profile': approved, 'profile_id': approved['profile_id'],
            'profile_revision': approved['revision'], 'allowlists': approved['allowlists']}


def check_environment(approved, versions, tools):
    """调用者提供实测版本/工具表；只验证，不安装、不导入项目。"""
    for package, required in approved.get('dependencies', {}).items():
        if versions.get(package) != required:
            raise RegistryError(f'依赖缺失或版本不符: {package}', 'unsupported_environment')
    for name, required in approved.get('tools', {}).items():
        if tools.get(name) != required:
            raise RegistryError(f'工具缺失或版本不符: {name}', 'unsupported_environment')
    for plugin in approved.get('plugins', []):
        name = plugin if isinstance(plugin, str) else plugin.get('module')
        if name not in versions:
            raise RegistryError(f'插件未验证: {name}', 'unsupported_environment')
    return approved
