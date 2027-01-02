"""mirror_git_run.py — 只读 Git 子进程：argv 直传、字面路径、2 秒超时；
stdout 有界读取（patch 读满上限即终止回收），非 0 或权限类警告给可区分原因，绝不降级成"干净"。"""
import os
import selectors
import subprocess
import time

import tower_plugins.git_changes.mirror_git_gate as mirror_git_gate

TIMEOUT, DIFF_CAP, UNTRACKED_CAP = 2, 2 * 1024 * 1024, 1024 * 1024
ERR_CAP = 64 * 1024
NUL = "\0"
ENV = {"GIT_OPTIONAL_LOCKS": "0", "GIT_LITERAL_PATHSPECS": "1"}
# 非 0 退出或扫描不完整时判定的原因；顺序即优先级。
FATAL = (("dubious ownership", "权限或仓库归属异常"), ("permission denied", "权限不足"),
         ("not a git repository", "不是 Git 仓库"), ("could not open directory", "权限不足"))


class GitError(Exception):
    """Git 失败或扫描不完整：error 是人类可读原因，incomplete 表示结果可能缺项。"""

    def __init__(self, error, incomplete=False):
        super().__init__(error)
        self.error, self.incomplete = error, incomplete


def _reason(text):
    low = (text or "").lower()
    for key, msg in FATAL:
        if key in low:
            return msg
    return ""


def _git(root, *args):
    env = {**os.environ, **ENV}
    with mirror_git_gate.slot(root):
        return subprocess.run(["git", "--no-optional-locks", "--literal-pathspecs", *args],
                              cwd=root, timeout=TIMEOUT, capture_output=True, env=env)


def _out(root, *args):
    """rc 非 0 抛 GitError（带可区分原因）；rc 0 但 stderr 报权限/不完整则抛 incomplete。"""
    try:
        r = _git(root, *args)
    except subprocess.TimeoutExpired:
        raise GitError("Git 超时") from None
    except OSError:
        raise GitError("Git 命令失败") from None
    err = r.stderr[:ERR_CAP].decode("utf-8", "replace")
    if r.returncode != 0:
        raise GitError(_reason(err) or "Git 命令失败")
    why = _reason(err.split("warning:")[-1] if "warning:" in err else "")
    if why:
        raise GitError(why, incomplete=True)
    return r.stdout.decode("utf-8", "surrogateescape")


def _probe(root, *args):
    """可选只读探测（仅用于「可能不存在」的查询：空仓库无 HEAD、无 upstream、游离 HEAD 的 branch）。
    rc 0 给 stdout；rc 1 且 stdout/stderr 都空视为「没有」（空仓库/无 upstream）。
    其它任何非 0（含 rc 1 带 stderr、rc 128 未知 fatal）一律抛 GitError，不吞成无数据。
    rc 0 但 stderr 命中 _reason（权限/归属警告）抛 incomplete，与 _out 一致。"""
    try:
        r = _git(root, *args)
    except subprocess.TimeoutExpired:
        raise GitError("Git 超时") from None
    except OSError:
        raise GitError("Git 命令失败") from None
    err = r.stderr[:ERR_CAP].decode("utf-8", "replace")
    if r.returncode == 0:
        why = _reason(err.split("warning:")[-1] if "warning:" in err else "")
        if why:
            raise GitError(why, incomplete=True)
        return r.stdout.decode("utf-8", "surrogateescape")
    if r.returncode == 1 and not r.stdout and not err.strip():
        return ""
    raise GitError(_reason(err) or "Git 命令失败")


def _root(cwd):
    """cwd 所在仓库根；不是仓库抛 GitError。不做任何主树回落。"""
    try:
        r = _git(cwd, "rev-parse", "--show-toplevel")
    except subprocess.TimeoutExpired:
        raise GitError("Git 超时") from None
    except OSError:
        raise GitError("Git 命令失败") from None
    err = r.stderr[:ERR_CAP].decode("utf-8", "replace")
    if r.returncode != 0:
        raise GitError(_reason(err) or "不是 Git 仓库")
    root = r.stdout.decode("utf-8", "surrogateescape").strip()
    if not root:
        raise GitError("不是 Git 仓库")
    return root


def _bounded_diff(root, args, cap):
    """同一总 deadline 内并发读 stdout/stderr；读满 cap+1 或超时即 terminate/kill + reap。
    返回 (bytes[:cap], trunc)；超时抛 subprocess.TimeoutExpired（调用方转 504）。"""
    env = {**os.environ, **ENV}
    p = subprocess.Popen(["git", "--no-optional-locks", "--literal-pathspecs", *args], cwd=root,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    deadline = time.monotonic() + TIMEOUT
    out, err, size, over, timed_out = [], [], 0, False, False
    sel = selectors.DefaultSelector()
    try:
        sel.register(p.stdout, selectors.EVENT_READ, "out")
        sel.register(p.stderr, selectors.EVENT_READ, "err")
        while sel.get_map():
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            for key, _ in sel.select(left):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                if key.data == "out":
                    room = cap + 1 - size
                    out.append(chunk[:room])
                    size += min(len(chunk), room)
                    if len(chunk) >= room:
                        over = True
                        break
                elif sum(map(len, err)) < ERR_CAP:
                    err.append(chunk[:ERR_CAP])
            if over:
                break
    except OSError:
        pass
    finally:
        sel.close()
        _reap(p, over or timed_out, deadline)
    if over:
        return b"".join(out)[:cap], True
    if timed_out:
        raise subprocess.TimeoutExpired("git", TIMEOUT)
    if p.returncode not in (0, None):
        why = _reason(b"".join(err).decode("utf-8", "replace"))
        raise GitError(why, incomplete=True) if why else GitError("Git 命令失败")
    return b"".join(out)[:cap], False


def _reap(p, force, deadline):
    """over/timeout 先 terminate，超 deadline 再 kill；无论如何 wait 回收，并关管道。"""
    if force:
        try:
            p.terminate()
        except OSError:
            pass
    try:
        p.wait(timeout=max(0.1, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        try:
            p.kill()
        except OSError:
            pass
        p.wait()
    for f in (p.stdout, p.stderr):
        try:
            f and f.close()
        except OSError:
            pass
