"""mirror_widget.py — 聊天气泡内嵌交互卡片（借鉴 Alma Widget）：
支持两种入口：
1. 气泡直出：```tower-widget [标题] 代码块；
2. 本地文件：回复中出现 .local/widgets/<name>.html 路径时自动展开为同款交互卡片。
卡片运行在 <iframe sandbox="allow-scripts">（不含 allow-same-origin），通过 postMessage 同步高度、主题变量和 sendPrompt。
"""
import hashlib
import html
import os
import re
import stat
from collections import OrderedDict
from contextlib import ExitStack, contextmanager
from pathlib import Path
import threading

from tower_app.features.web.core.mirror_docs import main_repo

MAX_BYTES = 256 * 1024
MAX_CARDS_PER_MSG = 8
MAX_CACHE = 512
WIDGET_URL_PREFIX = "/_a/w/"
WIDGET_CSP = "sandbox allow-scripts; default-src 'unsafe-inline' data: blob:; frame-ancestors 'self'"
_CACHE = OrderedDict()
_CACHE_LOCK = threading.Lock()
_WID_PATH = re.compile(r"^/_a/w/([0-9a-f]{12})\.html$")
_HTML_TAG = re.compile(r"<[^>]+>")
_TITLE_COMMENT = re.compile(r"^\s*<!--\s*title\s*:\s*([^\n]{1,80}?)\s*-->\s*", re.I)
_EXPAND_ICON = (
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>'
)
_FOLD_ICON = (
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="m6 9 6 6 6-6"/></svg>'
)

