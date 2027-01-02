"""宿主适配的统一入口：按清单里的 type 分给 mcp / hooks / extension 三块。"""
from . import setup_base as base
from . import setup_ext as ext
from . import setup_files as files
from . import setup_hooks as hooks
from . import setup_hooks_agy as hooks_agy
from . import setup_mcp as mcp

HOSTS = base.HOSTS
HOST_TITLES = base.HOST_TITLES
HOST_BINS = base.HOST_BINS
HOST_HOMES = base.HOST_HOMES

detect = base.detect
bin_of = base.bin_of
installed_hosts = base.installed_hosts
matches = base.matches
command_of = base.command_of
snake = base.snake
trust_state = hooks.trust_state

KINDS = {"mcp-json": mcp, "mcp-cli": mcp, "hooks-json": hooks, "hooks-agy": hooks_agy, "extension": ext}


def _module(conf):
    return KINDS.get(conf["type"])


def precheck(item, confs):
    """落盘前把所有源文件都查一遍：缺一个就整次不动，别留半装状态。"""
    problems = []
    for host, conf in confs.items():
        if conf["type"] == "extension":
            problem = ext.check(conf)
            if problem:
                problems.append(f"{HOST_TITLES[host]}: {problem}")
    return problems


def apply(host, item, conf, values, dry_run):
    module = _module(conf)
    if module is None:
        return [], [f"未知配置类型 {conf['type']}"]
    return module.apply(host, item, conf, values, dry_run)


def remove(host, item, conf, dry_run):
    module = _module(conf)
    return module.remove(host, item, conf, dry_run) if module else ([], [])


def state(host, item, conf):
    module = _module(conf)
    return module.state(host, item, conf) if module else (False, "")


__all__ = ["HOSTS", "HOST_TITLES", "HOST_BINS", "HOST_HOMES", "detect", "bin_of",
           "installed_hosts", "matches", "command_of", "snake", "trust_state",
           "precheck", "apply", "remove", "state", "files"]
