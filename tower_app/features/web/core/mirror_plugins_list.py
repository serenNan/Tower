"""mirror_plugins_list.py — 设置里「插件」那一栏的内容：按分类排的一行行，点开看它加了什么、会做什么。
装了哪些启动时就定了，在服务端画好，打开设置时随 GET /plugins/m 取走；外框、样式和脚本在 mirror_ui_plugins.py。"""
from html import escape

from tower_app.features.web.core import fail_log, mirror_features as features, mirror_icons as icons, mirror_plugins as plugins


def _settings():
    """{插件 id: 它在设置里的分类键}，只问开着的；刚打开的那个，设置弹层也要刷新页面后才有它那一栏。"""
    found = {}
    for one in plugins.ALL:
        if (call := one.provides.get("settings.panel")) and plugins.on(one):
            try:
                cat = plugins.run(one, call)["cat"]
                if isinstance(cat, str):
                    found[one.id] = cat
            except Exception:  # noqa: BLE001 只少一个按钮，不拖累整页
                fail_log.note()
    return found


def _gives(one, cat):
    """它给 Tower 加了什么，从说明文件里登记的能力推出来。"""
    from tower_app.features.web.core import mirror_settings  # 它要用 mirror_ui_plugins，放顶上会绕圈
    out = []
    if one.nav:
        out.append("一个页面，入口在导航里")
    if one.ai:
        out.append("接入一种 AI 工具：在 Tower 里新建它的会话、看对话")
    if any(hook.startswith("chat.") for hook in one.provides):
        out.append("对话页和会话列表里的按钮、标记或卡片")
    if cat:
        out.append(f"设置里「{dict(mirror_settings.CATS).get(cat, one.name)}」这一栏的内容")
    out += [f"手机推送「{name}」：{when}" for name, when in one.notify.values()]
    if one.start:
        out.append("后台任务，关掉就停")
    return out


def _asks(one):
    out = list(one.permissions)
    if any(route.open or route.device for route in one.routes.values()):
        out.append("有给设备用的地址，不走网页登录，由它自己核对凭证")
    if one.public:
        out.append(f"公开地址 {one.public.prefix}，不走网页登录，由它自己核对凭证")
    return out


def _list(title, rows):
    return f'<h6>{title}</h6><ul>{"".join(f"<li>{escape(row)}</li>" for row in rows)}</ul>' if rows else ""


def _names(title, some):
    links = "".join(f'<button type="button" class="plg-b" data-go="{one.id}">{escape(one.name)}</button>' for one in some)
    return f'<h6>{title}</h6><p class="plg-acts">{links}</p>' if some else ""


def _line(name, title, words, note, more, category="", own=False, broken=False, switch=""):
    """一行：左边点开看详情，右边开关。name、title 都要先转义。"""
    return (f'<li class="plg" data-id="{name}" data-own="{int(own)}" data-words="{escape(words.lower())}"{" data-broken" if broken else ""}><div class="plg-h">'
            f'<button type="button" class="plg-o" aria-expanded="false">{icons.svg(category, "plg-ic")}<span><b>{title}</b><small{" class=plg-bad" if broken else ""}>{note}</small></span>{icons.svg("chevron-down", "plg-more")}</button>{switch}</div>'
            f'<div class="plg-d" hidden>{more}</div></li>')


def _row(one, cat):
    acts = ((f'<a class="plg-b" href="{one.nav["path"]}">打开页面</a>' if one.nav else "")
            + (f'<button type="button" class="plg-b" data-set="{escape(cat)}">设置</button>' if cat else ""))
    source = " · ".join((("自己装的" if one.own else "自带"), *([escape(one.version)] if one.version else []), f'{"插件目录/" if one.own else "tower_plugins/"}{one.id}'))
    more = ('<p class="plg-bad" role="alert" hidden></p>' + (f'<p class="plg-acts plg-go">{acts}</p>' if acts else "")
            + _list("加了什么", _gives(one, cat)) + _list("它会做什么", _asks(one))
            + _names("要和它们一起用", [two for two in plugins.ALL if two.id in one.requires]) + _names("关掉它，这些也会停", plugins.dependents(one.id))
            + f'<p class="plg-from">{source}</p>')
    name = escape(one.name)
    switch = f'<input type="checkbox" role="switch" class="tn-sw" aria-label="{name}"{" checked" if features.enabled(one.id) else ""}>'
    words = " ".join((one.name, one.id, one.description, plugins.CATEGORIES[one.category], (one.nav or {}).get("words", "")))
    return _line(one.id, name, words, escape(one.description), more, one.icon, one.own, switch=switch)


def _broken(name, why):
    own = any((folder / name).exists() for folder in plugins.plugin_folders()[:1])  # 第一处是自己装的
    return _line(escape(name), escape(name), name, "没装上", f'<p class="plg-bad">{escape(why)}</p>', "puzzle", own, broken=True)


def body():
    cats = _settings()
    groups = [("没装上", [_broken(name, why) for name, why in plugins.BAD.items()])]
    groups += [(name, [_row(one, cats.get(one.id)) for one in plugins.ALL if one.category == key and not one.builtin]) for key, name in plugins.CATEGORIES.items()]
    return "".join(f'<section class="plg-g"><h5>{name}</h5><ul>{"".join(some)}</ul></section>' for name, some in groups if some)
