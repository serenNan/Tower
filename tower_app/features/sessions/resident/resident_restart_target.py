"""常驻台新会话的落点：显式 --worktree 必须解析成同仓库注册的那个 worktree，否则不动旧会话。

原启动参数里带 `--worktree <名字>` 时，Claude 起来的工作目录是 `仓库根/.claude/worktrees/<名字>`，
而 herdr 记录的 agent cwd 还是仓库根；不先把这个落点算清楚，就只能在启动之后发现「新会话工作目录
与原 Claude 不同」，白关一次旧会话（历史现场：部署台连报两次，两次都没重启成）。
"""
import os
import subprocess
from pathlib import Path

WORKTREE_FLAGS = ("--worktree", "-w")
WORKTREES_DIR = Path(".claude") / "worktrees"
GIT_TIMEOUT = 20


def worktree_of(argv):
    """启动参数里的显式 worktree 名；没给返回 ''，给了两次或给成选项就拒。"""
    values, tokens = [], list(argv[1:] if argv else [])
    index = 0
    while index < len(tokens):
        token = tokens[index]
        flag, equals, rest = token.partition("=")
        if flag not in WORKTREE_FLAGS:
            index += 1
            continue
        if equals:
            value = rest
        else:
            index += 1
            value = tokens[index] if index < len(tokens) else ""
        if not value or value.startswith("-"):
            raise ValueError("启动参数里的 worktree 值不明确，不重启")
        values.append(value)
        index += 1
    if len(values) > 1:
        raise ValueError(f"启动参数里 worktree 给了 {len(values)} 次（{'、'.join(values)}），不重启")
    return values[0] if values else ""


def repo_root(cwd):
    """从任何位置回到仓库根：已经是 worktree 目录的按段退回，其余原样。"""
    parts = Path(str(cwd or ""))
    if not parts.is_absolute():
        raise ValueError("拿不到绝对工作目录，没法核准启动落点")
    pieces = parts.parts
    for index in range(len(pieces) - 1, 1, -1):
        if Path(*pieces[index - 2:index]) == WORKTREES_DIR:
            return Path(*pieces[:index - 2])
    return parts


def registered(cwd):
    """仓库实际登记的 worktree 路径集合（realpath）；读不到就抛 ValueError，不猜。

    只执行只读的 `git worktree list`，且只认这个仓库自己的列表：名字对、目录在，
    但 git 里从未登记（手工 mkdir、已 prune、别的仓库同名树）都不算落点。
    """
    root = str(cwd or "")
    try:
        got = subprocess.run(["git", "--no-optional-locks", "worktree", "list", "--porcelain"],
                             cwd=root, capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"问不到 Git 的 worktree 列表（{root}）：{error}，不重启") from error
    if got.returncode:
        detail = (got.stderr or got.stdout or "").strip().splitlines()
        raise ValueError(f"问不到 Git 的 worktree 列表（{root}）："
                         f"{detail[0] if detail else getattr(got, 'returncode', '失败')}，不重启")
    paths = set()
    for line in str(getattr(got, "stdout", "") or "").splitlines():
        if line.startswith("worktree "):
            paths.add(os.path.realpath(line[len("worktree "):].strip()))
    if not paths:
        raise ValueError(f"Git 没给出任何 worktree（{root}），没法核准落点，不重启")
    return paths


def target(argv, cwd):
    """本次启动的工作目录（绝对路径）：没给 worktree 就是原 cwd，给了就必须是同仓库已登记的树。"""
    base = Path(str(cwd or ""))
    name = worktree_of(argv)
    if not name:
        return base
    root = repo_root(base)
    path = Path(name)
    if path.is_absolute():
        path = path.resolve()
    else:
        if len(path.parts) > 1:
            raise ValueError(f"worktree 只接受裸名字或绝对路径，不接受 {name}，不重启")
        path = (root / WORKTREES_DIR / path).resolve()
    if (root / WORKTREES_DIR).resolve() not in path.parents:
        raise ValueError(f"worktree 落点 {path} 不在仓库 {root} 的 {WORKTREES_DIR} 下，不重启")
    if path.name in {"", ".", ".."}:
        raise ValueError(f"worktree 落点不明确（{name}），不重启")
    # 路径对只是必要条件：还得是这个仓库 git 里真实登记的那棵树。
    if str(path) not in registered(root):
        raise ValueError(f"worktree 落点 {path} 未登记在 {root} 的 git worktree 列表里，不重启")
    return path


def verify(argv, cwd, actual):
    """新会话实际目录 -> 与核准落点一致则返回该落点，不一致抛错（含期望与实测）。"""
    want = target(argv, cwd)
    got = str(actual or "")
    if not got or os.path.normpath(got) != os.path.normpath(str(want)):
        raise ValueError(f"新会话工作目录不是核准的落点：期望 {want}，实测 {got or '空'}")
    return want
