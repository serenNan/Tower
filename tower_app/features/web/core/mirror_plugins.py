"""插件：启动时只读各文件夹里的 plugin.json，登记入口、地址、数字和通知类别；用到时才导入插件代码。
一个插件写错或出错只停它自己，原因记在 trouble() 里给「设置 → 插件」看。开关沿用 mirror_features（features.json），关了立刻生效。
这里不许出现任何具体插件的名字。写法见 docs/plugins.md。"""
import importlib
import json
import re
import threading
from dataclasses import dataclass, field
from urllib.parse import unquote

try:
    from tower_plugins import folders as plugin_folders
except ImportError as _gone:  # 自带的整个目录都删了（或只剩缓存）：照常起，只剩用户自己装的那些
    if _gone.name != "tower_plugins":
        raise
    from tower_app.plugin_folder import folders as plugin_folders
from tower_app.features.web.core import fail_log, mirror_features as features, mirror_icons, safe_save
from tower_app.plugin_api import Refused

API = 1
MAX_BODY = 65536
FILE = "plugin.json"
# 核心已经用掉的第一段地址，插件不能占（测试对着路由表查漏）
TAKEN = frozenset("""_a _t a ai-tools apple-touch-icon.png b f focus i icon-512.png manifest.webmanifest mirror
 models nav.json open open-app-icon open-apps open-config open-file-icon open-worktree palette pins plugins
 s session-file sessions side small-model t table ui-prefs themes waitlist""".split())
KINDS = frozenset(("all", "chat", "tg", "tunnel", "resident"))  # 核心的通知类别（测试对着 bark_switch 查）
_ID = re.compile(r"[a-z][a-z0-9_]{1,30}")
_PATH = re.compile(r"/([a-z][a-z0-9-]*)(?:(?:/[A-Za-z0-9_-]+)*(?:/[A-Za-z0-9_-]+\.[a-z0-9]{1,5}|/\*|/)?|\.[a-z0-9]{1,5})")
_PREFIX = re.compile(r"/[a-z][a-z0-9-]*")
_SECRET_TOK = re.compile(r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]*[A-Za-z])(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])")
_CALL = re.compile(r"[a-z_]\w*(?:\.[a-z_]\w*)*:[a-z_]\w*")
_HOOK = re.compile(r"[a-z]+(?:\.[a-z_]+)+")
_WORDS = re.compile(r"[^<>&\"'\\]{1,200}")
CATEGORIES = {"chat": "对话与 AI", "tasks": "任务与派活", "docs": "文档与代码", "notify": "通知与提醒", "voice": "语音",
              "theme": "外观主题", "link": "连接与设备", "other": "其他"}  # 插件页和插件市场按这个顺序分类
FIELDS = {"id", "name", "version", "api", "icon", "category", "description", "permissions", "nav", "badge", "routes", "public", "start", "stop", "notify", "requires", "provides", "ai", "guest"}


class Bad(ValueError):
    """说明文件写得不对；文字直接给用户看。"""


@dataclass(frozen=True)
class Route:
    call: str
    max: int = MAX_BODY  # 正文上限
    raw: bool = False  # 函数自己读请求、自己回：call(handler, path, csrf 或正文)
    open: bool = False  # 不走 Tower 的登录和来源校验，插件自己认凭证；只能和 raw 一起用
    device: bool = False  # 登录照查，但来的是手机快捷指令这类没有网页来源的设备，由插件自己认凭证；只能是 raw 的 POST
    origin_only: bool = False  # 登录、Host、Origin 照查，跳过 X-Board-Token（用于自带 XSRF 校验的同源反代 SPA）；只能是 raw 的 POST
    preview: str = ""  # 预览副本里，设了这个环境变量（数据已隔离）才放行


@dataclass(frozen=True)
class Public:
    prefix: str  # 一级前缀（如 /share），只在路径等于它或以「前缀/」开头时在登录前交给该插件
    get: str = ""
    post: str = ""


