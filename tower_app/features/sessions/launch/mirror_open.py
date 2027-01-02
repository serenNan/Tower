"""mirror_open.py — POST /open「在 Mac 上打开」：手机点一下，Mac 上切会话 / 开讲解页 / 开资料文件夹 / 开网页版。
只收下面几种 body（一个键、字符串值；reveal 可再带 "app"），其余一律 400：
  {"pane": id}      herdr 切到该会话（mirror_remote.focus 核对 pane 在世）
  {"doc": "<栏目>/<相对路径>"}  open-html 打开；经 mirror_docs.locate（realpath 前缀校验，挡 .. 和符号链接逃逸）且只许 .html/.md
  {"reveal": "<栏目>/<相对路径>"}  Finder 定位文件；经 mirror_docs.locate 校验栏目根和白名单扩展名
  {"reveal": "<栏目>/<相对路径>", "app": "<App id>"}  用本机已装的白名单 App 打开同一份文件（见 mirror_open_apps：Finder 定位、编辑器打开、终端开所在目录）
  {"file": "<绝对路径或 ~ 路径>"} / {"open": "<栏目>/<相对路径>"}  按「打开方式」配置（mirror_open_with）打开；可再带 "how"（reader|browser_out|app|finder|system；app 时再带 "app"）临时指定一次。
      file 只认已存在且后缀在 FILE_EXTS 的文件（realpath 后再核一次），open 经 docs.locate；都只交给白名单 App / open / open-in-board，不执行文件本身
  {"url": "<http(s) 网址>"}  默认浏览器打开（browser_in 是前端的事，服务端当外部浏览器）
  {"reveal_img": "/i/<根名>/<相对路径>"}  Finder 定位对话里的图片；经 mirror_chat_img.locate 校验（同 /i/ 那条读图路由）
  {"folder": "<公司>"}  Finder 打开 ~/Desktop/工作文件/<公司>；公司名只认 companies.md 里的和工作文件下实有的目录名，不拼路径
  {"web": "<镜像内路径>"}  Mac 的 Chrome 开 http://localhost:8792<路径>；路径只许 / /c /s /s/<pane> /docs
命令全用列表参数传，不经 shell；子进程后台起（open-html 查 Chrome 标签慢），立刻回 202。"""
import json, os, re, subprocess, sys, threading
from urllib.parse import urlsplit

from tower_app.features.web.core import mirror_plugins as plugins
import tower_app.features.sessions.launch.mirror_open_apps as apps
import tower_app.features.sessions.launch.mirror_open_with as open_with
import tower_app.features.web.chat.mirror_artifacts as mirror_artifacts
import tower_app.features.web.chat.mirror_chat_img as chat_img
import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.core.mirror_remote as remote
from tower_app.features.web.core.mirror_session_id import URL_RE


OPEN_HTML = os.path.expanduser("~/.local/bin/open-html")
OPEN_IN_BOARD = os.path.expanduser("~/.local/bin/open-in-board")
PANE = re.compile(r"^w[0-9A-Za-z]{1,8}:p[0-9A-Za-z]{1,8}$")
WEB = re.compile(rf"^(/|/c|/s|/docs|/s/{URL_RE})$")
BAD = (400, "bad request")


def _web_base():
    return os.environ.get("TOWER_MIRROR_WEB", "http://localhost:8792")


def _log(msg):
    """每次打开/拒绝记一行到 stderr（跟 mirror_server 同一份日志）；只写种类、文件名/域名、方式、退出码，不写完整路径和网址内容。"""
    print(f"[open] {msg}", file=sys.stderr, flush=True)


def _tag(arg):
    """命令行最后一个参数 -> 日志里的简称：网址只留域名，路径只留文件名。"""
    if re.match(r"^https?://", arg):
        return urlsplit(arg).hostname or "?"
    return os.path.basename(arg.rstrip("/")) or arg


def _spawn(args):
    tag = _tag(args[-1]) if len(args) > 1 else ""
    try:
        p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        _log(f"启动失败 {os.path.basename(args[0])} {tag}：{e}")
        return 500, "spawn failed"

    def reap():  # 跑完回收，不留僵尸；顺带记退出码
        _log(f"{os.path.basename(args[0])} {tag} exit={p.wait()}")
    threading.Thread(target=reap, daemon=True).start()
    return 202, "ok"


def _deny(kind, reason):
    _log(f"拒绝 {kind}：{reason}")
    return BAD


def _pane(v):
    return remote.forward("/focus", json.dumps({"pane": v}).encode()) if PANE.match(v) else BAD


def _doc(v):
    col, _, rel = v.partition("/")
    real = docs.locate(col, rel)
    if real is None or not real.lower().endswith((".html", ".htm", ".md")):
        return BAD
    name = os.path.basename(real)
    m = re.match(r"#(?:[0-9]+|[A-Z]+) ", name)
    return _spawn([OPEN_HTML, real, m.group(0) if m else name])


def _reveal(v):
    col, _, rel = v.partition("/")
    real = docs.locate(col, rel)
    return _spawn(["open", "-R", real]) if real is not None else BAD


def _reveal_art(v):
    real = mirror_artifacts.locate(v)
    return _spawn(["open", "-R", real]) if real is not None else BAD


def _reveal_img(v):
    real = chat_img.locate(v)
    return _spawn(["open", "-R", real]) if real is not None else BAD


def _reveal_with(v, app_id):
    col, _, rel = v.partition("/")
    real, app = docs.locate(col, rel), apps.find(app_id)
    if real is None or app is None:
        return _deny("reveal+app", "栏目路径未通过校验或 App 不在白名单/没装")
    _log(f"reveal how=app app={app_id} name={os.path.basename(real)}")
    return _spawn(apps.argv(app, real))