_FRAME_PREFIX = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{
  --background:transparent;--foreground:#1a1a1a;--card:transparent;--card-foreground:#1a1a1a;
  --primary:#7299a0;--primary-foreground:#ffffff;--secondary:#e8ecf1;--secondary-foreground:#1e293b;
  --muted:#f1f5f9;--muted-foreground:#64748b;--border:#e2e8f0;--input:#e2e8f0;--ring:#cbd5e1;
  --radius:8px;--chart-1:#e07a5f;--chart-2:#3d9ea0;--chart-3:#2d5f6e;--chart-4:#d4a843;--chart-5:#c98a4f;
  --font-sans:system-ui,-apple-system,"SF Pro Text","PingFang SC",sans-serif;
  --font-mono:"SF Mono",ui-monospace,Menlo,monospace;
}
html,body{margin:0;padding:0;color-scheme:light dark;background:transparent!important;color:var(--foreground);font-family:var(--font-sans);font-size:13.5px;line-height:1.55;-webkit-font-smoothing:antialiased}
*{box-sizing:border-box}
#twg-root{padding:12px 14px}
button{font-family:inherit;cursor:pointer}
@media(max-width:600px),(pointer:coarse){button{min-height:40px}}
</style>
</head>
<body>
<div id="twg-root">"""

_FRAME_SUFFIX = r"""</div>
<script>
(function(){
var WID=__WID__;
var lastH=0;
function report(){
  var r=document.getElementById("twg-root");
  var h=r?Math.ceil(r.getBoundingClientRect().height):Math.ceil(document.documentElement.scrollHeight);
  if(h>0&&h!==lastH){lastH=h;window.parent.postMessage({type:"twg-size",wid:WID,h:h},"*")}
}
if(typeof ResizeObserver==="function"){
  var ro=new ResizeObserver(report);
  ro.observe(document.getElementById("twg-root")||document.body);
}
window.addEventListener("load",report);
var ticks=0,iv=setInterval(function(){report();if(++ticks>=40)clearInterval(iv)},300);
var pws=[];
document.addEventListener("input",function(e){
  var el=e.target;
  if(!el||(el.type!=="password"&&pws.indexOf(el)<0))return;
  if(pws.indexOf(el)<0)pws.push(el);
  el._twgSecret=el.value;
},true);
function redact(text){
  if(typeof text!=="string")return "";
  var dots="\u2022\u2022\u2022\u2022\u2022\u2022";
  var all=pws.slice();
  document.querySelectorAll("input[type=password]").forEach(function(el){if(all.indexOf(el)<0)all.push(el)});
  all.forEach(function(el){
    [el.value,el._twgSecret].forEach(function(v){if(v)text=text.split(v).join(dots)});
  });
  return text;
}
window.sendPrompt=function(text){
  var clean=redact(String(text==null?"":text)).trim();
  if(!clean)return false;
  window.parent.postMessage({type:"twg-prompt",wid:WID,text:clean},"*");
  return true;
};
window.addEventListener("message",function(e){
  var d=e.data;
  if(e.source!==window.parent||!d||d.type!=="twg-theme")return;
  var st=document.documentElement.style;
  if(d.vars){for(var k in d.vars){if(d.vars[k])st.setProperty(k,d.vars[k])}}
  st.colorScheme=d.dark?"dark":"light";
  document.documentElement.setAttribute("data-theme",d.dark?"dark":"light");
  report();
});
document.addEventListener("keydown",function(e){
  if(e.key==="Escape")window.parent.postMessage({type:"twg-esc",wid:WID},"*");
});
window.parent.postMessage({type:"twg-ready",wid:WID},"*");
report();
})();
</script>
</body>
</html>"""


def widgets_root():
    env = os.environ.get("TOWER_WIDGETS_DIR", "").strip()
    return Path(env) if env else (main_repo() / ".local/widgets")


def _wid(fragment, title):
    return hashlib.sha1(f"{title}\0{fragment}".encode("utf-8", "replace")).hexdigest()[:12]


def _extract_title(fragment, title=""):
    t = (title or "").strip()[:80]
    m = _TITLE_COMMENT.match(fragment)
    if m:
        if not t:
            t = m.group(1).strip()[:80]
        fragment = fragment[m.end():]
    return fragment, t or "交互卡片"


def _srcdoc(fragment, wid):
    safe_wid = '"' + wid + '"'
    return _FRAME_PREFIX + fragment + _FRAME_SUFFIX.replace("__WID__", safe_wid)


def _put_cache(wid, doc_html):
    with _CACHE_LOCK:
        _CACHE[wid] = doc_html
        _CACHE.move_to_end(wid)
        while len(_CACHE) > MAX_CACHE:
            _CACHE.popitem(last=False)


def get_cached(wid):
    with _CACHE_LOCK:
        doc = _CACHE.get(wid)
        if doc is not None:
            _CACHE.move_to_end(wid)
        return doc


def reply(handler, path):
    """GET /_a/w/<12位hex>.html：以同源 HTTP 路由返回沙箱化交互卡片，兼容 Mac/iOS WKWebView。"""
    m = _WID_PATH.fullmatch(path or "")
    doc = get_cached(m.group(1)) if m else None
    if doc is None:
        return handler.reply(404, "not found", "text/plain; charset=utf-8")
    return handler.reply(
        200,
        doc,
        "text/html; charset=utf-8",
        extra=[("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff")],
        csp=WIDGET_CSP,
        inject_ui=False,
    )


def render_card(raw_html, title=""):
    """把 HTML 片段包装成受控沙箱交互卡片（不含 allow-same-origin），通过 /_a/w/<wid>.html 路由加载。"""
    frag = (raw_html or "").strip()
    if not frag or len(frag.encode("utf-8", "replace")) > MAX_BYTES:
        return ""
    frag, label = _extract_title(frag, title)
    wid = _wid(frag, label)
    _put_cache(wid, _srcdoc(frag, wid))
    esc_title = html.escape(label, quote=True)
    return (
        f'<div class="twg" data-wid="{wid}" data-title="{esc_title}">'
        f'<div class="twg-h">'
        f'<span class="twg-t">{esc_title}</span>'
        f'<span class="twg-acts">'
        f'<button type="button" class="twg-btn twg-exp" aria-label="放大查看" title="放大查看">{_EXPAND_ICON}</button>'
        f'<button type="button" class="twg-btn twg-fold" aria-label="收起或展开" title="收起/展开">{_FOLD_ICON}</button>'
        f'</span></div>'
        f'<div class="twg-b">'
        f'<iframe class="twg-fr" sandbox="allow-scripts" loading="lazy" '
        f'referrerpolicy="no-referrer" title="{esc_title}" src="{WIDGET_URL_PREFIX}{wid}.html"></iframe>'
        f'</div></div>'
    )


def render_fenced(lang_raw, escaped_lines):
    """处理 mirror_md 的 ```tower-widget [标题] 代码块。"""
    parts = lang_raw.strip().split(None, 1)
    title = parts[1].strip() if len(parts) > 1 else ""
    raw_html = html.unescape("\n".join(escaped_lines))
    return render_card(raw_html, title)


@contextmanager
def _open_widget(root, relative):
    parts = relative.split("/")
    if not relative.lower().endswith((".html", ".htm")):
        raise ValueError("not html")
    if any(not p or p.startswith(".") or p in (".", "..") or any(ord(c) < 32 for c in p) for p in parts):
        raise ValueError("invalid path")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with ExitStack() as stack:
        fd = os.open(root, flags | os.O_DIRECTORY)
        stack.callback(os.close, fd)
        for part in parts[:-1]:
            fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            stack.callback(os.close, fd)
        filefd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
        stack.callback(os.close, filefd)
        st = os.fstat(filefd)
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > MAX_BYTES:
            raise ValueError("invalid file")
        with os.fdopen(filefd, "rb", closefd=False) as stream:
            yield stream.read(MAX_BYTES + 1)


def _read_widget_file(root, rel):
    try:
        with _open_widget(root, rel) as data:
            if len(data) > MAX_BYTES:
                return None
            return data.decode("utf-8", "replace")
    except (OSError, ValueError):
        return None


def file_cards(rendered_html):
    """扫描已渲染气泡里的 .local/widgets/<name>.html 路径，原地追加对应的内嵌交互卡片。"""
    if ".local/widgets/" not in rendered_html and "widgets/" not in rendered_html:
        return rendered_html
    root = widgets_root()
    if not root.is_dir():
        return rendered_html
    prefixes = [str(root) + "/"]
    try:
        if root.is_relative_to(Path.home()):
            prefixes.append("~/" + str(root.relative_to(Path.home())) + "/")
    except ValueError:
        pass
    seen, cards = set(), []
    text_only = "\n".join(_HTML_TAG.split(rendered_html))
    for prefix in prefixes:
        if prefix not in text_only:
            continue
        pat = re.compile(re.escape(prefix) + r"([^\s<>\"'`),，。；）\]]+\.html?)", re.I)
        for m in pat.finditer(text_only):
            if len(cards) >= MAX_CARDS_PER_MSG:
                break
            rel = html.unescape(m.group(1))
            if rel in seen:
                continue
            raw = _read_widget_file(root, rel)
            if not raw:
                continue
            seen.add(rel)
            stem = Path(rel).stem
            card = render_card(raw, stem)
            if card:
                cards.append(card)
        if len(cards) >= MAX_CARDS_PER_MSG:
            break
    if not cards:
        return rendered_html
    return rendered_html + "".join(cards)
