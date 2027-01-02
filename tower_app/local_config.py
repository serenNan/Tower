"""本地配置 `.local/tower.env`：个人/环境标识（Telegram 会话号等）的唯一读取入口。

优先级：进程环境变量（变量存在即生效，空串 = 显式停用）> 文件 > 无。代码里不留个人值兜底。
路径可用 TOWER_LOCAL_ENV 覆盖（测试隔离用）；默认 <主仓库>/.local/tower.env，worktree 里截回主仓库。
调用时才读环境变量，不在 import 时算；文件按 (mtime_ns, size) 缓存。
命令行：python3 -m tower_app.local_config get KEY（缺键退出 3，给 sh 以外的脚本用）。
"""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]  # 仓库位置；装在 .local/plugins 里的插件用它，别从自己的位置往上数
_cache = {}  # path -> ((mtime_ns, size), {key: value})


class ConfigMissing(RuntimeError):
    pass


def main_repo():
    """主仓库；工作树里也指主仓库。"""
    return Path(str(REPO).split("/.claude/worktrees/")[0])


def private_dir():
    """自用部分（不公开的插件、脚本、测试）单独一个仓，放这里；没有就是没装。"""
    return Path(os.environ.get("TOWER_PRIVATE_DIR") or main_repo() / ".local/private")


def env_file():
    override = os.environ.get("TOWER_LOCAL_ENV")
    if override:
        return Path(override)
    return main_repo() / ".local" / "tower.env"


def _parse(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export ") or line.startswith("export\t"):
            line = line[7:].lstrip()
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _file_values(path):
    try:
        st = path.stat()
    except OSError:
        return {}
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        with open(path, encoding="utf-8") as f:
            values = _parse(f.read())
    except (OSError, ValueError):  # 读不了/不是 UTF-8 一律当没有：hook 不能因配置坏了而崩
        return {}
    _cache[path] = (stamp, values)
    return values


def get(key, default=""):
    if key in os.environ:
        return os.environ[key]
    return _file_values(env_file()).get(key, default)


def folder(key):
    """配置里写的目录，认 ~；没配返回 None。"""
    value = get(key).strip()
    return Path(value).expanduser() if value else None


def require(key):
    value = get(key)
    if not value:
        raise ConfigMissing(f"缺配置 {key}：写进 {env_file()}（格式见仓库根 tower.env.example），或设同名环境变量")
    return value


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] != "get":
        print("用法: python3 -m tower_app.local_config get KEY", file=sys.stderr)
        return 2
    try:
        print(require(argv[1]))
    except ConfigMissing as e:
        print(e, file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
