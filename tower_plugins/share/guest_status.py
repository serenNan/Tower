"""guest_status.py — 分享的对话风格与期限：客户该看到多少、还剩多久、过期后说什么。
风格三档：chat 只有双方的话和成品；std 多一行进度和用时；dev 工具、思考、改动、任务栏都给。裁内容在服务端做，页面样式只管摆放。"""
import hashlib
import math
import time
from urllib.parse import parse_qs

STYLES = ("chat", "std", "dev")
_DROP = {"chat": {"peer", "done", "cmpd"}, "std": {"peer"}, "dev": set()}  # 工具、思考、后台命令另由 show_tools 统一剥
# 不是「程序员详细」时按白名单放行：认得的才给，以后主站新加的字段默认不外流
_TALK = {"identity_pending", "msgs", "order", "history_rev", "status", "color", "dot_label", "send_supported", "can_send", "can_stop", "can_attach",
         "send_reason", "send_mode", "act", "tok", "matdot", "hasdoc", "docbody", "docs", "arts", "send_identity", "send_receipts",
         "questions", "total", "more", "more_after", "error", "reload"}
_ALLOW = {"chat": _TALK, "std": _TALK | {"appr", "can_approve", "status_line", "model_pending", "ring"}}
_BLANK = {"mat": "", "goals": "", "codex": "", "can_approve": False}  # 前端按「有没有这个键」决定要不要重画，所以给空值而不是删掉
_KNOWN = {"ring", "git", "session_git", "bgrun", "bgfoot", "subs", "plan", "todo", "crons", "status_line", "model_pending", "chg", "appr", *_BLANK}
FRESH = ("mode", "exec_policy", "paused", "show_tools", "mask_sensitive", "style", "expires_at", "bridge", "past", "swap")


def style_of(share):
    """旧分享没存风格：按「显示工具」折算。"""
    s = share.get("style") or ""
    return s if s in STYLES else "dev" if share.get("show_tools") else "std"


def keep(share, role):
    return role not in _DROP[style_of(share)]


def trim(data, share):
    """标准：不给任务、改动、分支、子会话；纯聊天：模型、用量、确认框也不给，正在跑的步骤只留一句「正在处理」。"""
    style = style_of(share)
    if style == "dev" or not isinstance(data, dict):
        return data
    allow = _ALLOW[style]
    out = {k: v if k in allow else _BLANK.get(k) for k, v in data.items() if k in allow or k in _KNOWN}
    if isinstance(out.get("ring"), dict):
        out["ring"] = {k: v for k, v in out["ring"].items() if k != "git"}
    if style == "chat" and isinstance(data.get("act"), dict):
        out["act"] = {**data["act"], "k": "正在处理…", "v": ""}
    return out


def refused(share, rest):
    """只有「程序员详细」才给的子接口：任务清单、子会话。"""
    return style_of(share) != "dev" and (rest == "todo" or rest.startswith("a/"))


def bubble_ref(share, rest, query):
    """要取某条消息的全文或图片时返回它的编号：编号清单里也有没给访客看的消息（别的会话来信等），得先核对。"""
    if style_of(share) == "dev":
        return ""
    if rest == "content":
        return (parse_qs(query, keep_blank_values=True).get("ref") or ["?"])[0]
    return rest.split("/")[1] if rest.startswith("img/") else ""


def current(share):
    """请求挂着的这段时间主人可能改了设置：按现在的来；已撤销、过期或换了会话返回 None。"""
    from . import store
    row = store.get_by_id(share["id"])
    if not store.is_active(row) or row["session_identity"] != share["session_identity"]:
        return None
    return {**share, **{k: row[k] for k in FRESH}}


def moved(share):
    """换到了新会话：只给够页面重来的那点信息；不是这种情况返回 None。"""
    from . import store
    row = store.get_by_id(share["id"])
    if not store.is_active(row) or row["session_identity"] == share["session_identity"]:
        return None
    return {"mode": row["mode"], "exec_policy": row["exec_policy"], "paused": bool(row["paused"]), "pending": 0, "bridge": bool(row["bridge"]), **meta(row)}


def meta(share, now=None):
    end = share.get("expires_at") or 0
    return {"style": style_of(share), "left": max(0, math.ceil(end - (time.time() if now is None else now))) if end else None,
            "renew": share.get("access") != "session",
            "rev": hashlib.sha1(str(share.get("session_identity") or "").encode()).hexdigest()[:8]}


EXPIRED = "这条分享已过期"
_TIP, _GONE = "请联系分享人延长。延长后，原链接会自动恢复。", "请联系分享人重新发一条链接。"
_PAGE = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow"><meta http-equiv="refresh" content="30"><title>' + EXPIRED + '</title><style>'
        ':root{color-scheme:light dark}body{margin:0;min-height:100dvh;display:flex;align-items:center;justify-content:center;font:15px/1.6 -apple-system,"PingFang SC",sans-serif}'
        'div{padding:24px;text-align:center}h1{margin:0 0 6px;font-size:18px}p{margin:0;opacity:.7}</style></head>'
        f'<body><div><h1>{EXPIRED}</h1><p>%s</p></div></body></html>')
PAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"

def page(share):
    return _PAGE.replace("%s", _TIP if share.get("access") != "session" else _GONE)  # 单开沙箱过期后会话已关，救不回


CSS = """
body:not(.sh-dev) :is(#fdr,#gbtn),body:not(.sh-dev) #rail,body:not(.sh-dev) .main>.rrz{display:none!important}
body:not(.sh-dev) .main.railon{padding-right:0!important}body:not(.sh-dev) .main.railon .sht{right:0!important}body:not(.sh-dev) .main.railon .latest{left:50%!important}
body.sh-chat .cp-btn.cp-model,body.sh-chat .cp-btn.cp-eff{display:none!important}
body.sh-chat .chat .b.ai{font-size:15.5px;line-height:1.75}
body .chat .b.note{align-self:center;max-width:100%;padding:0;background:none;border:0;color:var(--mute);font-size:12.5px;text-align:center}
.sh-left{flex:none;padding:0 10px;border-radius:999px;background:var(--sunk);color:var(--mute);font-size:12px;line-height:24px;white-space:nowrap}
.sh-left.w{background:var(--waitbg);color:var(--wait)}
#sh-bar{flex:none;padding:7px 20px;background:var(--waitbg);color:var(--wait);font-size:13px;line-height:1.5}
#sh-over{position:fixed;inset:0;z-index:2147483001;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding:24px;background:var(--bg);color:var(--fg);text-align:center}
#sh-over b{font-size:18px}#sh-over span{color:var(--mute);font-size:14px}
"""

JS = r"""
(function(){
var B=location.pathname.replace(/\/+$/,''),end=0,style='',tick=0,rev='',over=null,back=true,asking=false,KEY='sh-draft:'+B;
function words(ms){var s=ms/1000;return '还剩 '+(s<3600?Math.ceil(s/60)+' 分钟':s<86400?Math.floor(s/3600)+' 小时':Math.floor(s/86400)+' 天')}
function when(){var d=new Date(end),p=function(n){return(n<10?'0':'')+n};return (d.getMonth()+1)+'月'+d.getDate()+'日 '+p(d.getHours())+':'+p(d.getMinutes())}
function el(id,cls){var e=document.getElementById(id);if(!e){e=document.createElement(id==='sh-left'?'span':'div');e.id=id}if(cls!==undefined)e.className=cls;return e}
function drop(id){var e=document.getElementById(id);if(e)e.remove()}
function set(e,t){if(e.textContent!==t)e.textContent=t}
function again(){var t=document.getElementById('txt');try{if(t&&t.value)sessionStorage.setItem(KEY,t.value)}catch(e){}location.reload()}
// 到点了先问一声：主人可能刚延长，页面还没收到
function ask(){if(asking)return;asking=true;fetch(B+'/bridge/state',{cache:'no-store'}).then(function(r){asking=false;if(r.ok)again();else if(r.status===410)cover()}).catch(function(){asking=false})}
function cover(){if(over)return;over=el('sh-over');over.setAttribute('role','alert');['b','span'].forEach(function(t,i){var x=document.createElement(t);x.textContent=['这条分享已过期',back?'请联系分享人延长。延长后，这里会自动恢复。':'请联系分享人重新发一条链接。'][i];over.appendChild(x)});
  document.body.appendChild(over);drop('sh-left');drop('sh-bar')}
function draw(){
  if(!end){drop('sh-left');drop('sh-bar');return}
  var ms=end-Date.now();if(ms<=0){ask();return}
  if(over)return;
  var last=ms<3600000,host=document.querySelector('.head .acts'),head=document.querySelector('#main>.head'),t=words(ms);
  if(host){var c=el('sh-left','sh-left'+(last?' w':''));set(c,t);c.title=when()+' 到期';if(c.parentNode!==host)host.insertBefore(c,host.firstChild)}
  if(last&&head){var b=el('sh-bar');b.setAttribute('role','status');set(b,'这条链接'+t+'（'+when()+' 到期），需要更久请联系分享人');if(b.previousElementSibling!==head)head.after(b)}else drop('sh-bar')}
function took(s){if(!s||!s.style)return;if(over&&s.left!==0||style&&s.style!==style||rev&&s.rev&&s.rev!==rev)return again();  // 过期后救回、换了风格、换了助手：整页重来，旧内容不留在页面里
  style=s.style;rev=s.rev||'';back=s.renew!==false;end=s.left==null?0:Date.now()+s.left*1000;draw()}
window.addEventListener('sh-share',function(e){took(e.detail)});
document.addEventListener('DOMContentLoaded',function(){took(window.__shareInit);clearInterval(tick);tick=setInterval(draw,15000);
  var t=document.getElementById('txt'),v='';try{v=sessionStorage.getItem(KEY)||'';sessionStorage.removeItem(KEY)}catch(e){}if(t&&v&&!t.value){t.value=v;t.dispatchEvent(new Event('input',{bubbles:true}))}});
document.addEventListener('visibilitychange',function(){if(!document.hidden)draw()});
})();
"""
