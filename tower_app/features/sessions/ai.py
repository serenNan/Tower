"""各家 AI 工具由接入插件管：核心只知道「这个窗格跑的是哪个工具」，读记录、回退、提问、启动都问那一家。
插件没装、关着，或没写某项能力，都给 default，调用处按「不支持」处理，不拿别家的做法去套。
能力清单和写法见 docs/plugins.md「AI 接入」。"""
import importlib

import tower_app.features.web.core.mirror_plugins as plugins


def _name(who):
    return who.get("agent") if isinstance(who, dict) else who


def _title(who):
    """给人看的工具名：优先取插件声明的 name，没装时退回工具标识。"""
    name = _name(who)
    one = next((one for one in plugins.ALL if one.ai and one.ai["key"] == name), None) if name else None
    return one.name if one else (name or "这个工具")


def plugin(who):
    """窗格或工具标识 -> 管它的插件；没有、关着给 None。"""
    name = _name(who)
    return next((one for one in plugins.ALL if one.ai and one.ai["key"] == name and plugins.on(one)), None) if name else None


def keys():
    """眼下能用的接入插件都接了哪些工具。"""
    return [one.ai["key"] for one in plugins.ALL if one.ai and plugins.on(one)]


def foreign(who):
    """界面跟核心会的不一样：它没写的能力就是没有，不能拿 Claude 的读法和按键去套。"""
    return not _own(who) and not fact(who, "LIKE_CLAUDE", False)


def _own(who):
    name = _name(who)
    return bool(name) and name in plugins.AI_OWN


def lost(who):
    """核心不会接，又没有能用的插件管（没装、关着、坏了）：只列出来、看终端、发文字。"""
    if not _name(who) or _own(who):
        return False
    one = plugin(who)
    if one is not None:
        _find(one, "")
    return one is None or _where(one) in _broken


def why_lost(who):
    """用不了它的原因，给人看：自带的关不掉，只会是坏了；别人装的多半是没打开。"""
    name = _name(who)
    one = next((one for one in plugins.ALL if one.ai and one.ai["key"] == name), None)
    return f"{one.name} 的接入出错了，原因见「设置 → AI 工具」" if one and one.builtin else f"没打开 {_title(who)} 的接入插件"


_broken = {}  # 接入口文件导入不了的 -> 当时的错；修好要重启才会重新读


def _where(one):
    return f"tower_plugins.{one.id}.{one.ai['module']}"


def _find(one, what):
    if _where(one) in _broken:
        if one.id not in plugins._trouble:  # 关掉再打开会清掉记录，原因要接着显示
            plugins.note(one, _broken[_where(one)])
        return None
    try:
        return getattr(importlib.import_module(_where(one)), what, None)
    except Exception as error:  # noqa: BLE001 一家坏了不连累别家，也不连累新建会话这类要挨家问的地方
        _broken[_where(one)] = error
        plugins.note(one, error)
        return None


def fact(who, what, default=None):
    """这一家写明的事实（常量），如「不能从网页停」。"""
    one = plugin(who)
    if one is None:
        return default
    found = _find(one, what)
    return default if found is None else found


def no_stop(who):
    """不能从网页停的原因；能停给空串。"""
    return f"{why_lost(who)}，请在终端操作" if lost(who) else fact(who, "NO_STOP", "")


def no_send(who):
    """不能从网页发文字的原因；能发给空串。只有插件明确声明 plain_send=false 且未启用时才拦。"""
    if not lost(who):
        return ""
    name = _name(who)
    one = next((p for p in plugins.ALL if p.ai and p.ai["key"] == name), None)
    if one and not one.ai.get("plain_send", True):
        return f"{why_lost(who)}，请在终端操作"
    return ""


def no_sid(who):
    """没有会话号、暂时不能发文字的原因。"""
    return f"{why_lost(who)}，认不出会话，请在终端操作" if lost(who) else "会话 ID 未就绪"


def can(who, what):
    return callable(fact(who, what))


def call(who, what, *args, default=None):
    """让这一家办一件事；没有这项能力给 default，出错记到插件页再照抛。"""
    one = plugin(who)
    if one is None or _find(one, what) is None:
        return default
    return plugins.run(one, f"{one.ai['module']}:{what}", *args)


def need(who, what, *args):
    """非有不可的一项（如启动参数）：没有就说明白，不能拿空的往下走。"""
    if not can(who, what):
        raise RuntimeError(why_lost(who) if lost(who) else f"{_title(who)} 的接入没提供这项能力（{what}）")
    return call(who, what, *args)


def apart(who):
    """这一家的记录不是普通文件：没有逐行 JSON 可读，每条消息自带稳定编号。"""
    one = plugin(who)
    return bool(one and one.ai["scheme"])


def owner(path):
    """记录不是普通文件、而是「标识:编号」或插件声明的虚拟前缀的，给管它的工具标识；普通文件给 None。"""
    if not isinstance(path, str) or path.startswith("/"):
        return None
    found = next((one.ai["key"] for one in plugins.ALL if one.ai and one.ai["scheme"] and path.startswith(one.ai["scheme"])), None)
    if found:
        return found
    for key in keys():
        prefix = fact(key, "VIRTUAL_PREFIX")
        if isinstance(prefix, str) and prefix and path.startswith(prefix):
            return key
    return None


def of_file(path):
    """普通记录文件里，格式由接入插件认得的那一家；核心自己会读的给 None。"""
    path = str(path or "")
    return next((key for key in keys() if call(key, "mine", path)), None) if path else None