def _launch(real, how, app_id, kind="file"):
    """real 已校验；how/app_id 来自配置或这次临时指定。装不上/不适用的一律退回系统默认打开，不报错。"""
    ext = open_with.ext_of(real)
    if how is None:
        r = open_with.rule_for(ext)
        how, app_id = r["how"], r.get("app")
    _log(f"{kind} how={how}{' app=' + app_id if app_id else ''} name={os.path.basename(real)}")
    if how == "finder":
        return _spawn(["open", "-R", real])
    if how == "app":
        app = apps.find(app_id)
        if app is not None:
            return _spawn(apps.argv(app, real))
        _log(f"App {app_id!r} 没装，{os.path.basename(real)} 退回系统默认打开")
    if how == "reader" and in_docs(real):
        if plugins.ask("docs.reader_url", "x", safe=True):
            return _spawn([OPEN_IN_BOARD, real])
        url = docs.to_url(real)
        if url:
            return _spawn(["open", "-a", os.environ.get("TOWER_OPEN_BROWSER", "Google Chrome"), _web_base() + url])
    if how == "browser_out" and ext in ("html", "htm", "md"):
        return _spawn(["open", "-a", os.environ.get("TOWER_OPEN_BROWSER", "Google Chrome"), real])
    return _spawn(["open", real])  # system / browser_in(服务端做不了内部浏览器) / 退回


def in_docs(real):
    return any(real.startswith(os.path.realpath(r) + os.sep) for r in docs.roots().values())


def _how(d):
    """body 里可选的 how/app -> (how, app) 或 None（不合法）。how 缺省 = 按配置。"""
    how, app = d.get("how"), d.get("app")
    if how is None:
        return (None, None) if app is None else None
    if how not in open_with.HOW_IDS:
        return None
    if how == "app":
        return (how, app) if apps.find(app) is not None else None
    return (how, None) if app is None else None


def _file(d):
    v = d["file"]
    ho = _how(d)
    p = os.path.expanduser(v)
    if ho is None:
        return _deny("file", "how/app 不合法或 App 不在白名单/没装")
    if not p.startswith("/"):
        return _deny("file", "不是绝对路径")
    real = os.path.realpath(p)
    if open_with.ext_of(p) not in open_with.FILE_EXTS or open_with.ext_of(real) not in open_with.FILE_EXTS or not os.path.isfile(real):
        return _deny("file", f"后缀不在白名单或文件不存在 name={os.path.basename(p)}")
    return _launch(real, *ho)


def _open(d):
    col, _, rel = d["open"].partition("/")
    real, ho = docs.locate(col, rel), _how(d)
    if real is None or ho is None:
        return _deny("open", "栏目路径未通过校验或 how/app 不合法")
    return _launch(real, *ho, kind="open")


def _open_art(d):
    real, ho = mirror_artifacts.locate(d["open_art"]), _how(d)
    if real is None or ho is None:
        return _deny("open_art", "产物路径未通过校验或 how/app 不合法")
    how, app_id = ho
    if how is None:
        ext = open_with.ext_of(real)
        matched = any(ext and ext in r["ext"] for r in open_with.load()["rules"])
        if not matched:
            how = "finder"  # 未显式配置规则的未知格式：默认在 Finder 中显示
    return _launch(real, how, app_id, kind="art")


_URL = re.compile(r"https?://[^\s\x00-\x1f<>\"']+")


def _url(d):
    v = d["url"]
    if not _URL.fullmatch(v) or len(v) > 400 or re.match(r"^https?://[/?#]", v):
        return _deny("url", "不是合法的 http(s) 网址或超长")
    if _how({k: x for k, x in d.items() if k != "url"}) is None:
        return _deny("url", "how/app 不合法")
    _log(f"url host={_tag(v)}")
    return _spawn(["open", v])


def _folder(v):
    if v not in plugins.ask("company.known", default=()):
        return BAD
    d = plugins.ask("company.folder", v)
    if d is None or not os.path.realpath(d).startswith(os.path.realpath(plugins.ask("company.work")) + os.sep):
        return 404, "no folder"
    return _spawn(["open", str(d)])


def _web(v):
    return _spawn(["open", "-a", "Google Chrome", _web_base() + v]) if WEB.match(v) else BAD


def handle(d):
    """body（已解析的 JSON，可能是 None）-> (状态码, 说明)。"""
    if isinstance(d, dict) and {"file", "open", "open_art", "url"} & set(d):
        k = next(k for k in ("file", "open", "open_art", "url") if k in d)
        if not set(d) <= {k, "how", "app"} or not all(isinstance(x, str) and len(x) <= 400 and "\0" not in x for x in d.values()):
            return _deny(k, f"body 形状不对 keys={sorted(d)}")
        return {"file": _file, "open": _open, "open_art": _open_art, "url": _url}[k](d)
    if isinstance(d, dict) and set(d) == {"reveal", "app"}:
        v, a = d["reveal"], d["app"]
        ok = all(isinstance(x, str) and len(x) <= 400 and "\0" not in x for x in (v, a))
        return _reveal_with(v, a) if ok else BAD
    if not (isinstance(d, dict) and len(d) == 1):
        return BAD
    (k, v), = d.items()
    f = {"pane": _pane, "doc": _doc, "reveal": _reveal, "reveal_art": _reveal_art, "reveal_img": _reveal_img, "folder": _folder, "web": _web}.get(k)
    if not (f and isinstance(v, str) and len(v) <= 400 and "\0" not in v):
        return _deny("?", f"不认识的 body key={str(k)[:30]!r}" if not f else f"{k} 的值不是 ≤400 字的字符串")
    return f(v)
