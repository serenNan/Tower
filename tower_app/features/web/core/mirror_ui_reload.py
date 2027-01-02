"""镜像前端内容版本、纯样式无感热换与现场保留自动更新。

将 VERSION（前端 JS/模板内容哈希）与 CSS_VERSION（前端 CSS 内容哈希）与进程启动时间解耦：
- 纯后端改动重启：两号均不变，页面零刷新零卡顿，仅自动续新 CSRF 令牌；有新提交时弹出轻量更新浮窗；
- 纯样式改动：仅 CSS_VERSION 变，前端立刻拉取 /mirror/css 静默热替换，零闪烁不丢现场；
- JS/结构改动：VERSION 变，空闲后立刻更新并在刷新前后自动保存/还原草稿与滚动位置，完成后展示更新浮窗。
"""
import hashlib
import json
import re
import time

from . import mirror_plugins as plugins
from . import mirror_ui_hold as hold
from . import mirror_update_notice as notice
from . import ui_prefs

HEADER = 'X-Tower-Mirror-Version'
CSS_HEADER = 'X-Tower-Mirror-Css'
CSRF_HEADER = 'X-Tower-Csrf'
REV_HEADER = notice.REV_HEADER


def _compute_versions():
    """按实际前端 JS/模板与 CSS 内容计算稳定短哈希；启动时算一次，异常时回退时间戳。"""
    try:
        from tower_app.features.web.chat import mirror_sessions_ui as sui
        from tower_app.features.web.core import mirror_nav, mirror_offline
        css_parts = [sui.page_css(), getattr(mirror_nav, "CSS", ""), mirror_offline.CSS, notice.CSS]
        js_parts = [sui.page_js(), sui.SAY, getattr(mirror_nav, "DOCK_JS", ""), mirror_offline.JS, notice.JS]
        for _, frag in plugins.collect("page.css")[0]:
            if frag:
                css_parts.append(str(frag))
        for _, frag in plugins.collect("page.js")[0]:
            if frag:
                js_parts.append(str(frag))
        css_h = hashlib.sha256("\n".join(css_parts).encode("utf-8", "ignore")).hexdigest()[:12]
        js_h = hashlib.sha256("\n".join(js_parts).encode("utf-8", "ignore")).hexdigest()[:12]
        return js_h, css_h
    except Exception:  # noqa: BLE001 极端精简测试环境兜底
        ts = str(time.time_ns())
        return ts, ts


VERSION, CSS_VERSION = _compute_versions()


def current_css():
    """供 GET /mirror/css 返回最新全站会话页样式（核心 + 导航 + 断连 + 更新浮窗 + 已启用插件）。"""
    from tower_app.features.web.chat import mirror_sessions_ui as sui
    from tower_app.features.web.core import mirror_nav, mirror_offline
    parts = [sui.page_css(), getattr(mirror_nav, "CSS", ""), mirror_offline.CSS, notice.CSS]
    for _, frag in plugins.collect("page.css")[0]:
        if frag:
            parts.append(str(frag))
    from .mirror_settings import scale
    return scale("\n".join(parts))  # 和整页注入时一样跟界面字号走：它会顶替页面原来那份


