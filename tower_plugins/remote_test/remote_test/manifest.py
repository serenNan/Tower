"""字节来源快照。双遍检测通常竞态，不保证跨文件原子时刻。"""
import hashlib
import json
import os
import zipfile
from pathlib import Path

from .manifest_paths import MAX_BYTES, ManifestError, expand, regular
from .pytest_config import select as select_config
from .registry import git


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _signature(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read_raw(root, rel):
    path = regular(root, rel)
    before = path.stat()
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        data = stream.read(MAX_BYTES + 1)
        after = os.fstat(stream.fileno())
    if len(data) > MAX_BYTES or not (_signature(before) == _signature(opened) ==
                                    _signature(after) == _signature(path.stat())):
        raise ManifestError('source_changed: 读取中源码变化', 'source_changed')
    return data


def _read(root, rel):
    try:
        return _read_raw(root, rel)
    except OSError as exc:
        raise ManifestError(f'source_changed: {exc}', 'source_changed') from exc


def _required(root, files, test, profile=None):
    if not isinstance(test, str) or test.split('::')[0] not in files:
        raise ManifestError('test 必须是 manifest 内 pytest 文件/nodeid')
    target = test.split('::')[0]
    if files[target] != 'test' or not target.endswith('.py'):
        raise ManifestError('测试目标未按 test 分类')
    for rel in files:
        parent = Path(rel).parent
        for directory in [parent, *parent.parents]:
            for needed in ('conftest.py', '__init__.py'):
                candidate = (directory / needed).as_posix()
                if (root / candidate).exists() and candidate not in files:
                    raise ManifestError(f'缺少必要输入: {candidate}')
            if directory == Path('.'):
                break
    select_config(root, profile, files=[path for path, kind in files.items() if kind == 'config'])


def _dirty(root, files):
    tracked = git(root, 'diff', '--name-only', '-z', 'HEAD').split('\0')
    untracked = git(root, 'ls-files', '--others', '--exclude-standard', '-z').split('\0')
    return ({'tracked': len([p for p in tracked if p]),
             'untracked': len([p for p in untracked if p])},
            sorted(set(files).intersection(tracked + untracked)))


def verify_source(bundle, repo, selections, project):
    root = Path(repo).resolve()
    try:
        files = expand(root, selections, project)
        expected = bundle['manifest']
        _required(root, files, expected['test'], project.get('profile'))
        if git(root, 'rev-parse', 'HEAD') != expected['head']:
            raise ManifestError('HEAD changed')
        if files != {f['path']: f['kind'] for f in expected['files']}:
            raise ManifestError('selection changed')
        for item in expected['files']:
            if _signature(regular(root, item['path']).stat()) != bundle['_source_identities'][item['path']]:
                raise ManifestError('path identity changed')
            data = _read(root, item['path'])
            if len(data) != item['size'] or hashlib.sha256(data).hexdigest() != item['sha256']:
                raise ManifestError('bytes changed')
        if (git(root, 'rev-parse', 'HEAD') != expected['head']
                or expand(root, selections, project) != files):
            raise ManifestError('HEAD or selection changed during verification')
    except (OSError, ValueError) as exc:
        raise ManifestError(f'source_changed: {exc}', 'source_changed') from exc


def build(repo, selections, project, staging, test=None):
    root, staging = Path(repo).resolve(), Path(staging)
    if str(root) != project['repo_root']:
        raise ManifestError('repo 与注册身份不符')
    files = expand(root, selections, project)
    _required(root, files, test, project.get('profile'))
    head = git(root, 'rev-parse', 'HEAD')
    staging.mkdir(parents=True, exist_ok=True)
    copied, total, identities = [], 0, {}
    archive = staging / 'source.zip'
    try:
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
            for rel, kind in sorted(files.items()):
                data = _read(root, rel)
                identities[rel] = _signature(regular(root, rel).stat())
                total += len(data)
                if total > MAX_BYTES:
                    raise ManifestError('解压总量超过 64 MiB')
                copied.append({'path': rel, 'kind': kind, 'size': len(data),
                               'sha256': hashlib.sha256(data).hexdigest()})
                info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                output.writestr(info, data)
        if archive.stat().st_size > MAX_BYTES:
            raise ManifestError('压缩包超过 64 MiB')
        counts, intersection = _dirty(root, files)
        identity = {'schema': 1, 'tool_protocol': 2, 'project_id': project['project_id'],
                    'repo_root': str(root), 'common_dir': project['common_dir'], 'head': head,
                    'dirty_counts': counts, 'dirty_manifest_intersection': intersection,
                    'files': copied, 'profile_id': project['profile_id'],
                    'profile_revision': project['profile_revision'], 'test': test,
                    'config_set': [f['path'] for f in copied if f['kind'] == 'config']}
        bundle = {'manifest': identity, 'content_digest': digest(copied),
                  'identity_digest': digest(identity),
                  'archive_digest': hashlib.sha256(archive.read_bytes()).hexdigest(),
                  'archive_path': archive, '_source_identities': identities}
        verify_source(bundle, root, selections, project)
        return bundle
    except BaseException:
        archive.unlink(missing_ok=True)
        raise
