"""pi 扩展软链：同名不是软链、或软链不指向我方源，一律当冲突不动。"""
from pathlib import Path

from . import setup_files as files


def target_of(conf):
    return files.expand(conf["dir"]) / Path(conf["source"]).name


def source_of(conf):
    return files.repo_root() / conf["source"]


def check(conf):
    """装之前先看源在不在、目标是不是别人的东西。-> 错误文本或空串。"""
    src, dst = source_of(conf), target_of(conf)
    if not src.exists():
        return f"扩展源文件不存在 {src}"
    if dst.is_symlink() and dst.resolve() != src.resolve():
        return f"冲突：{dst} 已是指向别处的软链（{dst.resolve()}），不是我们装的，没动"
    if dst.exists() and not dst.is_symlink():
        return f"冲突：{dst} 已存在同名文件，不是我们装的，没动"
    return ""


def apply(host, item, conf, values, dry_run):
    src, dst = source_of(conf), target_of(conf)
    if not src.exists():
        return [], [f"{host}: 扩展源文件不存在 {src}"]
    if dst.is_symlink() and dst.resolve() != src.resolve():
        return [], [f"{host}: 冲突：{dst} 已是指向 {dst.resolve()} 的软链，不是我们装的，没动"]
    if dst.exists() and not dst.is_symlink():
        return [], [f"{host}: 冲突：{dst} 已存在同名文件，不是我们装的，没动"]
    if dst.is_symlink():
        return [], []
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(src)
    return [f"{host}: {dst}"], []


def remove(host, item, conf, dry_run):
    src, dst = source_of(conf), target_of(conf)
    if not dst.is_symlink():
        return [], []
    if dst.resolve() != src.resolve():
        return [], [f"{host}: {dst} 不是我们装的（指向 {dst.resolve()}），没动"]
    if not dry_run:
        dst.unlink()
    return [f"{host}: {dst}"], []


def installed(host, item, conf):
    src, dst = source_of(conf), target_of(conf)
    if dst.is_symlink() and dst.resolve() == src.resolve():
        return True, str(dst)
    return False, str(dst) if dst.exists() else ""


def state(host, item, conf):
    return installed(host, item, conf)