@dataclass(frozen=True)
class Plugin:
    id: str
    name: str
    version: str = ""
    description: str = ""
    permissions: tuple = ()
    nav: dict = field(default_factory=dict)
    badge: dict = field(default_factory=dict)
    routes: dict = field(default_factory=dict)  # (方法, 路径) -> Route
    start: str = ""
    stop: str = ""
    notify: dict = field(default_factory=dict)  # 类别 -> (名称, 什么时候推)
    own: bool = False  # 用户自己装的，不是自带的
    requires: tuple = ()  # 离不开的别的插件
    provides: dict = field(default_factory=dict)  # 核心的口子 -> 函数，见 ask()
    icon: str = "puzzle"  # mirror_icons 里的名字
    category: str = "other"
    ai: dict = field(default_factory=dict)  # 接的是哪个 AI 工具，见 sessions/ai.py
    public: object = None  # Public；钩子可能用系统自带的老 Python 跑，不写 | None
    notify_alias: dict = field(default_factory=dict)  # 新通知类别 -> 兼容旧键名（用户升级前关掉的设置继续生效）
    guest: bool = True  # False：主人专用，chat.css / chat.js 不发给分享链接的访客

    @property
    def builtin(self):
        """Tower 自带的 AI 接入：没有它们就没有会话可看，算内置：不进插件列表，关不掉，以前关过的也照开。"""
        return bool(self.ai) and not self.own


def need(ok, why):
    if not ok:
        raise Bad(why)


def _words(data, key, must=False):
    value = data.get(key, "")
    need(isinstance(value, str) and (_WORDS.fullmatch(value) or not value and not must), f"{key} 没写对")
    return value


def _call(value, key):
    need(isinstance(value, str) and _CALL.fullmatch(value), f"{key} 要写成「文件:函数」")
    return value


def _routes(data):
    need(isinstance(data, dict), "routes 没写对")
    found = {}
    for where, call in data.items():
        method, _, path = where.partition(" ")
        need(method in ("GET", "POST") and _PATH.fullmatch(path), f"地址「{where}」没写对")
        more = dict(call) if isinstance(call, dict) else {"call": call}
        need(set(more) <= {"call", "max", "raw", "open", "device", "origin_only", "preview"}, f"「{where}」有不认识的项")
        size, env = more.get("max", MAX_BODY), more.get("preview", "")
        need(type(size) is int and 0 < size <= 8 << 20, f"「{where}」的 max 没写对")
        need(all(isinstance(more.get(key, False), bool) for key in ("raw", "open", "device", "origin_only")) and (more.get("raw") or not (more.get("open") or more.get("device") or more.get("origin_only"))), f"「{where}」的 raw、open、device、origin_only 没写对")
        need(not more.get("device") or method == "POST" and not more.get("open") and not more.get("origin_only"), f"「{where}」的 device 只用在 POST，不和 open、origin_only 一起写")
        need(not more.get("origin_only") or method == "POST" and not more.get("open") and not more.get("device"), f"「{where}」的 origin_only 只用在 POST，不和 open、device 一起写")
        need(not path.endswith("/*") or not (more.get("open") or more.get("device")), f"「{where}」不走来源校验的地址要写全，不能用 /*")
        need(isinstance(env, str) and (not env or re.fullmatch(r"TOWER_[A-Z_]+", env)), f"「{where}」的 preview 没写对")
        found[method, path] = Route(**{**more, "call": _call(more.get("call"), where)})
    return found


def _public(data):
    if not data:
        return None
    need(isinstance(data, dict) and set(data) <= {"prefix", "get", "post"}, "public 没写对")
    prefix = data.get("prefix", "")
    need(isinstance(prefix, str) and _PREFIX.fullmatch(prefix), "public.prefix 要写成一级路径，如 /share")
    get = _call(data["get"], "public.get") if data.get("get") else ""
    post = _call(data["post"], "public.post") if data.get("post") else ""
    need(get or post, "public 至少要写 get 或 post 之一")
    return Public(prefix, get, post)


def _claim(path):
    """路由归属键：/api 下按两段查重（api/<名>），其余按第一段查重。"""
    parts = [p for p in path.split("/") if p]
    if parts[0] == "api":
        need(len(parts) >= 2 and parts[1] != "*", "地址 /api 下要写两段，如 /api/名称")
        return f"api/{parts[1]}"
    return parts[0]


