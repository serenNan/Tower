"""跨平台的受控输入路径与类型白名单。"""
import os
import re
import stat
from pathlib import Path, PurePosixPath

MAX_FILES = 10000
MAX_BYTES = 64 * 1024 * 1024
KINDS = {'test', 'source', 'config', 'fixture'}
CONFIGS = {'pytest.ini', 'pyproject.toml', 'setup.cfg', 'tox.ini'}
CONTROLLER_NAMESPACE = '_tower_remote_test_controller_v2'


class ManifestError(ValueError):
    def __init__(self, message, code='invalid_request'):
        super().__init__(message)
        self.code = code


def name(value):
    if not isinstance(value, str) or not value or '\\' in value:
        raise ManifestError('非法 POSIX 相对路径')
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value:
        raise ManifestError('路径必须规范且相对')
    for part in path.parts:
        stem = part.split('.')[0].upper()
        if (part in {'.', '..'} or part.startswith('.') or part.endswith((' ', '.'))
                or re.search(r'[<>:"|?*\x00-\x1f]', part)
                or stem in {'CON', 'PRN', 'AUX', 'NUL', *[f'COM{i}' for i in range(1, 10)],
                            *[f'LPT{i}' for i in range(1, 10)]}
                or re.search(r'(^|[_.-])(secret|credential|password|account|token|key)([_.-]|$)',
                             part, re.I)):
            raise ManifestError(f'秘密/隐藏/Windows 非法名称: {value}')
    return path


def approved(path, kind, allowlists):
    path = name(path)
    if kind not in KINDS:
        raise ManifestError('非法输入类别')
    if (path.suffix.casefold() == '.py'
            and (path.stem.casefold() == CONTROLLER_NAMESPACE
                 or any(part.casefold() == CONTROLLER_NAMESPACE for part in path.parts[:-1]))):
        raise ManifestError(f'{CONTROLLER_NAMESPACE} 是控制器保留的 Python 命名空间；当前项目不兼容',
                            'unsupported_environment')
    rule = allowlists.get(kind, [])
    if kind == 'config':
        allowed = str(path) in rule and path.name in CONFIGS
    else:
        prefixes = rule.get('paths', []) if isinstance(rule, dict) else rule
        allowed = any(path == name(p) or name(p) in path.parents for p in prefixes)
        extensions = rule.get('extensions', []) if isinstance(rule, dict) else ['.py']
        allowed = allowed and path.suffix.lower() in extensions
    if not allowed:
        raise ManifestError(f'未批准的 {kind} 文件: {path}')
    return str(path)


def regular(root, rel):
    path = root / rel
    for parent in [path, *path.parents]:
        if parent == root.parent:
            break
        info = parent.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ManifestError('拒绝链接或重解析点')
    if not path.resolve().is_relative_to(root) or not path.is_file():
        raise ManifestError('输入必须是仓库内普通文件')
    return path


def expand(root, selections, project):
    selections = {k: list(v) for k, v in selections.items()}
    files, folded = {}, set()
    for kind, values in selections.items():
        if kind not in KINDS or not isinstance(values, list):
            raise ManifestError('输入分类无效')
        for selected in values:
            rel = name(selected)
            path = root / str(rel)
            if not path.exists():
                raise ManifestError(f'输入不存在: {rel}')
            if path.is_symlink():
                raise ManifestError('拒绝链接')
            candidates = sorted(path.rglob('*')) if path.is_dir() else [path]
            for candidate in candidates:
                if getattr(candidate.lstat(), 'st_file_attributes', 0) & 0x400:
                    raise ManifestError('拒绝重解析点')
                if candidate.is_dir() and not candidate.is_symlink():
                    continue
                value = candidate.relative_to(root).as_posix()
                regular(root, value)
                approved(value, kind, project['allowlists'])
                if value.casefold() in folded:
                    raise ManifestError('重复或 Windows 大小写冲突')
                files[value] = kind
                folded.add(value.casefold())
    for kind, values in project.get('profile', {}).get('required_files', {}).items():
        for value in values:
            value = approved(value, kind, project['allowlists'])
            regular(root, value)
            if value in files:
                if files[value] != kind:
                    raise ManifestError('必需文件类别冲突')
                continue
            if value.casefold() in folded:
                raise ManifestError('必需文件 Windows 名称冲突')
            files[value] = kind
            folded.add(value.casefold())
    if not files or len(files) > MAX_FILES:
        raise ManifestError('输入为空或超过 10000 文件')
    return files
