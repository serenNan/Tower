"""mirror_live.py — 讲解页自动刷新：/v 版本探针 + 注入 /f/ html 的轮询脚本（给 mirror_server.py 用）。
文件变了就原位 reload（记住滚动位置）；同编号出了更新的一份就跳过去。"""
import html, json, os, re

import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.home.stage_bar as stage_bar
import tower_app.features.web.core.mirror_offline as offline
import tower_app.features.web.core.mirror_ui_viewer as viewer
import tower_app.features.web.core.mirror_pwa as mirror_pwa
from tower_plugins.docs.mirror_reader_page import CSS as READER_CSS, JS as READER_JS
from tower_plugins.docs.mirror_ver_js import CSS as VER_CSS, JS as VER_JS

SCRIPT = """<script>(function(){try{
var P=location.pathname,K="mirror-scroll:"+P,KD="mirror-det:"+P,m0=null,l0=null,b=document.createElement("div"),emb=/[?&]embed\\b/.test(location.search);
b.textContent="自动刷新中";
b.style.cssText="position:fixed;right:8px;bottom:8px;z-index:99999;padding:2px 8px;font:12px sans-serif;color:#fff;background:#000;opacity:.35;border-radius:10px;pointer-events:none";
b.style.transition="opacity .6s";if(emb&&innerWidth<900)b.style.display="none";(document.body||document.documentElement).appendChild(b);setTimeout(function(){b.style.opacity="0"},2000);  // 只在打开时闪 2 秒，不常驻挡字；窄屏嵌在阅读器里不显示，免得压正文
try{var y=sessionStorage.getItem(K);if(y!==null){sessionStorage.removeItem(K);window.scrollTo(0,+y)}}catch(e){}
try{var dj=sessionStorage.getItem(KD);if(dj!==null){sessionStorage.removeItem(KD);var ds=document.querySelectorAll("details");JSON.parse(dj).forEach(function(i){if(ds[i])ds[i].open=true})}}catch(e){}
function go(f){b.textContent="有更新，正在刷新…";b.style.display="";b.style.opacity=".35";f()}
function keep(){try{var o=[];[].forEach.call(document.querySelectorAll("details"),function(d,i){if(d.open)o.push(i)});sessionStorage.setItem(KD,JSON.stringify(o))}catch(e){}}
function tick(){if(document.hidden)return;
fetch("/v"+P.slice(2),{cache:"no-store",credentials:"same-origin"}).then(function(r){return r.json()}).then(function(d){
if(m0===null){m0=d.m;l0=d.latest;return}
if(!/[?&]embed\\b/.test(location.search)&&d.latest!==l0)go(function(){try{sessionStorage.setItem("tn-dv-auto","1")}catch(e){}location.href=d.latest});
else if(d.m!==m0)go(function(){try{sessionStorage.setItem(K,String(window.scrollY));sessionStorage.setItem("tn-dv-auto","1")}catch(e){}keep();location.reload()})
}).catch(function(){})}
setInterval(tick,3000);tick()}catch(e){}})();</script>"""


CHAT_BTN = ('<a href="{}" style="position:fixed;top:calc(10px + env(safe-area-inset-top));right:10px;z-index:99999;'
            'display:flex;align-items:center;min-height:44px;padding:0 18px;border-radius:999px;background:#0d0d0d;color:#fff;'
            'font:600 15px -apple-system,sans-serif;text-decoration:none;box-shadow:0 4px 16px rgba(0,0,0,.28)">对话 ›</a>')


