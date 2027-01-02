"""mirror_update_notice.py — 无感更新后的轻量「已更新」公告浮窗与现场保留辅助。

服务端：
- 启动时读取当前 git 短提交号 REV（失败时为空字符串）；
- changelog_since(prev_rev) 查 prev_rev..HEAD 的非合并提交摘要，清洗成易读更新条目；
  纯重启无新提交时返回空列表，前端不弹打扰。

前端：
- 纯静态 CSS/JS（不含动态版本号，可被 page_assets 长期缓存）；
- 提供 window.__towerUpdateNotice：
  - saveSnap() / restoreSnap()：刷新前保存 #txt 草稿/光标、#chat 与 .side 滚动位置，刷新后还原；
  - markPending(from, to)：记录待展示的更新版本对；
  - notify(from, to, mode)：拉取 /mirror/changelog?since=from，有实质更新时在角落弹出轻量浮窗，
    8 秒自动轻收起（悬停暂停），不抢焦点、不加遮罩、不打断打字与操作。
"""
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from tower_app.features.web.core import safe_save, small_model

REV_HEADER = "X-Tower-Mirror-Rev"
_HEX_RE = re.compile(r"^[0-9a-f]{6,40}$")
_CONV_RE = re.compile(r"^(?:feat|fix|perf|refactor|style|docs|chore|test|ci|build)(?:\([^)]*\))?!?:\s*", re.I)
_SKIP_RE = re.compile(r"^(?:chore|test|ci|build)(?:\([^)]*\))?!?:", re.I)
_ZH_RE = re.compile(r"[\u4e00-\u9fff]")
_EN_RE = re.compile(r"[A-Za-z]")
_REPO_ROOT = str(Path(__file__).resolve().parents[4])
_MAIN_ROOT = Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0])
_DEFAULT_URL = "http://127.0.0.1:3425/v1/chat/completions"
_DEFAULT_MODEL = "auto/deepseek-v4.1-flash"
_CACHE_LIMIT = 200
_FAIL_COOLDOWN = 60.0
_LOCK = threading.Lock()
_MEM_CACHE = {}
_CACHE_LOADED_PATH = None
_FAIL_UNTIL = 0.0

_ZH_PROMPT = (
    "你是软件更新公告编辑。把下面的代码提交说明翻译/改写成给普通用户看的简短大白话中文：\n"
    "1. 每条 8~24 个汉字，直接说清用户能感知到的改进或修复；\n"
    "2. 不要出现 feat/fix/CSS/API/margin/commit 等英文技术词或文件名；\n"
    "3. 只输出合法 JSON 对象，键为输入里的 sha，值为对应的中文说明，不要加任何多余文字。"
)


def _git(*args, timeout=2.0):
    try:
        r = subprocess.run(
            ["git", *args],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"},
        )
        return r.returncode == 0, (r.stdout or "").strip()
    except Exception:  # noqa: BLE001 git 不可用或超时时静默降级
        return False, ""


def _read_rev():
    ok, out = _git("rev-parse", "--short=10", "HEAD")
    return out if ok and _HEX_RE.fullmatch(out) else ""


REV = _read_rev()


def _clean_subject(subj):
    s = (subj or "").strip()
    if not s:
        return ""
    s = _CONV_RE.sub("", s, count=1).strip()
    return s[:90] + ("…" if len(s) > 90 else "")


def _needs_zh(text):
    """不含中文，或英文技术词明显多于中文时，需要转大白话中文。"""
    zh = len(_ZH_RE.findall(text or ""))
    en = len(_EN_RE.findall(text or ""))
    return zh == 0 or (en >= 12 and en > zh * 2)


def _cache_path():
    override = os.environ.get("TOWER_UPDATE_NOTICE_CACHE")
    if override:
        return Path(override).expanduser()
    return _MAIN_ROOT / ".local" / "update-notice-cache.json"


