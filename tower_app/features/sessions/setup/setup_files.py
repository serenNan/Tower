"""文件层：读清单、备份、原子写 JSON/TOML、调宿主 CLI。安装器只碰自己登记过的条目。"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from tower_app.features.web.core import safe_save

ITEMS_FILE = Path(__file__).with_name("setup_items.json")


class ConfigError(Exception):
    """配置文件坏了或者读不了：宁可不动，也不覆盖用户的配置。"""


def repo_root():
    """要装进配置的仓库根：环境变量可覆盖（测试/部署用），否则取本文件所在的主仓库。
    在 worktree 里跑也落到主仓库（与 todo_mcp.todos_dir 同一套 git-common-dir 逻辑），
    装进去的是稳定那份脚本，不会跟着 branch 跑。"""
    override = os.environ.get("TOWER_SETUP_REPO")
    here = Path(__file__).resolve().parents[4]
    if override:
        return expand(override)
    try:
        result = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=here,
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return here
    if result.returncode != 0:
        return here
    return (here / Path(result.stdout.strip())).resolve().parent


def python_bin():
    """登记用哪个解释器起 MCP：优先 PATH 上的 python3（保持原样，不拆符号链，方便日后升级），
    其次本进程的解释器；TOWER_SETUP_PYTHON 可覆盖。"""
    return (os.environ.get("TOWER_SETUP_PYTHON") or shutil.which("python3")
            or os.sys.executable)


def expand(path):
    return Path(os.path.expanduser(str(path)))


def load_items():
    data = json.loads(ITEMS_FILE.read_text(encoding="utf-8"))
    return data["items"]


def find_item(items, item_id):
    for item in items:
        if item.get("id") == item_id:
            return item
    return None


def subst(template, values):
    """递归把 {repo} {python} {script} 换成本机实际值。"""
    if isinstance(template, str):
        for key, value in values.items():
            template = template.replace("{" + key + "}", value)
        return template
    if isinstance(template, list):
        return [subst(v, values) for v in template]
    if isinstance(template, dict):
        return {k: subst(v, values) for k, v in template.items()}
    return template


def values_for(item, root=None, python=None):
    root = Path(root or repo_root())
    return {"repo": str(root), "python": python or python_bin(),
            "script": str(root / item["script"]) if item.get("script") else ""}


def read_json(path):
    """-> dict；文件不存在当空，损坏抛 ValueError（宁可不写也不覆盖坏配置）。"""
    path = expand(path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path} 不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} 顶层不是对象")
    return data


def read_toml(path):
    import tomllib

    path = expand(path)
    if not path.exists():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path} 不是合法 TOML：{exc}") from exc


def backup(path):
    """写之前留一份到 $TMPDIR/tower-setup-backup/<时间>/；返回备份路径或 None。
    用 copy2 连权限一起抄——600 的配置不能因为备份变成世界可读。"""
    path = expand(path)
    if not path.exists():
        return None
    root = Path(os.environ.get("TMPDIR") or "/private/tmp")  # 不探测 tempfile.gettempdir()（TMPDIR 巨大时很慢）
    base = root / "tower-setup-backup" / time.strftime("%Y%m%d-%H%M%S")
    try:
        base.mkdir(parents=True, exist_ok=True)
        dest = base / path.name
        shutil.copy2(path, dest)
        return dest
    except OSError:
        return None


def write_text(path, text):
    """原子写字符串：保留原文件的权限（新建则按 600，配置里常带环境变量等敏感信息）。"""
    path = expand(path)
    safe_save.write(path, text)
    return path


def write_json(path, data):
    """原子写；保留原文件的排版习惯（紧凑/缩进、结尾换行）和权限。

    这些配置是用户的东西，能不改的地方一个字节都别改。"""
    path = expand(path)
    tail, indent, seps = "", 2, None
    try:
        if path.exists():
            old = path.read_text(encoding="utf-8")
            tail = "\n" if old.endswith("\n") else ""
            compact = bool(old.strip()) and "\n" not in old.strip()
            if compact:  # 紧凑格式：连分隔符风格也照原文件抄
                indent = None
                seps = (",", ":") if '":' in old else (", ", ": ")
    except OSError:
        pass
    text = json.dumps(data, ensure_ascii=False, indent=indent, separators=seps)
    return write_text(path, text + tail)


def cli_bin(name, env_key):
    """宿主 CLI 位置：环境变量优先（显式给了就用它，不存在也不算装了），否则找 PATH。"""
    override = os.environ.get(env_key)
    if override:
        return override
    return shutil.which(name) or ""


def run_cli(argv, timeout=20):
    """-> (ok, stdout+stderr)。找不到 CLI 返回 (False, 原因)。"""
    if not argv or not argv[0]:
        return False, "没找到宿主 CLI"
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"{argv[0]} 执行失败：{exc}"
    out = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, out.strip()[:400]
