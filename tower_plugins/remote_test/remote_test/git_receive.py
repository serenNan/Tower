"""git 模式接收（Windows）：校验载荷 → 导入镜像 → 独立检出 → 打补丁 → 放未跟踪文件。"""
import hashlib
import re
import shutil
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from .manifest import digest
from .manifest_paths import name

MAX_BYTES = 512 * 1024 * 1024
KEEP_HEADS = 20
SHA = re.compile(r'[0-9a-f]{40}')


class GitReceiveError(ValueError):
    def __init__(self, message, code='invalid_request'):
        super().__init__(message)
        self.code = code


def _run(args, **kw):
    """GUI(pythonw) 里起 git 不弹控制台窗口。"""
    return subprocess.run(args, capture_output=True,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), **kw)


def _git(*args, cwd=None):
    run = _run(['git', *args], cwd=cwd)
    if run.returncode:
        raise GitReceiveError(f'git {args[2] if args[0] == "--git-dir" else args[0]} 失败: '
                              + run.stderr.decode('utf-8', 'replace')[:300], 'runner_error')
    return run.stdout.decode('utf-8', 'replace').strip()


def mirror(state, project_id):
    path = Path(state) / 'repos' / (project_id + '.git')
    if not (path / 'HEAD').exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        _git('init', '--bare', '-q', str(path))
        _git('--git-dir', str(path), 'config', 'core.autocrlf', 'false')
    return path


def heads(state):
    """{project_id: [commit…]}：镜像已有的提交，供 Mac 做增量基线。"""
    found = {}
    for repo in sorted((Path(state) / 'repos').glob('*.git')):
        out = _run(['git', '--git-dir', str(repo), 'for-each-ref', '--sort=-committerdate',
                    '--format=%(objectname)', 'refs/remote-test/'])
        found[repo.name[:-4]] = out.stdout.decode().split()
    return found


def _verify(archive, manifest, archive_digest, identity_digest, content_digest):
    data = Path(archive).read_bytes()
    if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != archive_digest:
        raise GitReceiveError('载荷摘要不符', 'identity_mismatch')
    if digest(manifest) != identity_digest or digest(manifest['files']) != content_digest:
        raise GitReceiveError('manifest 摘要不符', 'identity_mismatch')
    if not SHA.fullmatch(manifest.get('head', '')):
        raise GitReceiveError('head 非法')
    expected = {f['path']: f for f in manifest['files']}
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        if sorted(i.filename for i in infos) != sorted(expected):
            raise GitReceiveError('载荷文件清单不符', 'identity_mismatch')
        for info in infos:
            rel = info.filename
            if rel not in ('head.bundle', 'changes.patch'):
                if not rel.startswith('untracked/'):
                    raise GitReceiveError('载荷含非法条目')
                name(rel[len('untracked/'):])
            body = z.read(info)
            if hashlib.sha256(body).hexdigest() != expected[rel]['sha256']:
                raise GitReceiveError('载荷条目摘要不符', 'identity_mismatch')


def _import(repo, unpack, head):
    bundle = unpack / 'head.bundle'
    if bundle.exists():
        run = _run(['git', '--git-dir', str(repo), 'bundle', 'verify', str(bundle)])
        if run.returncode:
            raise GitReceiveError('镜像缺增量基线，需全量重发', 'bundle_base_missing')
        _git('--git-dir', str(repo), 'fetch', '-q', str(bundle), f'HEAD:refs/remote-test/{head}')
    elif _run(['git', '--git-dir', str(repo), 'cat-file', '-e', head + '^{commit}']).returncode:
        raise GitReceiveError('镜像没有该提交，需全量重发', 'bundle_base_missing')
    else:
        _git('--git-dir', str(repo), 'update-ref', f'refs/remote-test/{head}', head)
    others = [h for h in heads(repo.parent.parent).get(repo.name[:-4], []) if h != head]
    for old in others[KEEP_HEADS - 1:]:
        _git('--git-dir', str(repo), 'update-ref', '-d', f'refs/remote-test/{old}')


def prune(state, project_id):
    """检出目录被删后清镜像里的 worktree 元数据。"""
    repo = Path(state) / 'repos' / (project_id + '.git')
    if (repo / 'HEAD').exists():
        try:
            _run(['git', '--git-dir', str(repo), 'worktree', 'prune'])
        except OSError:
            pass


def receive(state, archive, request, rid):
    """返回检出目录 runs/<rid>/src；调用方负责删 runs/<rid> 与 incoming/unpack-<rid>。"""
    state, manifest = Path(state), request['manifest']
    _verify(archive, manifest, request['archive_digest'], request['identity_digest'],
            request['content_digest'])
    unpack = state / 'incoming' / ('unpack-' + rid)
    shutil.rmtree(unpack, ignore_errors=True)
    unpack.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(unpack)
    repo = mirror(state, request['project_id'])
    _import(repo, unpack, manifest['head'])
    _git('--git-dir', str(repo), 'worktree', 'prune')
    source = state / 'runs' / rid / 'src'
    source.parent.mkdir(parents=True, exist_ok=True)
    _git('--git-dir', str(repo), 'worktree', 'add', '-q', '--detach', str(source), manifest['head'])
    patch = unpack / 'changes.patch'
    if patch.stat().st_size:
        _git('apply', '--binary', '--whitespace=nowarn', str(patch), cwd=source)
    extra = unpack / 'untracked'
    if extra.is_dir():
        for file in extra.rglob('*'):
            if file.is_file():
                rel = PurePosixPath(file.relative_to(extra).as_posix())
                dest = source / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, dest)
    return source