def _load_cache_locked():
    global _CACHE_LOADED_PATH
    cur_path = str(_cache_path())
    if _CACHE_LOADED_PATH == cur_path:
        return
    _MEM_CACHE.clear()
    _CACHE_LOADED_PATH = cur_path
    try:
        data = json.loads(Path(cur_path).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(k, str) and isinstance(v, str) and v.strip():
                    _MEM_CACHE[k] = v.strip()
    except (OSError, ValueError):
        pass


def _save_cache_locked():
    while len(_MEM_CACHE) > _CACHE_LIMIT:
        _MEM_CACHE.pop(next(iter(_MEM_CACHE)))
    try:
        p = _cache_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        safe_save.write(p, json.dumps(_MEM_CACHE, ensure_ascii=False, indent=2), sync=False)
    except OSError:
        pass


def _parse_json_obj(content):
    """容错解析模型返回的 JSON 对象，剥离偶发 markdown 代码块与前后多余说明。"""
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {}
    except ValueError:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            raise
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else {}


def _call_zh_model(pending, timeout=3.5):
    payload = json.dumps({it["sha"]: it["text"] for it in pending}, ensure_ascii=False)
    content, _, _ = small_model.call(
        [{"role": "system", "content": _ZH_PROMPT}, {"role": "user", "content": payload}],
        timeout=timeout,
        default_url=os.environ.get("TOWER_UPDATE_NOTICE_URL") or _DEFAULT_URL,
        default_model=os.environ.get("TOWER_UPDATE_NOTICE_MODEL") or _DEFAULT_MODEL,
    )
    parsed = _parse_json_obj(content)
    out = {}
    for k, v in parsed.items():
        if isinstance(k, str) and isinstance(v, str):
            s = v.strip().strip("。；; ")
            if s and _ZH_RE.search(s):
                out[k] = s[:48] + ("…" if len(s) > 48 else "")
    return out


def _localize_items(items, translator=None, timeout=3.5):
    """按 commit SHA 缓存并用本机快模型将英文/技术化条目转为大白话中文；网络请求在锁外执行，失败静默降级。"""
    global _FAIL_UNTIL
    if not items or os.environ.get("TOWER_UPDATE_NOTICE_ZH") == "0":
        return items
    pending = []
    with _LOCK:
        _load_cache_locked()
        for it in items:
            if not _needs_zh(it["text"]):
                continue
            cached = _MEM_CACHE.get(it["sha"])
            if cached:
                it["text"] = cached
            else:
                pending.append(it)
        if not pending or (translator is None and time.monotonic() < _FAIL_UNTIL):
            return items
        batch = [{"sha": it["sha"], "text": it["text"]} for it in pending]
    fn = translator or (lambda b: _call_zh_model(b, timeout=timeout))
    try:
        got = fn(batch) or {}
    except Exception:  # noqa: BLE001 本机模型不可用或超时时静默降级
        if translator is None:
            with _LOCK:
                _FAIL_UNTIL = time.monotonic() + _FAIL_COOLDOWN
        return items
    with _LOCK:
        _load_cache_locked()
        updated = False
        for it in pending:
            zh = got.get(it["sha"])
            if isinstance(zh, str) and zh.strip():
                it["text"] = zh.strip()
                _MEM_CACHE[it["sha"]] = it["text"]
                updated = True
        if updated:
            _save_cache_locked()
    return items


def changelog_since(prev_rev, limit=4, current_rev=None, translator=None):
    """返回 prev_rev..HEAD 之间的用户可读中文更新条目；无新提交或入参非法时返回空列表。"""
    cur = REV if current_rev is None else (current_rev or "")
    prev = (prev_rev or "").strip().lower()
    if not cur or not prev or not _HEX_RE.fullmatch(prev):
        return {"rev": cur, "items": [], "total": 0}
    if prev == cur or cur.startswith(prev) or prev.startswith(cur):
        return {"rev": cur, "items": [], "total": 0}
    ok_exists, _ = _git("cat-file", "-e", f"{prev}^{{commit}}")
    if not ok_exists:
        return {"rev": cur, "items": [], "total": 0}
    ok_log, out = _git("log", "--no-merges", "--pretty=format:%h\t%s", f"{prev}..HEAD", "-n", "20")
    if not ok_log or not out:
        return {"rev": cur, "items": [], "total": 0}
    primary, fallback = [], []
    for line in out.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        sha, raw = parts[0].strip(), parts[1].strip()
        text = _clean_subject(raw)
        if not text:
            continue
        item = {"sha": sha, "text": text}
        if _SKIP_RE.match(raw):
            fallback.append(item)
        else:
            primary.append(item)
    chosen = primary if primary else fallback
    picked = chosen[:limit]
    _localize_items(picked, translator=translator)
    return {"rev": cur, "items": picked, "total": len(chosen)}


CSS = """.tn-upd[hidden]{display:none!important}
.tn-upd{position:fixed;right:18px;bottom:20px;z-index:2147482900;width:min(340px,calc(100vw - 36px));
background:var(--card,#1c1b1a);color:var(--fg,#eee);border:1px solid var(--line,#333);border-radius:12px;
box-shadow:0 8px 28px rgba(0,0,0,.22);padding:12px 14px;font:13px/1.45 var(--sans,system-ui,sans-serif);
opacity:0;transform:translateY(8px);transition:opacity .2s ease,transform .2s ease;pointer-events:auto}
.tn-upd.on{opacity:1;transform:translateY(0)}
.tn-upd-h{display:flex;align-items:center;gap:8px;margin-bottom:6px}
.tn-upd-dot{width:8px;height:8px;border-radius:50%;background:var(--ok,#22c55e);flex:none}
.tn-upd-t{font-weight:600;font-size:13px;color:var(--fg,#eee);flex:1;min-width:0}
.tn-upd-tag{font-size:11px;color:var(--muted,#888);background:color-mix(in srgb,var(--fg,#eee) 7%,transparent);
padding:2px 7px;border-radius:999px;flex:none}
.tn-upd-x{display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;margin:-4px -6px -4px 0;
border:none;border-radius:7px;background:transparent;color:var(--muted,#888);cursor:pointer;flex:none;padding:0}
.tn-upd-x:hover{background:color-mix(in srgb,var(--fg,#eee) 10%,transparent);color:var(--fg,#eee)}
.tn-upd-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:4px}
.tn-upd-l li{position:relative;padding-left:11px;color:var(--fg,#eee);opacity:.9;
display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.tn-upd-l li::before{content:'';position:absolute;left:0;top:7px;width:4px;height:4px;border-radius:50%;
background:var(--muted,#888);opacity:.7}
.tn-upd-m{margin-top:6px;font-size:11px;color:var(--muted,#888)}
.tn-upd-f{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:10px;padding-top:8px;border-top:1px solid var(--line,#333)}
.tn-upd-hint{font-size:11px;color:var(--muted,#888)}
.tn-upd-go{flex:none;height:30px;padding:0 12px;border:none;border-radius:var(--r-sm,8px);background:var(--fg,#eee);color:var(--bg,#111);font:600 12px/1 var(--sans,system-ui,sans-serif);cursor:pointer;white-space:nowrap}
.tn-upd-go:hover{opacity:.88}
@media (max-width:720px){
.tn-upd{top:calc(env(safe-area-inset-top) + 56px);bottom:auto;left:12px;right:12px;width:auto}
.tn-upd-x{width:40px;height:40px;margin:-8px -8px -8px 0}
.tn-upd-go{height:40px;padding:0 14px;font-size:13px}
}"""

CSS_HTML = '<style id="mirror-update-notice-css">' + CSS + "</style>"

JS = (
    '<script id="mirror-update-notice">'
    + r"""(function(){
if(window.__towerUpdateNotice)return;
var D=document,SNAP_P='mirror-snap:',PEND_K='mirror-upd-pending',card=null,hideT=0,shownRev='',promptedKey='',sticky=false,hotBusy=0;
function ss(){try{return window.sessionStorage}catch(e){return null}}
function syncCsrf(tk,docs){
 if(!tk||!docs)return;
 docs.forEach(function(d){
  var b=d.body;if(b&&b.dataset&&b.dataset.csrf&&b.dataset.csrf!==tk)b.dataset.csrf=tk;
  [].forEach.call(d.querySelectorAll('[data-tok]'),function(e){if(e.dataset&&e.dataset.tok&&e.dataset.tok!==tk)e.dataset.tok=tk});
 });
}
function hotCss(nc,nf,done){
 if(hotBusy||!nc)return;
 if(!/^\/s(\/|$)/.test(location.pathname)){if(done)done();return}
 hotBusy=1;
 var f=nf||window.fetch;
 f('/mirror/css',{credentials:'same-origin',cache:'no-store'})
  .then(function(r){return r&&r.ok?r.text():''})
  .then(function(t){
   hotBusy=0;if(!t)return;
   // 顶替上一份：叠着放的话，新版删掉的旧规则还在生效。每次换新节点：强制深浅色、版式看到新样式节点才重新套用
   var old=D.getElementById('mirror-hot-css')||D.getElementById('mirror-page-css'),p=D.head||D.documentElement,e=D.createElement('style');
   var ref=old||D.querySelector('#tn-theme-pal-css,#tn-theme-css,.tn-snippet-css');
   e.id='mirror-hot-css';e.textContent=t;
   if(ref&&ref.parentNode)ref.parentNode.insertBefore(e,ref);else p.appendChild(e);
   if(old)old.remove();
   if(done)done();
  }).catch(function(){hotBusy=0});
}
function saveSnap(){
 var s=ss();if(!s)return;
 try{
  var tx=D.getElementById('txt'),ch=D.getElementById('chat'),sd=D.querySelector('.side'),q={at:Date.now()};
  if(tx&&tx.value){q.v=tx.value;q.s=tx.selectionStart;q.e=tx.selectionEnd}
  if(ch)q.ct=ch.scrollHeight-ch.scrollTop-ch.clientHeight<=40?-1:ch.scrollTop;
  if(sd&&sd.scrollTop>0)q.st=sd.scrollTop;
  s.setItem(SNAP_P+location.pathname,JSON.stringify(q));
 }catch(e){}
}
function restoreSnap(){
 var s=ss();if(!s)return;
 try{
  var k=SNAP_P+location.pathname,raw=s.getItem(k);if(!raw)return;
  s.removeItem(k);
  var q=JSON.parse(raw);if(!q||Date.now()-(q.at||0)>15000)return;
  var tx=D.getElementById('txt');
  if(tx&&q.v&&!tx.value){
   tx.value=q.v;tx.dispatchEvent(new Event('input',{bubbles:true}));
   if(typeof q.s==='number')try{tx.setSelectionRange(q.s,q.e)}catch(e){}
  }
  var sc=function(){
   var ch=D.getElementById('chat'),sd=D.querySelector('.side');
   if(ch&&typeof q.ct==='number')ch.scrollTop=q.ct<0?ch.scrollHeight:q.ct;
   if(sd&&typeof q.st==='number')sd.scrollTop=q.st;
  };
  sc();setTimeout(sc,80);
 }catch(e){}
}
function markPending(from,to){
 var s=ss();if(!s||!from||!to||from===to)return;
 try{s.setItem(PEND_K,JSON.stringify({from:from,to:to,at:Date.now()}))}catch(e){}
}
function closeCard(){
 clearTimeout(hideT);hideT=0;
 if(!card)return;
 card.classList.remove('on');
 setTimeout(function(){if(card&&!card.classList.contains('on'))card.hidden=true},220);
}
function armHide(){if(sticky)return;clearTimeout(hideT);hideT=setTimeout(closeCard,8000)}
function render(items,total,mode,onApply){
 if(!items||!items.length||!D.body)return;
 sticky=mode==='ready'&&typeof onApply==='function';
 if(!card){
  card=D.createElement('aside');card.id='tn-upd';card.className='tn-upd';
  card.setAttribute('role','status');card.setAttribute('aria-live','polite');
  card.addEventListener('mouseenter',function(){clearTimeout(hideT);hideT=0});
  card.addEventListener('mouseleave',armHide);
  D.body.appendChild(card);
 }
 var title=sticky?'Tower 有新版本':'Tower 已更新';
 var tag=sticky?'切后台自动更':(mode==='css'?'样式已热更新':(mode==='backend'?'已无感生效':'已更新'));
 card.textContent='';
 var h=D.createElement('div');h.className='tn-upd-h';
 var dot=D.createElement('span');dot.className='tn-upd-dot';
 var t=D.createElement('span');t.className='tn-upd-t';t.textContent=title;
 var tg=D.createElement('span');tg.className='tn-upd-tag';tg.textContent=tag;
 var btn=D.createElement('button');btn.type='button';btn.className='tn-upd-x';btn.setAttribute('aria-label','关闭更新提示');
 btn.innerHTML='<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3 3l8 8M11 3l-8 8"/></svg>';
 btn.addEventListener('click',closeCard);
 h.appendChild(dot);h.appendChild(t);h.appendChild(tg);h.appendChild(btn);
 var ul=D.createElement('ul');ul.className='tn-upd-l';
 items.forEach(function(it){
  var li=D.createElement('li');li.textContent=it.text||'';ul.appendChild(li);
 });
 card.appendChild(h);card.appendChild(ul);
 if(total>items.length){
  var m=D.createElement('div');m.className='tn-upd-m';m.textContent='另含 '+(total-items.length)+' 项更新';
  card.appendChild(m);
 }
 if(sticky){
  var f=D.createElement('div');f.className='tn-upd-f';
  var ht=D.createElement('span');ht.className='tn-upd-hint';ht.textContent='保留草稿与浏览位置';
  var goBtn=D.createElement('button');goBtn.type='button';goBtn.className='tn-upd-go';goBtn.textContent='立即更新';
  goBtn.addEventListener('click',function(){goBtn.disabled=true;onApply()});
  f.appendChild(ht);f.appendChild(goBtn);card.appendChild(f);
 }
 card.hidden=false;
 requestAnimationFrame(function(){if(card)card.classList.add('on')});
 clearTimeout(hideT);hideT=0;
 armHide();
}
function prompt(from,to,onApply){
 var key=(from||'')+'>'+(to||'');
 if(!onApply||key===promptedKey)return;
 promptedKey=key;
 var fallback=[{text:'界面功能已更新，点击立即切换到最新版'}];
 var f=window.fetch;
 if(!from||!to||from===to||typeof f!=='function'){render(fallback,1,'ready',onApply);return}
 f('/mirror/changelog?since='+encodeURIComponent(from),{credentials:'same-origin',cache:'no-store'})
  .then(function(r){return r&&r.ok?r.json():null})
  .then(function(d){
   if(d&&d.items&&d.items.length)render(d.items,d.total||d.items.length,'ready',onApply);
   else render(fallback,1,'ready',onApply);
  })
  .catch(function(){render(fallback,1,'ready',onApply)});
}
function notify(from,to,mode){
 if(!from||!to||from===to||to===shownRev)return;
 shownRev=to;
 var f=window.fetch;if(typeof f!=='function')return;
 f('/mirror/changelog?since='+encodeURIComponent(from),{credentials:'same-origin',cache:'no-store'})
  .then(function(r){return r&&r.ok?r.json():null})
  .then(function(d){if(d&&d.items&&d.items.length)render(d.items,d.total||d.items.length,mode)})
  .catch(function(){});
}
function boot(){
 restoreSnap();
 var s=ss();if(!s)return;
 try{
  var raw=s.getItem(PEND_K);if(!raw)return;
  s.removeItem(PEND_K);
  var p=JSON.parse(raw);
  if(p&&p.from&&p.to&&Date.now()-(p.at||0)<30000)notify(p.from,p.to,'reload');
 }catch(e){}
}
D.addEventListener('DOMContentLoaded',boot);
window.__towerUpdateNotice=window.__tnU={saveSnap:saveSnap,restoreSnap:restoreSnap,markPending:markPending,notify:notify,prompt:prompt,render:render,close:closeCard,csrf:syncCsrf,hot:hotCss};
})();"""
    + "</script>"
)
