"""交接时问插件：有的会话归某个插件管（有自己的启动方式、绑定和关窗条件），核心只认口子，不认是谁。
插件只是关掉的照样问：关的是它的页面，它名下的会话仍不能被当成普通会话换掉、关掉。"""
import tower_plugins
from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.plugin_api import Refused


def _broken():
    """装着、本该管会话交接，但现在用不了的插件：说明文件写坏、地址或名字被别的插件占了。"""
    for name in plugins.BAD:
        for folder in tower_plugins.folders():
            try:
                text = (folder / name / "plugin.json").read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                return name  # 读不了就当它管着，宁可停下
            if '"handover.' in text:
                return name
    return None


def has(hook, job=None):
    """有没有插件管这一步。作业写明有人管、插件却已不在，就停在原地，不退回普通做法。"""
    if any(hook in one.provides for one in plugins.ALL):
        return True
    job = job or {}
    if job.get('owner') or job.get('steward') or job.get('bookkeeper'):  # 后两个是没有 owner 的旧作业
        raise Refused(f"这条会话归「{job.get('owner') or '管家'}」管，它的插件现在没装上；先装回来再续跑，旧窗口和台账都不动")
    if name := _broken():
        raise Refused(f"「{name}」插件现在用不了，分不清这条会话归不归它管；先在设置 → 插件里看原因，旧窗口和台账都不动")
    return False


def ask(hook, *args, job=None, default=None):
    return plugins.ask(hook, *args, default=default, off=True) if has(hook, job) else default