# 整段须短于 page_assets.MIN（4096 字节），留在页面内联执行；重 UI 逻辑在 mirror_update_notice.py。
JS = (
    r'''(function(){var version=__MIRROR_VERSION__,CV=__MIRROR_CSS__,RV=__MIRROR_REV__,P='',NR='',N=Date.now,LS=N(),LP=0,LK=0,RT=0,LF=-1e9,'''
    r'''W=new WeakSet(),C=new WeakSet(),NF=window.fetch,M=null,D=document,H=window,O={credentials:'same-origin',cache:'no-store'};'''
    r'''try{if(H.top!==H)M=H.top.__towerMirrorReload}catch(e){}'''
    r'''function on(e,k,f,c){e.addEventListener(k,f,c)}'''
    r'''function ds(){var r=D,o=[];try{r=H.top.document}catch(e){}'''
    r'''function v(d){if(!d||o.indexOf(d)>=0)return;o.push(d);wt(d);'''
    r'''[].forEach.call(d.querySelectorAll('iframe'),function(f){try{v(f.contentDocument)}catch(e){}})}'''
    r'''v(r);return o}'''
    r'''function wt(d){if(W.has(d))return;W.add(d);'''
    r'''on(d,'keydown',function(){LK=N()},true);on(d,'input',function(){LK=N()},true);'''
    r'''on(d,'compositionstart',function(){C.add(d)},true);on(d,'compositionend',function(){C.delete(d);LK=N()},true);'''
    r'''on(d,'load',ds,true)}'''
    r'''function busy(){var a=ds();if(N()-LK<3000)return 1;'''
    r'''return a.some(function(d){var w=d.defaultView,s=d.getSelection(),ae=d.activeElement,an=d.getElementById('an-ta');'''
    r'''return (w&&w.__towerHold&&w.__towerHold())||C.has(d)||(s&&!s.isCollapsed)||'''
    r'''(ae&&typeof ae.selectionStart==='number'&&ae.selectionStart!==ae.selectionEnd)||'''
    r'''(an&&!an.readOnly&&an.value)||d.hasParkedAttachments||!!d.querySelector('.atts .att,.me.pend')})}H.__tnBusy=busy;'''
    r'''function rd(){var t=D.getElementById('ta');if(!t)return;try{var v=H.sessionStorage.getItem('mirror-draft:/todo');'''
    r'''if(v!==null){t.value=v;H.sessionStorage.removeItem('mirror-draft:/todo')}}catch(e){}}'''
    r'''function go(f){RT=0;if(!P||N()-LF<30000)return;'''
    r'''if(!f&&!D.hidden&&H.__tnU&&H.__tnU.prompt)return;'''
    r'''if((!f&&busy())||ds().some(function(d){return d.readyState==='loading'})){RT=setTimeout(function(){go(f)},500);return}'''
    r'''try{var k='mirror-reloaded:'+P,dn=H.sessionStorage.getItem(k);if(dn==='2')return;var sf=!dn&&ro(),u=H.__tnU;'''
    r'''ds().forEach(function(d){var t=d.getElementById('ta');if(t)H.sessionStorage.setItem('mirror-draft:/todo',t.value)});'''
    r'''if(u){u.saveSnap();if(NR&&RV&&NR!==RV)u.markPending(RV,NR)}'''
    r'''H.sessionStorage.setItem(k,sf?'1':'2')}catch(e){return}'''
    r'''LF=N();if(sf)location.replace(location.href);else location.reload()}'''
    r'''function ro(){try{return !/Chrome\//.test(navigator.userAgent)&&!location.hash&&!H.scrollY&&performance.now()>6000&&!!location.replace}catch(e){return 0}}'''
    r'''function obs(r){if(M){M(r);return}if(!r.ok)return;'''
    r'''if(r.url&&new URL(r.url,location.href).origin!==location.origin)return;'''
    r'''var u=H.__tnU,tk=r.headers.get('X-Tower-Csrf');if(tk&&u&&u.csrf)u.csrf(tk,ds());'''
    r'''if(H.__tnPrefs)H.__tnPrefs.seen(r.headers.get('X-Tower-Prefs'),tk);'''
    r'''var nx=r.headers.get('X-Tower-Mirror-Version');if(!nx)return;var nr=r.headers.get('X-Tower-Mirror-Rev')||'';LS=N();'''
    r'''if(nx!==version){P=nx;if(nr)NR=nr;var dn='';try{dn=H.sessionStorage.getItem('mirror-reloaded:'+nx)||''}catch(e){}if(dn==='2')return;'''
    r'''if(u&&u.prompt&&!D.hidden&&dn!=='1'){u.prompt(RV,NR||nx,function(){go(1)});return}if(!RT)go(dn==='1'?1:0);return}'''
    r'''var nc=r.headers.get('X-Tower-Mirror-Css');if(CV&&nc&&nc!==CV){if(u&&u.hot)u.hot(nc,NF,function(){CV=nc;if(nr&&RV&&nr!==RV){var o=RV;RV=nr;u.notify(o,nr,'css')}});return}'''
    r'''if(RV&&nr&&nr!==RV){var o=RV;RV=nr;if(u)u.notify(o,nr,'backend')}}'''
    r'''H.fetch=function(u,o){var url=typeof u==='string'||u instanceof URL?String(u):u.url,'''
    r'''m=(o&&o.method)||(u&&u.method)||'GET',ok=0;try{ok=new URL(url,location.href).origin===location.origin}catch(e){}'''
    r'''return NF.apply(this,arguments).then(function(r){if(ok&&m.toUpperCase()==='GET')obs(r);return r})};'''
    r'''function pr(){var n=N();if(n-LS>=60000&&n-LP>=60000){LP=n;H.fetch('/mirror/version',O).catch(function(){})}}'''
    r'''function hb(){pr();setTimeout(hb,60000)}on(D,'DOMContentLoaded',rd);if(M)return;'''
    r'''H.__towerMirrorReload=obs;ds();setTimeout(hb,60000);on(D,'visibilitychange',function(){if(D.hidden){if(P&&!RT)go()}else{ds();pr()}})})()'''
)


def script(version=None, css_version=None, rev=None):
    v = VERSION if version is None else version
    cv = CSS_VERSION if (version is None and css_version is None) else (css_version or "")
    rv = notice.REV if (version is None and rev is None) else (rev or "")
    body = (
        JS.replace('__MIRROR_VERSION__', json.dumps(v))
        .replace('__MIRROR_CSS__', json.dumps(cv))
        .replace('__MIRROR_REV__', json.dumps(rv))
    )
    return '<script id="mirror-autoreload">' + body + '</script>'


def _prefs_only(data):
    """不自动更新的页面，只要带设置面板（主人页才有），也要跟着同步外观。"""
    text = data.decode('utf-8', 'replace') if isinstance(data, bytes) else data
    if 'id="stg"' not in text:
        return data
    return re.sub(r'(<head\b[^>]*>)', lambda m: m[0] + ui_prefs.script(own=True), text, count=1, flags=re.I)


def inject(data, path):
    """只注入镜像主页面，原始文档内容 iframe 沿用父页控制器。"""
    if path not in ('/', '/s', *hold.PATHS, *plugins.RELOAD_PAGES) and not re.fullmatch(r'/s/[^/]+', path):
        return _prefs_only(data)
    text = data.decode('utf-8') if isinstance(data, bytes) else data
    return re.sub(
        r'(<head\b[^>]*>)',
        lambda m: m[0] + ui_prefs.script() + script() + hold.script(path) + notice.CSS_HTML + notice.JS,
        text,
        count=1,
        flags=re.I,
    )