def _pages(nav, routes, key="pages"):
    """入口页下面的子页面/沙盒框架，必须是 routes 里、入口页下面的地址。"""
    pages = nav.get(key, [])
    need(isinstance(pages, list) and all(isinstance(one, str) and ("GET", one) in routes and one.startswith(nav["path"] + "/") for one in pages), f"nav.{key} 要是 routes 里、入口页下面的页面")
    return tuple(pages)


AI_OWN = ()  # 各家 AI 工具都在 tower_plugins/ai_* 里，核心不直接写


def _ai(data):
    if not data:
        return {}
    need(isinstance(data, dict) and set(data) <= {"key", "module", "scheme", "plain_send"}, "ai 没写对")
    need(isinstance(data.get("key"), str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", data["key"]), "ai.key 要写 herdr 里这个工具的名字")
    need(data["key"] not in AI_OWN, "这个 AI 工具 Tower 自己在接")
    need(isinstance(data.get("module"), str) and re.fullmatch(r"[a-z_]\w*", data["module"]), "ai.module 要写本文件夹里的文件名")
    scheme = data.get("scheme", "")
    need(scheme in ("", data["key"] + ":"), "ai.scheme 只能是 ai.key 加冒号")
    plain_send = data.get("plain_send", True)
    need(isinstance(plain_send, bool), "ai.plain_send 要写 true 或 false")
    return {"key": data["key"], "module": data["module"], "scheme": scheme, "plain_send": plain_send}


def parse(name, data, own=False):
    """plugin.json 的内容 -> Plugin；不对就抛 Bad。"""
    need(isinstance(data, dict), "plugin.json 要是一个对象")
    need(_ID.fullmatch(name) and data.get("id") == name, "id 要和文件夹同名，只用小写字母、数字、下划线")
    need(name not in features.PARTS and name not in KINDS, "这个 id 已被 Tower 用掉")
    need(data.get("api") == API, f"接口版本对不上，这版 Tower 要 {API}")
    need(not set(data) - FIELDS, "有不认识的项：" + "、".join(sorted(set(data) - FIELDS)))
    routes = _routes(data.get("routes", {}))
    public = _public(data.get("public"))
    nav, badge, notify, asks = data.get("nav", {}), data.get("badge", {}), data.get("notify", {}), data.get("permissions", [])
    need(isinstance(nav, dict) and isinstance(badge, dict) and isinstance(notify, dict) and isinstance(asks, list), "nav、badge、notify、permissions 没写对")
    if nav:
        need(isinstance(nav.get("path"), str) and ("GET", nav["path"]) in routes and nav["path"].count("/") == 1, "nav.path 要是 routes 里的一级页面")
        usual = nav.get("usual", [])
        need(isinstance(usual, list) and set(usual) <= {"wide", "phone"}, "nav.usual 只能写 wide、phone")
        need(isinstance(nav.get("embed", True), bool), "nav.embed 只能写 true 或 false")
        need(nav.get("reload", True) in (True, False, "all"), "nav.reload 只能写 true、false 或 \"all\"")
        need("spare" not in nav or isinstance(nav["spare"], bool), "nav.spare 只能写 true 或 false")
        need(isinstance(nav.get("rank", 50), int), "nav.rank 要是整数")
        nav = {"path": nav["path"], "rank": nav.get("rank", 50), "warm": nav.get("warm") is True, "embed": nav.get("embed", True),
               "reload": nav.get("reload", True), "spare": nav.get("spare") is True, "usual": tuple(usual),
               "pages": _pages(nav, routes), "frames": _pages(nav, routes, "frames"),
               **{key: _words(nav, key) for key in ("group", "group_after", "words", "after")}}
    if badge:
        need(nav, "有 badge 就要有 nav")
        style = badge.get("style", "num")
        need(style in ("num", "dot"), "badge.style 只能是 num 或 dot")
        unit = _words(badge, "unit", must=(style == "num"))
        badge = {"call": _call(badge.get("call"), "badge.call"), "style": style, **({"unit": unit} if unit else {})}
    notify_pairs, notify_alias = {}, {}
    for kind, text in notify.items():
        need(_ID.fullmatch(kind) and (kind == name or kind.startswith(name + "_")) and isinstance(text, list) and len(text) in (2, 3) and all(isinstance(one, str) and one for one in text), "notify 没写对")
        notify_pairs[kind] = (text[0], text[1])
        if len(text) == 3:
            need(_ID.fullmatch(text[2]) and text[2] not in KINDS and text[2] != kind, "notify 旧键没写对")
            notify_alias[kind] = text[2]
    need(all(isinstance(one, str) and one for one in asks), "permissions 没写对")
    need(isinstance(data.get("guest", True), bool), "guest 只能写 true 或 false")
    icon, category = data.get("icon", "puzzle"), data.get("category", "other")
    need(mirror_icons.has(icon), "icon 要写 Lucide 图标库里的名字")
    need(isinstance(category, str) and category in CATEGORIES, "category 只能是 " + "、".join(CATEGORIES))
    needs, gives = data.get("requires", []), data.get("provides", {})
    need(isinstance(needs, list) and all(isinstance(one, str) and _ID.fullmatch(one) and one != name for one in needs), "requires 没写对")
    need(isinstance(gives, dict) and all(_HOOK.fullmatch(one) for one in gives), "provides 没写对")
    return Plugin(name, _words(data, "name", True), _words(data, "version"), _words(data, "description"), tuple(asks), nav, badge, routes,
                  *(_call(data[key], key) if data.get(key) else "" for key in ("start", "stop")),
                  notify_pairs, own,
                  tuple(needs), {hook: _call(call, f"provides.{hook}") for hook, call in gives.items()}, icon, category, _ai(data.get("ai", {})), public, notify_alias, data.get("guest", True))


def scan(folders):
    """-> ([Plugin], {名字: 为什么没装上})。前面文件夹里的优先；自己装的那份坏了不悄悄换回自带的。"""
    good, bad, heads = {}, {}, {}
    for own, folder in zip((True, False), folders):
        try:
            spots = sorted(one for one in folder.iterdir() if (one / FILE).is_file())
        except FileNotFoundError:
            continue
        except OSError:
            fail_log.note("读插件文件夹")
            continue
        for spot in spots:
            if spot.name in good or spot.name in bad:
                continue
            try:
                need((spot / "__init__.py").is_file(), "缺 __init__.py（空文件就行）")  # 没有它，导入时会错拿到同名的自带插件
                plugin = parse(spot.name, json.loads((spot / FILE).read_text(encoding="utf-8")), own)
                need(not plugin.ai or (spot / (plugin.ai["module"] + ".py")).is_file(), "ai.module 写的文件不在")
                need(not plugin.ai or plugin.ai["key"] not in [one.ai.get("key") for one in good.values()], "这个 AI 工具已有别的插件在接")
                mine = {_claim(path) for _, path in plugin.routes}
                if plugin.public:
                    mine.add(_claim(plugin.public.prefix))
                for head in sorted(mine):
                    first = head.split("/")[0]
                    need(first not in TAKEN and head not in TAKEN, f"地址 /{head} 是 Tower 自己的")
                    need(head not in heads, f"地址 /{head} 已被「{heads.get(head)}」用掉")
            except Bad as error:
                bad[spot.name] = str(error)
            except (OSError, ValueError):
                fail_log.note("读插件说明")
                bad[spot.name] = "plugin.json 读不出来"
            except Exception:  # noqa: BLE001 别人写的说明什么样都有，绝不能让看板起不来
                fail_log.note("读插件说明")
                bad[spot.name] = "plugin.json 没写对"
            else:
                good[plugin.id] = plugin
                heads.update(dict.fromkeys(mine, plugin.name))
    return _ordered(good, bad), bad


def _ordered(good, bad):
    """被依赖的排前面；缺依赖、互相依赖的挪进 bad，写明缺谁。"""
    done, left = [], dict(good)
    while left:
        ready = [one for one in left.values() if not set(one.requires) - {two.id for two in done}]
        if not ready:
            break
        done += ready
        for one in ready:
            del left[one.id]
    for one in left.values():
        gone = [name for name in one.requires if name not in good]
        bad[one.id] = "要先装：" + "、".join(gone) if gone else "它依赖的插件用不了，或互相依赖"
    return done


ALL, BAD = scan(plugin_folders())
ROUTES = {where: (plugin, one) for plugin in ALL for where, one in plugin.routes.items() if not where[1].endswith("/*")}
PREFIXES = tuple(sorted(((method, path[:-1], plugin, one) for plugin in ALL for (method, path), one in plugin.routes.items() if path.endswith("/*")),
                        key=lambda row: -len(row[1])))
OPEN = {where: one for where, one in ROUTES.items() if one[1].open}
PUBLIC = tuple((plugin.public.prefix, plugin, plugin.public) for plugin in ALL if plugin.public)
OWNER = {path: plugin.id for (_, path), (plugin, *_) in ROUTES.items()}
PREFIX_OWNER = {prefix: plugin.id for _, prefix, plugin, *_ in PREFIXES}
WARM = tuple(plugin.nav["path"] for plugin in ALL if plugin.nav and plugin.nav["warm"])  # 打开快、鼠标移上去就先取的页面
PAGES = tuple(plugin.nav["path"] for plugin in ALL if plugin.nav)
SUBPAGES = tuple(page for plugin in ALL if plugin.nav for page in plugin.nav["pages"])
EMBED_PAGES = tuple(plugin.nav["path"] for plugin in ALL if plugin.nav and plugin.nav["embed"])
EMBED_SUBPAGES = tuple(page for plugin in ALL if plugin.nav and plugin.nav["embed"] for page in plugin.nav["pages"])
EMBED_FRAMES = tuple(frame for plugin in ALL if plugin.nav and plugin.nav["embed"] for frame in plugin.nav["frames"])
RELOAD_PAGES = tuple(page for plugin in ALL if plugin.nav and plugin.nav["reload"] for page in (plugin.nav["path"], *(plugin.nav["pages"] if plugin.nav["reload"] == "all" else ())))
NOTIFY = {kind: text for plugin in ALL for kind, text in plugin.notify.items()}
NOTIFY_OWNER = {kind: plugin.id for plugin in ALL for kind in plugin.notify}
NOTIFY_ALIAS = {kind: old for plugin in ALL for kind, old in plugin.notify_alias.items()}
_trouble = {}


def _safe_tail(tail):
    text = unquote(tail)
    return bool(tail) and "\\" not in text and "\x00" not in text and ".." not in text.split("/")


def route(method, path):
    """(方法, 路径) -> (Plugin, Route) 或 None；先查精确表，再查 /* 前缀表（拒绝越界段）。"""
    hit = ROUTES.get((method, path))
    if hit:
        return hit
    for kind, prefix, *rest in PREFIXES:
        if kind == method and path.startswith(prefix) and _safe_tail(path[len(prefix):]):
            return tuple(rest)
    return None


def public_route(method, path):
    """公开前缀匹配：只在路径等于前缀或以「前缀/」开头时命中 -> (Plugin, call) 或 None。"""
    attr = "get" if method in ("GET", "HEAD") else "post" if method == "POST" else ""
    if not attr:
        return None
    for prefix, plugin, pub in PUBLIC:
        if path == prefix or path.startswith(prefix + "/"):
            call = getattr(pub, attr)
            return (plugin, call) if call else None
    return None


def on(plugin):
    """开着，而且它离不开的（一层层往下）也都开着。"""
    return (plugin.builtin or features.enabled(plugin.id)) and all(on(one) for one in ALL if one.id in plugin.requires)


def has(hook):
    """有没有开着的插件提供这个口子（路由分发前快速判断，不触发导入）。"""
    return any(hook in plugin.provides and on(plugin) for plugin in ALL)


def active_key():
    """当前开着的插件组合：用作页面片段拼装缓存的键，关掉或打开任意插件后自动失效。"""
    return tuple(one.id for one in ALL if on(one))


def ask(hook, *args, default=None, off=False, safe=False):
    """核心问插件要东西：没有开着的插件管这件事就给 default，出错照抛（调用方多半在做要紧事，不能当没有）。
    off=True 连关掉的也问：用在保护上，比如关了某插件的页面，它名下的会话仍不能被误关。
    safe=True 出错也给 default：用在页面上的摆设，坏了不能拖累整页。"""
    for plugin in ALL:
        if hook in plugin.provides and (off or on(plugin)):
            try:
                return run(plugin, plugin.provides[hook], *args)
            except Exception:  # noqa: BLE001 run 已记
                if safe:
                    return default
                raise
    return default


def collect(hook, *args):
    """每个开着、管这件事的插件各问一遍 -> ([(插件 id, 结果)], 是否全部成功)；出错的跳过并把 ok 标 False，方便调用方决定不缓存。"""
    found, ok = [], True
    for plugin in ALL:
        if hook in plugin.provides and on(plugin):
            try:
                found.append((plugin.id, run(plugin, plugin.provides[hook], *args)))
            except Exception:  # noqa: BLE001 run 已记
                ok = False
    return found, ok


def ask_all(hook, *args):
    """每个开着、管这件事的插件各问一遍 -> [(插件 id, 结果)]；出错的那个跳过，别的照常。"""
    return collect(hook, *args)[0]


def joined(hook, *args):
    """各插件给的 HTML 拼成一段：可返回「(位次, html)」排先后，默认 50，同位次按插件启动顺序。"""
    parts = [v if isinstance(v, tuple) else (50, v) for _, v in ask_all(hook, *args) if v]
    return "".join(h for _, h in sorted(parts, key=lambda x: x[0]) if h)


def tell(event, data=None):
    """往外发事件，不管谁收：依次叫开着且登记了 events.<事件名> 的插件。
    单个出错只记日志，不影响别的插件和调用方；没人收就什么都不发生。
    -> 送到了几个插件；有插件明说没办成（返回 False）或出错时返回 False，要重试的调用方据此再发。
    调用方可能在页面请求或钩子热路径里调它，慢操作由插件自己放后台，不许阻塞。"""
    if not isinstance(event, str) or not event:
        return 0
    hook = f"events.{event}"
    delivered, failed = 0, False
    for plugin in ALL:
        if hook in plugin.provides and on(plugin):
            payload = dict(data) if isinstance(data, dict) else ({} if data is None else data)
            try:
                if run(plugin, plugin.provides[hook], payload) is False:
                    failed = True
                else:
                    delivered += 1
            except Refused:
                pass
            except Exception:  # noqa: BLE001 run 已记日志，不影响别的插件和调用方
                failed = True
    return False if failed else delivered


def place(rows, build, key=lambda row: row[0]):
    """把有入口的插件插进核心的列表：排在 nav.after 后面，没写或找不到就放最后；支持插件排在另一个插件后面。"""
    rows, last = list(rows), {}
    left = [plugin for plugin in ALL if plugin.nav]
    while left:
        progressed = False
        rest = []
        for plugin in left:
            after = plugin.nav["after"]
            at = next((i + 1 for i, row in enumerate(rows) if key(row) == after), None) if after else len(rows)
            if after and at is not None:  # 几个插件都排在同一项后面：按先后依次排，不倒过来
                at += last.get(after, 0)
                last[after] = last.get(after, 0) + 1
            if at is not None:
                rows.insert(at, build(plugin))
                progressed = True
            else:
                rest.append(plugin)
        if not progressed:
            for plugin in rest:
                rows.append(build(plugin))
            break
        left = rest
    return tuple(rows)


def run(plugin, call, *args):
    """导入并调用插件里的函数；出错记下来再往外抛，由调用的地方决定怎么收场。"""
    try:
        module, name = call.split(":")
        done = getattr(importlib.import_module(f"tower_plugins.{plugin.id}.{module}"), name)(*args)
    except (Refused, BrokenPipeError, ConnectionResetError):  # 插件正常地拒绝，或对方先断开了
        raise
    except Exception as error:
        note(plugin, error)
        raise
    return done


def note(plugin, error):
    """记下插件出的错，显示在插件页；在 except 里调用。"""
    fail_log.note(f"插件 {plugin.id}")
    text = _SECRET_TOK.sub("<redacted>", str(error))  # 登录前的地址里可能带令牌
    _trouble[plugin.id] = f"{type(error).__name__}：{text[:120]}"


def badges():
    """-> {导航键: 数字或 {'dot': bool, 'hot': bool}}；关掉的、数不出来的当 0 / 全 False，不拖累页面。"""
    found = {}
    for plugin in ALL:
        if plugin.badge:
            key = plugin.nav["path"][1:]
            if plugin.badge.get("style") == "dot":
                found[key] = _dot(plugin) if on(plugin) else {"dot": False, "hot": False}
            else:
                found[key] = _count(plugin) if on(plugin) else 0
    return found


def _count(plugin):
    try:
        return max(0, int(run(plugin, plugin.badge["call"])))
    except Exception:  # noqa: BLE001 run 已记
        return 0


def _dot(plugin):
    try:
        got = run(plugin, plugin.badge["call"])
    except Exception:  # noqa: BLE001 run 已记
        return {"dot": False, "hot": False}
    if isinstance(got, dict):
        return {"dot": bool(got.get("dot")), "hot": bool(got.get("hot"))}
    if isinstance(got, (tuple, list)) and len(got) >= 2:
        return {"dot": bool(got[0]), "hot": bool(got[1])}
    return {"dot": bool(got), "hot": False}


def _switch(plugin, call):
    if call:
        try:
            run(plugin, call)
        except Exception:  # noqa: BLE001 run 已记；别的插件和看板照常
            print(f"[plugins] {plugin.id} 的 {call} 出错", flush=True)


def start():
    """看板起来后开各插件的后台任务；预览里不调。"""
    global _live
    _live = True
    for plugin in ALL:
        if on(plugin):
            _switch(plugin, plugin.start)


_live = False


_turn = threading.Lock()  # 两台设备同时点：一个改完、后台也跟上了，再办下一个


def set_on(name, on):
    """开关一个插件，页面、数字、后台任务一起变。"""
    with _turn:
        _set_on(name, on)


def dependents(name):
    """离了 name 就用不了的插件（含间接的，不管开没开），按启动顺序。"""
    found = {name}
    for plugin in ALL:  # 被依赖的排在前面，走一遍就够
        if found & set(plugin.requires):
            found.add(plugin.id)
    return [plugin for plugin in ALL if plugin.id in found - {name}]


def needed(name):
    """上面那些里现在开着的。"""
    return [plugin for plugin in dependents(name) if features.enabled(plugin.id)]


def _set_on(name, on):
    plugin = next(one for one in ALL if one.id == name)
    if on:  # 离不开的一起打开，先开它们
        wanted = {name}
        for one in reversed(ALL):
            if one.id in wanted:
                wanted |= set(one.requires)
        turn = [one for one in ALL if one.id in wanted and (one is plugin or not features.enabled(one.id))]
    else:
        turn = [*reversed(needed(name)), plugin]
    file = features.path()
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    need(isinstance(data, dict), "开关文件坏了")
    for one in turn:
        if on:
            data.pop(one.id, None)
        else:
            data[one.id] = False
    file.parent.mkdir(parents=True, exist_ok=True)
    safe_save.write(file, json.dumps(data, ensure_ascii=False, indent=1))
    features.reset()
    for one in turn:
        _trouble.pop(one.id, None)
        print(f"[plugins] {one.id} {'打开' if on else '关掉'}", flush=True)
        if _live:
            _switch(one, one.start if on else one.stop)


def listing(csrf, html=None):
    return json.dumps({**({} if html is None else {"html": html}), "token": csrf, "off": sorted(one.id for one in ALL if not one.builtin and not features.enabled(one.id)), "trouble": {one: why for one, why in _trouble.items() if one not in {two.id for two in ALL if two.builtin}}}, ensure_ascii=False)


def post(data):
    """Host、Origin、CSRF 在 mirror_server 统一验证。"""
    if not isinstance(data, dict) or set(data) - {"all"} != {"id", "on"} or data.get("all", True) is not True or not isinstance(data["on"], bool) or data["id"] not in [one.id for one in ALL if not one.builtin]:
        return 400, "bad request"
    also = [] if data["on"] or data.get("all") else [one.name for one in needed(data["id"])]
    if also:  # 先让用户知道还有谁会跟着停
        return 409, json.dumps({"also": also}, ensure_ascii=False)
    try:
        set_on(data["id"], data["on"])
    except (OSError, ValueError):
        fail_log.note("开关插件")
        return 500, "没存上"
    return 200, listing("")
