"""两端都比较同一个提交；只读取有变化的普通文本，暂存区保持原样。"""
from contextlib import ExitStack
import difflib
import os
from pathlib import Path
import stat
import subprocess

from tower_app.features.web.core.mirror_mask import mask
from tower_app.features.web.chat.mirror_diff import build, hidden

FILE_LIMIT = 256 * 1024
TOTAL_LIMIT = 8 * 1024 * 1024


def git(root, *args, input=None):
    return subprocess.check_output(["git", "-C", root, *args], timeout=8,
                                   input=input, stderr=subprocess.PIPE, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))


def linked_root(cwd):
    if not cwd or not Path(cwd).is_dir():
        return None
    try:
        root = Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel")).strip()).resolve()
        # git submodules also have a .git file; their git-dir equals their common dir.
        if not (root / ".git").is_file():
            return None
        dirs = git(root, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir").splitlines()
        return root if len(dirs) == 2 and dirs[0] != dirs[1] else None
    except subprocess.CalledProcessError:
        return None


def _text(raw):
    if len(raw) > FILE_LIMIT or b"\0" in raw:
        return None
    try:
        return mask(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return None


def _current(root, name):
    parts = Path(name).parts
    if not parts or Path(name).is_absolute() or ".." in parts:
        return False
    try:
        with ExitStack() as stack:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            parent = os.open(root, flags)
            stack.callback(os.close, parent)
            for segment in parts[:-1]:
                parent = os.open(segment, flags, dir_fd=parent)
                stack.callback(os.close, parent)
            if not stat.S_ISREG(os.stat(parts[-1], dir_fd=parent, follow_symlinks=False).st_mode):
                return False
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return False
                value = _text(stream.read(FILE_LIMIT + 1))
                return False if value is None else value
    except FileNotFoundError:
        return None
    except NotADirectoryError:
        return False


def dirty(root, head):
    root = Path(root).resolve(strict=True)
    tracked = git(root, "diff", "--name-only", "-z", "--no-ext-diff", "--no-textconv", "--no-renames", head, "--")
    new = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    paths = set(os.fsdecode(tracked + new).split("\0")) - {""}
    if len(paths) > 2000:
        raise ValueError("工作区变动文件过多")
    files, total = {}, 0
    for name in paths:
        if hidden(name) or any(part in (".git", "..") for part in Path(name).parts):
            continue
        files[name] = value = _current(root, name)
        total += len(value.encode()) if isinstance(value, str) else 0
        if total > TOTAL_LIMIT:
            raise ValueError("变动文本超限")
    return files


def _committed(root, head, names):
    """按批读取基线。先检查 blob 类型与总字节数，再读取正文。"""
    originals, blobs, sizes = {}, {}, {}
    names = sorted(names)
    for offset in range(0, len(names), 64):
        raw = git(root, "--literal-pathspecs", "ls-tree", "-lz", head, "--", *names[offset:offset + 64])
        for entry in raw.split(b"\0"):
            if not entry:
                continue
            meta, filename = entry.split(b"\t", 1)
            mode, kind, oid, size = meta.split()
            name = os.fsdecode(filename)
            if mode not in (b"100644", b"100755") or kind != b"blob" or int(size) > FILE_LIMIT:
                originals[name] = False
                continue
            blobs.setdefault(oid, []).append(name)
            sizes[oid] = int(size)
    if sum(sizes.values()) > TOTAL_LIMIT:
        raise ValueError("基线文本超限")
    if blobs:
        raw = git(root, "cat-file", "--batch", input=b"\n".join(blobs) + b"\n")
        pos = 0
        for oid, paths in blobs.items():
            end = raw.index(b"\n", pos)
            if raw[pos:end].split() != [oid, b"blob", str(sizes[oid]).encode()]:
                raise ValueError("基线对象已变化")
            pos = end + 1
            text = _text(raw[pos:pos + sizes[oid]])
            pos += sizes[oid] + 1
            originals.update(dict.fromkeys(paths, text if text is not None else False))
    return originals


def finish(root, head, before):
    after = dirty(root, head)
    originals = _committed(root, head, before.keys() ^ after.keys())
    lhs, rhs = {}, {}
    total = 0
    for name in sorted(before.keys() | after.keys()):
        original = originals.get(name)
        a, b = before.get(name, original), after.get(name, original)
        if a is False or b is False or a == b:
            continue
        for target, value in ((lhs, a), (rhs, b)):
            if value is not None:
                total += len(value.encode())
                if total > TOTAL_LIMIT:
                    raise ValueError("对照文本超限")
                target[name] = value
    changes = compare(lhs, rhs)
    for change in changes:
        change["workspace_path"] = str(root / change["file"])
    return changes


def compare(before, after):
    changes = []
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) == after.get(name):
            continue
        old = before.get(name, "").splitlines(keepends=True)
        new = after.get(name, "").splitlines(keepends=True)
        hunks = []
        for tag, i, j, k, end in difflib.SequenceMatcher(None, old, new).get_opcodes():
            if tag == "equal":
                continue
            lines = [["-", line.rstrip("\r\n")] for line in old[i:j]]
            lines.extend(["+", line.rstrip("\r\n")] for line in new[k:end])
            hunks.append({"os": i + 1, "ns": k + 1, "lines": lines})
        if not hunks:
            verb = "新增空文件" if name in after else "删除空文件"
            hunks = [{"os": 0, "ns": 0, "lines": [[" ", verb]]}]
        changes.append(build(name, hunks, new=name not in before))
    return changes