EMBED_CSS = """<style>@media (max-width:899px){html,body{max-width:100%;overflow-x:hidden}body{min-width:0!important;width:auto!important;margin:0;padding:12px}
img,svg,video,canvas{max-width:100%!important;height:auto!important}.zoom img{max-width:none!important;height:auto!important}table,pre{display:block;max-width:100%;overflow-x:auto}th,td{min-width:7em;overflow-wrap:anywhere}pre{white-space:pre;word-break:normal}
table{background:linear-gradient(to right,var(--bg,Canvas) 30%,transparent) 0 0/2.4em 100% no-repeat local,linear-gradient(to left,var(--bg,Canvas) 30%,transparent) 100% 0/2.4em 100% no-repeat local,linear-gradient(to right,rgba(127,127,127,.35),transparent) 0 0/.8em 100% no-repeat scroll,linear-gradient(to left,rgba(127,127,127,.35),transparent) 100% 0/.8em 100% no-repeat scroll;background-attachment:local,local,scroll,scroll}
[style*="width"],.container,main,.wrap,.page{max-width:100%!important;box-sizing:border-box}}</style>"""
VIEWPORT = '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">'
# 字号：嵌入页 zoom = 设置倍率（同源 localStorage tn-ui，父页改设置靠 storage 事件跟）× 宽屏基础放大系数 k。
# k 让讲解页正文跟全站 --fz 同档：父页宽 >900px 时目标 t=15~17px（同 ui_theme 的 clamp）；m = 页面所有正文文字（跳过标题/代码/脚本，不挑 p/td 标签）按字数加权的平均字号，
# k=t/m（夹在 0.85~1.7）；手机（父页 <=900px）k=1 不动。DOMContentLoaded 就算（不等图片），load / resize 再算一次。
ZOOM = ('<script>(function(){var H=document.documentElement,L=/TowerLite\\//.test(navigator.userAgent);'
        'function tgt(){if(L)return 17;var w=innerWidth;try{w=parent.innerWidth}catch(e){}return w<901?0:Math.min(17,15+(w-901)*.0021)}'
        'function avg(){var b=document.body;if(!b)return 0;var s=0,n=0,w=document.createTreeWalker(b,4),x;'
        'while((x=w.nextNode())&&n<20000){var t=x.nodeValue.trim().length,e=x.parentElement;if(t<2||!e||e.closest("h1,h2,h3,h4,h5,h6,pre,code,script,style,noscript,svg"))continue;'
        's+=t*parseFloat(getComputedStyle(e).fontSize);n+=t}return n?s/n:0}'
        'function z(){var u=1;try{var v=+localStorage.getItem("tn-ui");if([90,100,115,130,145].indexOf(v)>-1)u=v/100}catch(e){}if(L)u*=.9;'
        'H.style.zoom="1";var t=tgt(),k=1,m=t&&avg();if(m)k=Math.min(Math.max(t/m,.85),1.7);H.style.zoom=u*k===1?"":String(+(u*k).toFixed(3));H.dataset.k=k.toFixed(3)}'
        'z();addEventListener("storage",function(e){if(e.key==="tn-ui")z()});addEventListener("resize",z);addEventListener("load",z);document.addEventListener("DOMContentLoaded",z)})()</script>')


# 按旧模板写的 html 自带点图放大（.zm），只补样式；其余讲解页用全站共用的看大图
OWN_ZOOM_CSS = '<style>.zm{position:fixed;inset:0;z-index:9998;background:rgba(0,0,0,.92);overflow:auto;padding:12px;cursor:zoom-out;-webkit-overflow-scrolling:touch}.zmb{display:inline-block;min-width:100%}.zm img{display:block;max-width:none;height:auto}</style>'

def embed_head(s):
    """/docs 阅读视图 iframe 嵌入（?embed=1）：</head> 前补 viewport（原页没有才补）和手机适配样式，只窄屏生效。"""
    own = "function zr(e)" in s
    add = ("" if re.search(r"<meta[^>]+name=[\"']?viewport", s, re.I) else VIEWPORT) + EMBED_CSS + ZOOM + (OWN_ZOOM_CSS if own else viewer.DOC_HEAD)
    i = s.lower().find("</head>")
    return s[:i] + add + s[i:] if i >= 0 else add + s


def inject(data, chat=None, embed=False):
    """html 字节 -> 在 </body> 前（找不到就文末）插入 SCRIPT，有对话页就再加右上角「对话 ›」按钮；原文件不动。"""
    s = mirror_pwa.inject(data.decode("utf-8", errors="replace"), fill=not embed)
    if embed:
        s = embed_head(s)
    add = (CHAT_BTN.format(html.escape(chat)) if chat else "") + SCRIPT + READER_CSS + READER_JS + VER_CSS + VER_JS + offline.CSS_HTML + offline.HTML + offline.JS + offline.CONTRAST
    i = s.lower().rfind("</body>")
    return (s[:i] + add + s[i:] if i >= 0 else s + add).encode()


def latest_url(col, real):
    """FLAT 栏目里 `#N *.html|*.md`（讲解页）-> 同编号 mtime 最新那份的 /f/ url；其余就是自己。"""
    root, name = os.path.dirname(real), os.path.basename(real)
    source = docs.split(real)
    m = re.match(r"#([0-9]+|[A-Z]+) ", name)
    flat = source and ("/" not in source[1] or source[1].startswith("@worktree/") and source[1].count("/") == 2)
    if col in docs.FLAT and m and flat:
        pre = f"#{m.group(1)} "
        c = [f for f in os.listdir(root) if f.startswith(pre) and f.lower().endswith((".html", ".md")) and stage_bar.is_page(os.path.join(root, f))
             and docs.to_url(os.path.join(root, f)) and os.path.isfile(os.path.join(root, f))]
        if c:
            return docs.to_url(os.path.join(root, max(c, key=lambda f: os.path.getmtime(os.path.join(root, f)))))
    return docs.to_url(real)


def probe(col, real):
    return json.dumps({"m": str(os.stat(real).st_mtime_ns), "latest": latest_url(col, real)})
