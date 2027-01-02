"""mirror_crossdesk.py — 会话页「看屏 · 远程桌面」页：读 CrossDesk 配置 + 渲染独立远程页（GET /remote/crossdesk）。

配置优先级：进程环境变量 > `.local/crossdesk.env`（路径可用 TOWER_CROSSDESK_ENV 覆盖，默认相对仓库根；worktree 截回主仓库）> 空。
配置项 CROSSDESK_URL / CROSSDESK_DEVICE_ID / CROSSDESK_PASSWORD。密码只出现在渲染出的页面里给用户点「复制密码」，
不写日志、不进仓库、不在别的页露头。URL 只认 http/https，别的 scheme 一律回退默认值（防 javascript: 之类）。

路径按项目铁律在调用时读环境变量，不在 import 时算；文件按 mtime/size 缓存，坏了当没有。
"""
import html
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from tower_app.features.web.core.mirror_csp import csp_remote
from tower_app.features.web.core.ui_theme import TOKENS

DEFAULT_URL = "https://web.crossdesk.cn"
SCHEMES = ("https", "http")
_NETLOC_RE = re.compile(r"^(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::\d{1,5})?$")
E = html.escape

_cache = {}  # path -> ((mtime_ns, size), {key: value})


def env_path():
    """配置文件路径：调用时读 TOWER_CROSSDESK_ENV；默认 <仓库根>/.local/crossdesk.env（worktree 里截回主仓库，与 tower.env 一致）。"""
    override = os.environ.get("TOWER_CROSSDESK_ENV")
    if override:
        return Path(override)
    repo = str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0]
    return Path(repo) / ".local" / "crossdesk.env"


def _parse(text):
    """KEY=VALUE，# 注释，值可带引号；与 local_config 同一套写法（这里不 import 它，免得两个配置文件互相耦合）。"""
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
    except (OSError, ValueError):  # 读不了 / 不是 UTF-8 一律当没有：页面不能因为配置坏了打不开
        return {}
    _cache[path] = (stamp, values)
    return values


def _get(key):
    if key in os.environ:  # 存在即生效，空串表示显式停用
        return os.environ[key].strip()
    return (_file_values(env_path()).get(key) or "").strip()


def safe_url(value):
    """只放行 http/https 且带主机名；其余（javascript:、data:、空、坏 URL）回退默认值。"""
    value = (value or "").strip()
    try:
        u = urlsplit(value)
    except ValueError:
        return DEFAULT_URL
    if u.scheme.lower() not in SCHEMES or not u.netloc or not _NETLOC_RE.fullmatch(u.netloc):
        return DEFAULT_URL
    return value.rstrip("/")


def origin(url):
    """配置值的源站（scheme://host[:port]），给 CSP 的 frame-src 用；坏值按默认值算。"""
    u = urlsplit(safe_url(url))
    return f"{u.scheme.lower()}://{u.netloc}"


def config():
    """-> {"url", "origin", "device", "password", "env"}：url/origin 已过 scheme 校验，缺设备号时 device 为空串。"""
    url = safe_url(_get("CROSSDESK_URL"))
    return {"url": url, "origin": origin(url), "device": _get("CROSSDESK_DEVICE_ID"),
            "password": _get("CROSSDESK_PASSWORD"), "env": str(env_path())}


_CSS = """html,body{height:100%;margin:0}
body{display:flex;flex-direction:column;background:var(--bg);color:var(--fg);font:14px/1.5 var(--sans)}
.rd-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:calc(6px + env(safe-area-inset-top)) calc(10px + env(safe-area-inset-right)) 6px calc(10px + env(safe-area-inset-left));border-bottom:1px solid var(--line);background:var(--card)}
.rd-bar a,.rd-bar button{display:inline-flex;align-items:center;height:28px;padding:0 10px;border:1px solid var(--line);border-radius:8px;background:none;color:var(--fg);font:inherit;font-size:13px;text-decoration:none;cursor:pointer}
.rd-bar a:hover,.rd-bar button:hover{background:var(--sunk)}
.rd-sp{flex:1}
.rd-warn{padding:8px 10px;border-bottom:1px solid var(--line);background:var(--sunk);color:var(--fg);font-size:13px}
.rd-warn code{font:12px/1.4 var(--mono)}
.rd-frame{flex:1;min-height:0;width:100%;border:0;background:var(--bg)}"""

_JS = """<script>(function(){function copy(b,t){function done(ok){b.textContent=ok?"已复制":"复制失败";setTimeout(function(){b.textContent=b.dataset.label},1600)}
if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(t).then(function(){done(true)},function(){done(false)});return}
try{var a=document.createElement("textarea");a.value=t;a.style.position="fixed";a.style.opacity="0";document.body.appendChild(a);a.select();done(document.execCommand("copy"));a.remove()}catch(e){done(false)}}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-copy]");if(!b)return;copy(b,b.dataset.copy||"")})})()</script>"""


def page(pane="", cfg=None):
    """远程桌面页整页 HTML：顶部窄控制栏（返回会话 / 设备号 + 复制 / 复制密码 / 官方页新窗口）+ 全高 iframe。"""
    cfg = cfg or config()
    back = f"/s/{html.escape(pane, quote=True)}" if pane else "/s"
    url = cfg["url"]
    device, password = cfg["device"], cfg["password"]
    bar = [f'<a class="rd-back" href="{back}" title="返回会话">← 返回</a>',
           f'<a class="rd-open" href="{E(url, quote=True)}" target="_blank" rel="noopener noreferrer" title="新窗口打开官方页">新窗口</a>']
    if device:
        bar.insert(1, f'<button type="button" class="rd-copy" data-copy="{E(device)}" data-label="复制 ID">复制 ID</button>')
        if password:
            bar.insert(2, f'<button type="button" class="rd-pw" data-copy="{E(password)}" data-label="复制密码">复制密码</button>')
    warn = ("" if device else
            f'<div class="rd-warn">还没配置设备 ID：把 <code>CROSSDESK_DEVICE_ID</code>（和 <code>CROSSDESK_PASSWORD</code>）写进 '
            f'<code>{E(cfg["env"])}</code>，刷新本页即可。下面可以先在官方页里手动登录。</div>')
    body = (f'<iframe class="rd-frame" src="{E(url, quote=True)}" title="CrossDesk 远程桌面" '
            f'referrerpolicy="no-referrer" allow="clipboard-write; fullscreen"></iframe>')
    title = f'远程桌面 · {E(device)}' if device else "远程桌面"
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<title>{title}</title><style>{TOKENS}{_CSS}</style></head><body>'
            f'<div class="rd-bar">{"".join(bar)}</div>{warn}{body}{_JS}</body></html>')


def csp(cfg=None):
    """这一页的 CSP：在 CSP_BOARD 上只放行配置的源站做 frame-src。"""
    return csp_remote((cfg or config())["origin"])
