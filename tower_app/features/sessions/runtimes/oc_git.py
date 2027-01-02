"""oc 的 git 查询、worktree 判断和工作树指纹。"""
import hashlib, subprocess, sys
from pathlib import Path

def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False).stdout


def repo_root(cwd):
    root = git(cwd, "rev-parse", "--show-toplevel").strip()
    if not root:
        sys.exit(f"oc: {cwd} 不是 git 仓库")
    return Path(root)


def is_linked_worktree(root):
    gd, common = (git(root, "rev-parse", "--path-format=absolute", a).strip() for a in ("--git-dir", "--git-common-dir"))
    return bool(gd) and gd != common


def fingerprint(root):
    """HEAD + porcelain + 改动内容 + 未跟踪文件 size/mtime。"""
    h = hashlib.sha256(git(root, "status", "--porcelain").encode())
    h.update(git(root, "rev-parse", "HEAD").encode())
    h.update(git(root, "diff", "HEAD", "--binary").encode())
    for f in git(root, "ls-files", "-o", "--exclude-standard").splitlines():
        try:
            st = (root / f).stat(); h.update(f"{f}:{st.st_size}:{st.st_mtime_ns}".encode())
        except OSError:
            h.update(f.encode())
    return h.hexdigest()[:12]


def changed_files(before, after):
    return sorted(set(after.splitlines()) - set(before.splitlines()))

