"""git 模式派测载荷（Mac）：增量 bundle + 未提交补丁 + 未忽略的未跟踪文件。"""
import hashlib
import subprocess
import zipfile
from pathlib import Path

from .manifest import digest
from .manifest_paths import ManifestError, name

MAX_BYTES = 512 * 1024 * 1024
MAX_UNTRACKED = 8 * 1024 * 1024


def _git(root, *args, text=True):
    try:
        out = subprocess.run(['git', '--no-optional-locks', '-C', str(root), *args],
                             check=True, capture_output=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        stderr = getattr(exc, 'stderr', b'') or b''
        raise ManifestError(f'git {args[0]} 失败: {stderr.decode("utf-8", "replace")[:200]}') from exc
    return out.decode('utf-8').strip() if text else out


def untracked(root):
    """未被 .gitignore 忽略的未跟踪文件；命中敏感/非法名或超限整单拒绝，不静默丢。"""
    raw = _git(root, 'ls-files', '--others', '--exclude-standard', '-z', text=False)
    paths = [p for p in raw.decode('utf-8', 'surrogateescape').split('\0') if p]
    bad, files = [], []
    for rel in sorted(paths):
        try:
            name(rel)
            rel.encode('utf-8')
        except (ManifestError, UnicodeEncodeError):
            bad.append(rel)
            continue
        path = Path(root) / rel
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_UNTRACKED:
            bad.append(rel)
            continue
        files.append(rel)
    if bad:
        raise ManifestError('未跟踪文件不能同步（加进 .gitignore、删掉或提交后再派）: '
                            + ', '.join(bad[:10]), 'untracked_rejected')
    return files


def _entry(output, arcname, data, entries):
    info = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED if arcname.endswith('.bundle') else zipfile.ZIP_DEFLATED
    output.writestr(info, data)
    entries.append({'path': arcname, 'kind': 'git', 'size': len(data),
                    'sha256': hashlib.sha256(data).hexdigest()})


def build(repo, project, staging, test, heads):
    root, staging = Path(repo).resolve(), Path(staging)
    if str(root) != project['repo_root']:
        raise ManifestError('repo 与注册身份不符')
    target = test.split('::')[0]
    if not (root / target).is_file():
        raise ManifestError(f'测试文件不存在: {target}')
    head = _git(root, 'rev-parse', 'HEAD')
    bases = [h for h in heads if subprocess.run(
        ['git', '-C', str(root), 'cat-file', '-e', h + '^{commit}'], capture_output=True).returncode == 0]
    extra = untracked(root)
    staging.mkdir(parents=True, exist_ok=True)
    archive, entries = staging / 'source.zip', []
    try:
        with zipfile.ZipFile(archive, 'w') as output:
            if not any(subprocess.run(['git', '-C', str(root), 'merge-base', '--is-ancestor', head, b],
                                      capture_output=True).returncode == 0 for b in bases):
                bundle = staging / 'head.bundle'
                _git(root, 'bundle', 'create', str(bundle), 'HEAD', *(['--not', *bases] if bases else []))
                _entry(output, 'head.bundle', bundle.read_bytes(), entries)
                bundle.unlink()
            _entry(output, 'changes.patch', _git(root, 'diff', '--binary', '--no-ext-diff', '--no-textconv',
                                                    '--no-color', '--src-prefix=a/', '--dst-prefix=b/',
                                                    'HEAD', text=False), entries)
            for rel in extra:
                _entry(output, 'untracked/' + rel, (root / rel).read_bytes(), entries)
        if archive.stat().st_size > MAX_BYTES:
            raise ManifestError('git 载荷超过 512 MiB')
        if _git(root, 'rev-parse', 'HEAD') != head:
            raise ManifestError('source_changed: 打包中 HEAD 变化', 'source_changed')
        identity = {'schema': 1, 'tool_protocol': 2, 'transport': 'git',
                    'project_id': project['project_id'], 'repo_root': str(root),
                    'common_dir': project['common_dir'], 'head': head, 'git_bases': bases,
                    'dirty_counts': {'untracked': len(extra)}, 'files': entries,
                    'profile_id': project['profile_id'], 'profile_revision': project['profile_revision'],
                    'test': test, 'config_set': []}
        return {'manifest': identity, 'content_digest': digest(entries),
                'identity_digest': digest(identity),
                'archive_digest': hashlib.sha256(archive.read_bytes()).hexdigest(),
                'archive_path': archive}
    except BaseException:
        archive.unlink(missing_ok=True)
        raise
