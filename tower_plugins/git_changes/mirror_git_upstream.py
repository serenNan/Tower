"""只读取上游信息（不 fetch）：分支名 / 领先 / 落后，用本地已有的远端引用。

没有配置上游（或 Git 报错）返回 None，界面显示「无上游」，绝不显示成 0/0。"""
import subprocess

from tower_plugins.git_changes.mirror_git_run import GitError, _git, _out


def read(root):
    """-> {name, ahead, behind} 或 None；只读本地引用，不发网络请求。"""
    try:
        name = _out(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}").strip()
    except (GitError, OSError, subprocess.SubprocessError):
        return None
    if not name:
        return None
    try:
        out = _out(root, "rev-list", "--left-right", "--count", "@{upstream}...HEAD").split()
    except (GitError, OSError, subprocess.SubprocessError):
        return None
    if len(out) != 2 or not all(x.isdigit() for x in out):
        return None
    behind, ahead = int(out[0]), int(out[1])
    return {"name": name, "ahead": ahead, "behind": behind}


def attach(listed, root):
    """把上游信息塞进列表（缓存命中时也能带上）；每份快照只查一次，查出「无上游」也记住，不再每次重查。"""
    if "upstream" not in listed:
        listed["upstream"] = read(root)
    return listed
