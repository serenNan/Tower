"""未跟踪新文件的行数，计入会话 Git 摘要的 +N。口径同终端状态栏：只算会话 cwd 之下的文件，
单文件 ≤1MiB、前 8KiB 含 NUL 视为二进制跳过、数换行（末行没换行也算一行）。
不跑 Git：路径取自已有的 status 输出；另限个数与总耗时，超了就停（少算不报错）。"""
import os
import stat
import time

SIZE_CAP, PROBE, MAX_FILES, BUDGET = 1024 * 1024, 8192, 2000, 0.3


def paths(status):
    """mirror_git_state.read_status 的 v1 行（NUL 分隔）-> 未跟踪路径（相对仓库根）。"""
    return [row[3:] for row in status.split("\0") if row.startswith("?? ")]


def _top(cwd):
    """cwd 所在工作树的根（含 .git 的最近上级）；找不到返回 None。"""
    d = os.path.realpath(cwd)
    while not os.path.lexists(os.path.join(d, ".git")):
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up
    return d


def count(cwd, rels):
    top = _top(cwd)
    if not top:
        return 0
    base, total, deadline = os.path.realpath(cwd), 0, time.perf_counter() + BUDGET
    for rel in rels[:MAX_FILES]:
        if time.perf_counter() > deadline:
            break
        full = os.path.join(top, rel)
        if base != top and not full.startswith(base + os.sep):
            continue
        try:
            st = os.lstat(full)
            if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= SIZE_CAP:
                continue
            with open(full, "rb") as f:
                data = f.read(SIZE_CAP + 1)
        except OSError:
            continue
        if not data or b"\0" in data[:PROBE]:
            continue
        total += data.count(b"\n") + (not data.endswith(b"\n"))
    return total
