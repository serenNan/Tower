"""ui_prefs.py — 主人的外观偏好多端同步：任一端改了主题、左栏、顶栏等，其他开着的页面几秒内当场套用，不刷新。

服务端：一份 .local/ui-prefs.json（路径可用 TOWER_UI_PREFS 改）= {"rev": 版本号, "keys": {名字: {"v": 字符串或 null, "r": 改它时的版本号}}}。
- 按项合并，后写的赢；null = 用户点了「恢复默认」，跟「从没设过」不是一回事。
- 版本号取毫秒时间且只增不减：文件丢了重建，也不会比各端记着的小。
- 只有过了主人那道门的请求才走得到 /ui-prefs（公网没令牌 404、写要 CSRF）；访客页不注入这里的脚本，也收不到版本号。

页面端：各项设置照旧只管读写 localStorage、听 storage 事件，不用知道有同步这回事。
- 写：拦下 SYNC 里的键，攒 300ms 发一次；没发成的记着，下次接着发，期间不会被别端的旧值盖掉。
- 收：借页面本来就在发的请求，回包头里的版本号比手上的新就取一次差额，写进 localStorage 再补一个 storage 事件。
- 首次：服务端没有的项，由用户真正在操作的那一端补上；要盖掉本端原有设置时先留一份在 tn-prefs-old。
要多同步一项：在 SYNC 加键名，并保证它的脚本听 storage 事件。
"""
import fcntl
import json
import os
import shutil
import threading
import time
from pathlib import Path

from tower_app.features.web.core import fail_log, safe_save

PATH = "/ui-prefs"
HEADER = "X-Tower-Prefs"
BODY_MAX, VALUE_MAX = 65536, 8192

# 各端共用。不在这里的都留在本机：手机底栏 tn-tabs、竖栏展开 tn-rail、栏宽和折叠、电脑/手机版式 tn-layout（换它要整页重载）
SYNC = ("tn-appearance", "tn-theme", "tn-theme-pal", "tn-bg-alpha", "tn-chat-style", "tn-nav", "tn-pins", "tower-tb", "tower.sessionSort")
# 屏幕大小差太多，手机和电脑各同步各的
SPLIT = ("tn-ui",)
SIZES = ("wide", "phone")
KEYS = frozenset(SYNC) | {f"{k}@{size}" for k in SPLIT for size in SIZES}
AS_JSON = {"tn-nav": dict, "tn-pins": list, "tower-tb": dict}

_lock = threading.Lock()
_cache = [None, None, {"rev": 0, "keys": {}}]  # 路径、文件戳、内容


def path():
    if override := os.environ.get("TOWER_UI_PREFS"):
        return Path(override)
    from tower_app.features.web.core import mirror_docs
    return mirror_docs.main_repo() / ".local" / "ui-prefs.json"


def _stamp(p):
    try:
        s = p.stat()
        return (s.st_mtime_ns, s.st_size, s.st_ino)
    except OSError:
        return None


def _parse(p):
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        rev, keys = d["rev"], d["keys"]
        good = {k: {"v": x["v"], "r": int(x["r"])} for k, x in keys.items() if k in KEYS and (x["v"] is None or isinstance(x["v"], str))}
        return {"rev": int(rev), "keys": good}
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        fail_log.note("外观偏好文件读不了，按没有处理")
    return {"rev": 0, "keys": {}}


def load():
    """当前内容（只读，别改它）。文件没变就用上次读的，每个回包都会问一次。"""
    p = path()
    with _lock:
        now = _stamp(p)
        if _cache[0] != p or _cache[1] != now or now is None:
            _cache[:] = [p, now, _parse(p) if now else {"rev": 0, "keys": {}}]
        return _cache[2]


def rev():
    return load()["rev"]


def since(n, d=None):
    """{"rev", "vals"}：版本 n 之后改过的项。"""
    d = d or load()
    return {"rev": d["rev"], "vals": {k: x["v"] for k, x in d["keys"].items() if x["r"] > n}}


def _ok(k, v):
    if k not in KEYS or v is not None and (not isinstance(v, str) or len(v) > VALUE_MAX):
        return False
    if v is None or k not in AS_JSON:
        return True
    try:
        return isinstance(json.loads(v), AS_JSON[k])
    except (ValueError, RecursionError):
        return False


