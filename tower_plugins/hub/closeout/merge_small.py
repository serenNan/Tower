#!/usr/bin/env python3
"""SMALL本地合并事务；不推送、不部署。退出2分档、3锁、4前置、5脏路径、6冲突、7测试、8其他失败。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
from contextlib import contextmanager
import fcntl
from pathlib import Path
import subprocess
import tempfile
import time

from tower_app.features.web.core import fail_log
import tower_plugins.hub.closeout.merge_gate as gate
import tower_plugins.hub.closeout.merge_small_tests as tests


class Failure(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def git(repo, *args, index=None):
    env = os.environ.copy()
    if index is not None:
        env['GIT_INDEX_FILE'] = str(index)
    p = subprocess.run(['git', '--literal-pathspecs', '-C', str(repo), *args],
                       env=env, capture_output=True, timeout=120)
    if p.returncode:
        raise RuntimeError(p.stderr.decode('utf-8', 'replace').strip() or f'git退出{p.returncode}')
    return p.stdout


def text(repo, *args, index=None):
    return os.fsdecode(git(repo, *args, index=index)).strip()


@contextmanager
def locked(path, timeout):
    with path.open('a') as lock:
        until = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = until - time.monotonic()
                if remaining <= 0:
                    raise Failure(3, '合并锁等待超时')
                time.sleep(min(0.1, remaining))
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def gate_entries(repo, base, branch, light_ok=False):
    try:
        start, target = [os.fsdecode(gate.git(repo, 'rev-parse', '--verify', '--end-of-options',
                         'refs/heads/' + ref)).strip() for ref in (base, branch)]
        entries = gate.changes(repo, start, target)
        reasons = gate.classify(entries, gate.load_config(repo), light_ok)
    except Exception as ex:
        raise Failure(2, '出错：' + str(ex)) from ex
    if reasons:
        raise Failure(2, '；'.join(reasons))
    return entries, start, target


def dirty_paths(repo):
    tokens = iter(git(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all').split(b'\0'))
    paths = set()
    for token in tokens:
        if not token:
            continue
        paths.add(os.fsdecode(token[3:]))
        if b'R' in token[:2] or b'C' in token[:2]:
            paths.add(os.fsdecode(next(tokens)))
    return paths


def target_worktree(repo, branch, requested=None):
    found = []
    for block in git(repo, 'worktree', 'list', '--porcelain', '-z').split(b'\0\0'):
        fields = dict(os.fsdecode(item).partition(' ')[::2] for item in block.split(b'\0') if item)
        if fields.get('branch') == 'refs/heads/' + branch:
            if 'locked' in fields or 'prunable' in fields:
                raise Failure(4, '目标worktree已锁定或不可用')
            found.append(Path(fields['worktree']).resolve())
    if len(found) > 1 or (requested and (not found or Path(requested).resolve() != found[0])):
        raise Failure(4, 'worktree参数与目标分支不匹配')
    wt = found[0] if found else None
    if wt and (wt == repo or dirty_paths(wt)):
        raise Failure(4, '目标worktree有未提交内容或就是主树，未删除')
    if wt:
        ignored = [os.fsdecode(p) for p in git(wt, 'ls-files', '--others', '--ignored', '--exclude-standard', '-z').split(b'\0') if p]
        valuable = [p for p in ignored if not {'__pycache__', '.pytest_cache'}.intersection(Path(p).parts)
                    and not (p == 'openspec' and gate.is_plans_link(wt, repo))]
        if valuable:
            raise Failure(4, 'worktree含被忽略的用户文件，先移出：' + gate.listed(valuable[:5]))
    return wt


def in_progress(repo):
    return any(Path(text(repo, 'rev-parse', '--path-format=absolute', '--git-path', name)).exists()
               for name in ('CHERRY_PICK_HEAD', 'MERGE_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer'))


def preflight(repo, args, entries, start, target):
    if (text(repo, 'branch', '--show-current') != args.base or args.branch == args.base
            or text(repo, 'rev-parse', 'HEAD') != start):
        raise Failure(4, '主仓库当前分支必须是base，且目标分支不能是base')
    if in_progress(repo):
        raise Failure(4, '主仓库已有未完成Git操作')
    try:
        current = text(repo, 'rev-parse', '--verify', 'refs/heads/' + args.branch)
    except Exception as ex:
        raise Failure(4, '目标必须是本地分支') from ex
    if current != target:
        raise Failure(4, '目标分支在分档后有新提交，请重新判档')
    wt = target_worktree(repo, args.branch, args.worktree)
    changed = {p for _, names in entries for p in names}
    plans = set()
    if gate.is_plans_link(repo, repo):  # 合进来会把链接顶成真目录，方案又回到要公开的仓库；逐个提交看，加了又删的也算
        plans = {p for p in text(repo, 'log', '-m', '--no-renames', '--format=', '--name-only', f'{start}..{target}', '--', 'openspec').splitlines() if p}
    if plans:
        raise Failure(4, '方案文档已移到私有目录（主仓库 openspec 指着的地方），先把这些挪过去，再改写提交去掉（只补一个删除提交不行）：' + gate.listed(plans))
    overlap = {p for p in dirty_paths(repo) if any(p == q or p.startswith(q + '/') or q.startswith(p + '/') for q in changed)}
    if overlap:
        raise Failure(5, '脏文件重叠：' + gate.listed(overlap))
    return target, wt, sorted(changed)


def sync_index(repo, revision, paths):
    if paths:
        git(repo, 'reset', '--quiet', revision, '--', *paths)


def rollback(repo, start, index, paths, expected):
    # 同一临时索引abort/reset，真实索引只恢复本次路径，保留他人暂存层次。
    if expected and text(repo, 'rev-parse', 'HEAD') != expected:
        raise RuntimeError('主树HEAD已被其他进程推进，保留现场，不回退他人提交')
    cherry = Path(text(repo, 'rev-parse', '--path-format=absolute', '--git-path', 'CHERRY_PICK_HEAD'))
    sequence = Path(text(repo, 'rev-parse', '--path-format=absolute', '--git-path', 'sequencer'))
    if cherry.exists() or sequence.exists():
        git(repo, 'cherry-pick', '--abort', index=index)
    git(repo, 'reset', '--keep', start, index=index)
    sync_index(repo, start, paths)


def close_idle_codex():
    # 合并已完成，清理空闲 Codex pane 失败不影响退出码。
    try:
        script = Path(__file__).with_name('close_idle_codex.py')
        subprocess.run([sys.executable, str(script), '--apply'], timeout=30, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        fail_log.note()


def cleanup(repo, branch, wt, expected):
    if text(repo, 'rev-parse', 'refs/heads/' + branch) != expected:
        raise RuntimeError('目标分支在合并期间有新提交，未删除')
    if wt:
        if dirty_paths(wt):
            raise RuntimeError('目标worktree在合并期间有新内容，未删除')
        git(repo, 'worktree', 'remove', str(wt))
    # CAS删除，避免把检查后新增的提交一起删掉。
    git(repo, 'update-ref', '-d', 'refs/heads/' + branch, expected)


def merge(repo, args, entries, start, target):
    target, wt, paths = preflight(repo, args, entries, start, target)
    commits = text(repo, 'rev-list', '--reverse', '--topo-order', start + '..' + target).split()
    with tempfile.TemporaryDirectory(prefix='merge-small-') as tmp:
        index = Path(tmp) / 'index'
        git(repo, 'read-tree', start, index=index)
        picked = None
        try:
            if commits:
                try:
                    git(repo, 'cherry-pick', *commits, index=index)
                except Exception as ex:
                    raise Failure(6, 'cherry-pick失败：' + str(ex)) from ex
            picked = text(repo, 'rev-parse', 'HEAD')
            sync_index(repo, picked, paths)
            try:
                passed = tests.run(repo, entries, light_ok=args.light_ok)
            except Exception as ex:
                raise Failure(7, '测试失败：' + str(ex)) from ex
            head = text(repo, 'rev-parse', 'HEAD')
            if head != picked:
                raise Failure(8, '测试期间主树HEAD被其他进程推进，停止清理')
            if target_worktree(repo, args.branch, args.worktree) != wt:
                raise Failure(8, '目标worktree注册状态已变化，停止清理')
            cleanup(repo, args.branch, wt, target)
        except BaseException as ex:
            try:
                rollback(repo, start, index, paths, picked)
            except Exception as back:
                raise Failure(8, f'回滚失败，合前HEAD={start}；{back}；原错误：{ex}') from back
            raise
    return head, len(commits), passed


BIG_HINT = ('提示：大改动不合，内部审过后立刻 SendMessage 部署台（个人分类线自己按个人总管规则自合）发 '
            '`#N 标题 · 待合 <分支> <sha> · 基于 <base> · 改动统计 · 测试跑了什么 · 内部审核结论 · 有无迁移/接口变化`，'
            'AWAITING 写「待合，已交部署台 <分支> <sha>」；个人分类线：纯原生壳/文档且改动小可加 --light-ok')


def main(argv=None):
    parser = gate.Parser(description=__doc__)
    for name in ('repo', 'branch'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--base', default='main')
    parser.add_argument('--worktree')
    parser.add_argument('--light-ok', action='store_true')
    parser.add_argument('--lock-timeout', type=float, default=600)
    try:
        args = parser.parse_args(argv)
        repo = Path(os.fsdecode(gate.git(args.repo, 'rev-parse', '--show-toplevel')).removesuffix('\n')).resolve()
        gate_entries(repo, args.base, args.branch, args.light_ok)
    except Exception as ex:
        print('BIG ' + ' '.join(str(ex).split()) + '\n' + BIG_HINT)
        return 2
    try:
        if not 0 <= args.lock_timeout <= 600:
            raise Failure(3, '锁等待秒数须在0至600之间')
        common = Path(text(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir'))
        with locked(common / 'merge_small.lock', args.lock_timeout):
            entries, start, target = gate_entries(repo, args.base, args.branch, args.light_ok)
            head, count, passed = merge(repo, args, entries, start, target)
    except Exception as ex:
        code = ex.code if isinstance(ex, Failure) else 8
        if code != 2:  # 2 是改动太大、按规矩不合，不是出错
            fail_log.note(f'{repo.name} 没合成，退出码 {code}')
        print(('BIG ' if code == 2 else 'ERROR ') + ' '.join(str(ex).split()) + ('\n' + BIG_HINT if code == 2 else ''))
        return code
    print(f'MERGED {head} {count} tests={passed}')
    close_idle_codex()
    return 0


if __name__ == '__main__':
    fail_log.watch()
    sys.exit(main())