def save(vals, seed=False):
    """按项写入，返回写完的内容。seed：只补还没有的，已有的不动。值都没变就不涨版本号。"""
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(p.name + ".lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = _parse(p)
        todo = {k: v for k, v in vals.items() if (k not in d["keys"] if seed else k not in d["keys"] or d["keys"][k]["v"] != v)}
        if todo:
            if not d["rev"] and p.exists():
                shutil.copyfile(p, p.with_name(p.name + ".bad"))  # 读不懂的那份留着，别直接盖掉
            d["rev"] = max(d["rev"] + 1, int(time.time() * 1000))
            d["keys"].update({k: {"v": v, "r": d["rev"]} for k, v in todo.items()})
            safe_save.write(p, json.dumps(d, ensure_ascii=False))
        return d


def post(body):
    """-> (状态码, 回包)。body = {"set": {名字: 值或 null}, "seed": 可选, "since": 本端版本}；回包带上本端还没拿到的别端改动。"""
    vals = body.get("set") if isinstance(body, dict) else None
    n = body.get("since", 0) if isinstance(body, dict) else 0
    if not isinstance(vals, dict) or type(n) is not int:
        return 400, {"error": "格式不对"}
    good = {k: v for k, v in vals.items() if _ok(k, v)}  # 单项坏了只丢那一项，不拖累别的
    try:
        return 200, since(n, save(good, body.get("seed") is True) if good else None)
    except OSError:
        fail_log.note("外观偏好没存上")
        return 500, {"error": "没存上"}


def _js(v):
    return json.dumps(v, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


JS = r'''(function(){
if(window.__tnPrefs)return;
var S=__SYNC__,SP=__SPLIT__,LS;try{LS=window.localStorage;LS.getItem('tn-theme')}catch(e){return}
var boot=window.__tnPrefsBoot,D=document,top0=null,busy=0,sending=0,timer=0,fails=0,rest=0,tok='',TR='tn-prefs-rev',TD='tn-prefs-dirty',TS='tn-prefs-seeded',TO='tn-prefs-old';
var size=Math.min(screen.width,screen.height)<600&&matchMedia('(pointer:coarse)').matches?'phone':'wide';
try{if(window.top!==window)top0=window.top.__tnPrefs||null}catch(e){}
var gi=Storage.prototype.getItem,si=Storage.prototype.setItem,ri=Storage.prototype.removeItem;
function get(k){try{return gi.call(LS,k)}catch(e){return null}}
function put(k,v){try{if(v===null)ri.call(LS,k);else si.call(LS,k,v);return true}catch(e){return false}}
function wire(k){return S.indexOf(k)>=0?k:SP.indexOf(k)>=0?k+'@'+size:''}
function local(w){var i=w.lastIndexOf('@');return i<0?w:w.slice(i+1)===size?w.slice(0,i):''}
function rev(){return +get(TR)||0}
function dirty(){try{var d=JSON.parse(get(TD));return Array.isArray(d)?d:[]}catch(e){return []}}
function mark(k){if(top0)return top0.mark(k);var d=dirty();if(d.indexOf(k)<0){d.push(k);put(TD,JSON.stringify(d))}later(300)}
function later(ms){clearTimeout(timer);timer=setTimeout(function(){timer=0;push()},ms)}
// 只看本页自己写的；别的窗口写的由它那边发
Storage.prototype.setItem=function(k,v){var on=this===LS&&!busy&&wire(String(k)),was=on?get(k):0;si.apply(this,arguments);if(on&&was!==String(v))mark(String(k))};
Storage.prototype.removeItem=function(k){var on=this===LS&&!busy&&wire(String(k)),was=on?get(k):null;ri.apply(this,arguments);if(on&&was!==null)mark(String(k))};
function take(d,quiet){
 if(!d||typeof d.rev!=='number'||d.rev<rev())return;  // 路上耽搁的旧回包：本端已经有更新的了
 var hold=dirty(),old={},first=!rev(),lost=0,held=0,ch=[];
 Object.keys(d.vals||{}).forEach(function(w){var k=local(w),v=d.vals[w],was;if(!k||!wire(k))return;if(hold.indexOf(k)>=0){held=1;return}was=get(k);if(was===v)return;
  if(was!==null){old[k]=was;lost=1}ch.push([k,was,v])});
 if(first&&lost&&get(TO)===null)put(TO,JSON.stringify(old));
 busy++;
 try{
  ch=ch.filter(function(c){return put(c[0],c[2])});
  if(!held)put(TR,String(d.rev));  // 跳过了本端待发的项，就还不算拿全：等它发完再对一次，免得两端同时改同一项后各留各的
  if(!quiet)ch.forEach(function(c){try{window.dispatchEvent(new StorageEvent('storage',{key:c[0],oldValue:c[1],newValue:c[2],storageArea:LS,url:location.href}))}catch(e){}});
 }finally{busy--}
}
function opt(o){o.credentials='same-origin';o.cache='no-store';return o}
function pull(){return fetch('__PATH__?since='+rev(),opt({})).then(function(r){if(!r.ok)throw 0;tok=r.headers.get('X-Tower-Csrf')||tok;return r.json()})}
function send(vals,seed){
 var go=function(){return fetch('__PATH__',opt({method:'POST',keepalive:true,headers:{'Content-Type':'application/json','X-Board-Token':tok},body:JSON.stringify({set:vals,seed:!!seed,since:rev()})}))};
 return (tok?Promise.resolve():pull().then(function(){})).then(go).then(function(r){
  if(r.status!==403)return r;tok='';return pull().then(go)}).then(function(r){
  if(r.status===400){var e=new Error('bad');e.bad=1;throw e}if(!r.ok)throw 0;return r.json()});
}
function push(){
 if(sending){later(300);return}
 var ks=dirty().filter(wire),vals={};if(!ks.length)return;
 ks.forEach(function(k){vals[wire(k)]=get(k)});sending=1;
 function done(){put(TD,JSON.stringify(dirty().filter(function(k){return !(wire(k) in vals)||get(k)!==vals[wire(k)]})))}  // 发的途中又改了的留着再发
 send(vals).then(function(d){done();take(d);sending=0;fails=0;if(dirty().length)later(300)},function(e){sending=0;if(e&&e.bad)done();else rest=Date.now()+Math.min(60000,1000<<Math.min(fails++,6))});  // 发不出去就越隔越久再试
}
function seed(){
 if(top0||get(TS)||sending||Date.now()<rest)return;
 var vals={};S.concat(SP).forEach(function(k){var v=get(k);if(v!==null)vals[wire(k)]=v});
 if(!Object.keys(vals).length){put(TS,'1');return}
 sending=1;send(vals,true).then(function(d){sending=0;fails=0;put(TS,'1');take(d);if(dirty().length)later(300)},function(){sending=0;rest=Date.now()+Math.min(60000,1000<<Math.min(fails++,6))});
}
var asking=0;
// 每个回包都带版本号：比手上的新就取差额；服务端那份没了就等用户动手时补回去
function seen(n,tk){
 if(top0)return top0.seen(n,tk);if(tk)tok=tk;if(n===null||n===''||n===undefined)return;n=+n;
 if(n===0&&rev()){put(TR,'0');put(TS,null);return}
 if(dirty().length&&!sending&&!timer&&Date.now()>=rest)later(300);  // 已经排着就别往后推：回包来得密时会一直发不出去
 if(n<=rev()||asking)return;asking=1;pull().then(function(d){asking=0;take(d)},function(){asking=0});
}
window.__tnPrefs={mark:mark,seen:seen};
// 有自动更新脚本的页面由它报版本号；没有的（指挥台、生活页）自己看回包，最多 10 秒问一次，切回来时也问
if(window.__tnPrefsOwn&&!top0){
 var F=window.fetch,last=0;
 window.fetch=function(u,o){var url=typeof u==='string'||u instanceof URL?String(u):u.url,same=0;try{same=new URL(url,location.href).origin===location.origin}catch(e){}
  return F.apply(this,arguments).then(function(r){if(same&&r.ok&&r.headers.get('X-Tower-Prefs')!==null){last=Date.now();seen(r.headers.get('X-Tower-Prefs'),r.headers.get('X-Tower-Csrf'))}return r})};
 var ask=function(min){if(!D.hidden&&Date.now()-last>=min)window.fetch('/mirror/version',opt({})).catch(function(){})};
 setInterval(function(){ask(9000)},10000);D.addEventListener('visibilitychange',function(){ask(0)});
}
if(boot&&!top0&&boot.rev>rev())take(boot,true);  // 主题等脚本还没跑：直接写好，它们一上来读到的就是新的，不闪
['pointerdown','keydown'].forEach(function(e){D.addEventListener(e,function(x){if(x.isTrusted)seed()},{capture:true,passive:true})});
if(!top0&&dirty().length)later(300);
})()'''.replace("__SYNC__", json.dumps(SYNC)).replace("__SPLIT__", json.dumps(SPLIT)).replace("__PATH__", PATH)


def script(own=False):
    """插在 <head> 最前面，赶在主题、左栏那些首屏脚本之前。own：这页没有自动更新脚本，版本号自己去看。"""
    d = load()
    boot = f'<script>window.__tnPrefsBoot={_js(since(0, d))}</script>' if d["rev"] else ""  # 单独一块：下面那段不随设置变，浏览器能一直用存着的
    if own:
        boot += "<script>window.__tnPrefsOwn=1</script>"
    return boot + '<script id="mirror-ui-prefs">' + JS + "</script>"
