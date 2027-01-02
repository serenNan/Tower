"""guest_page.py — 访客页 /share/<token> 的外壳：页面本体是原生会话页（sess.page(..., guest=True) 的完整输出，同一份 CSS/JS），
这里只做四件事：把首份已净化的对话画进页面；给所有 <script> 打上 CSP nonce；注入 SHARE_SHELL_CSS（隐藏左栏/顶栏全局导航/主人专属按钮，只读或暂停时收起输入区）；
在原生脚本之前注入 SHARE_SHIM_JS（把原生脚本发往 /s/<pid>/… 与 /i/… 的请求映射到 /share/<token>/s|i/…，X-Board-Token 换成分享 CSRF，
非本会话的后台拉取直接回空，approve 模式的「已提交待审批」给出提示，并按 /s/m 带回的 share 元信息刷新权限徽章）。
页面不含主站 X-Board-Token、不含其他会话名称/ID、不含番茄钟/提醒/Bark/重载脚本（这些只有主站 Handler.reply 会注入，访客页不经过它）。"""
import html
import json
import re

from . import bridge_ui, guest_assets, guest_files_ui, guest_status, theme_ui, ui_modal

SHARE_SHELL_CSS = """
.bar,.side,.scrim,#fdl,#gitbar,#modelbar,#stbar,#ctxr,.sublist,.bgf,.qj,#qj,.qrb,#artbtn,#matbtn,.wt-btn,.left-resize,.wl-btn:not(.dl-btn),#waitlist,#wrec,.tn-pomo,.tn-pomo-mask,.sharebtn,.shproxy,.peer.pline .go,#docbtn,#docdot,.macbtn,.remind-btn,.bark-btn,.pkbtn,.hobtn,.pinbtn,.sc-btn,.head .menu,.mproxy,#sw,.head .hl>.dot[data-k]{display:none!important}
body.sh-ro .say,body.sh-ro #stop,body.sh-ro .appr,body.sh-pause .say,body.sh-pause #stop,body.sh-pause .appr,body.sh-ap #stop,body.sh-ap .appr{display:none!important}
body{margin-left:0!important}body.tn-pad{padding-bottom:0!important}
body .wrap{background:var(--bg)!important;padding-top:env(safe-area-inset-top,0px)}
body .head{min-height:52px;padding:8px 16px 8px 20px;background:var(--bg)}
body .head .acts{gap:8px}
body .head .acts>.pill:not(.ico){height:32px;padding:0 12px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--fg);font-size:13px;transition:background-color .15s,border-color .15s}
body .head .acts>.pill:not(.ico):hover{background:var(--sunk);border-color:color-mix(in srgb,var(--fg) 18%,var(--line))}
body .head .acts>.pill.ico{width:32px;height:32px;border-radius:10px;color:var(--mute)}
body .head .acts>.pill.ico:hover{background:var(--sunk);color:var(--fg)}
body .chat{padding:18px max(20px,calc(50% - 370px)) 20px;gap:16px}
body .chat .b.ai{padding-left:0!important}
body .chat .b.ai::before,body .chat .b.ai.t1::before{display:none!important}
body .chat .b.ai .wm{color:var(--mute)!important}
body .say::before{display:none!important}
body .say{margin:8px max(20px,calc(50% - 370px)) calc(14px + env(safe-area-inset-bottom))!important;padding:8px 10px 8px 16px!important;border:1px solid var(--line)!important;border-radius:22px!important;background:var(--card)!important;box-shadow:0 2px 12px color-mix(in srgb,var(--fg) 6%,transparent)!important;align-items:flex-end!important;gap:8px!important}
body .say:focus-within{border-color:color-mix(in srgb,var(--acc) 55%,var(--line))!important;box-shadow:0 2px 16px color-mix(in srgb,var(--acc) 12%,transparent)!important}
body .say textarea{font:15px/1.5 var(--sans)!important;caret-shape:auto!important;padding:6px 0!important;min-height:36px!important}
body .say .plus{width:36px!important;height:36px!important;border-radius:50%!important;background:transparent!important;color:var(--mute)!important}
body .say .plus:hover{background:var(--sunk)!important;color:var(--fg)!important}
body .say button[type=submit]{width:36px!important;height:36px!important;border-radius:50%!important;background:var(--acc)!important;color:var(--acc-fg,#fff)!important}
@media (orientation:portrait),(max-width:820px){body:has(#sw) #main .head{margin-top:0}body .head{height:auto!important;min-height:52px!important;padding:6px 12px!important;gap:6px;border-bottom:1px solid var(--line)!important;background:var(--bg)!important;pointer-events:auto!important}body .head .acts{flex:1 1 auto;min-width:0;max-width:100%;flex-wrap:wrap;justify-content:flex-end;gap:6px}body .head .acts>.pill:not(.ico){min-height:40px;height:auto;padding:0 10px;font-size:13px}body .head .acts>.pill.ico{width:40px;height:40px;padding:0}body .sh-badge{padding:0 8px;font-size:11.5px;line-height:22px}body .chat{padding:14px 14px 16px}body .say{margin:6px 12px calc(10px + env(safe-area-inset-bottom))!important;padding:6px 8px 6px 14px!important}body .say textarea{font-size:16px!important}}
.sh-badge{display:inline-flex;align-items:center;flex:none;font-size:12px;line-height:22px;padding:0 10px;border-radius:999px;background:var(--sunk);color:var(--mute);white-space:nowrap}
.sh-badge[hidden]{display:none!important}
.sh-badge.ok{background:color-mix(in srgb,var(--run) 14%,transparent);color:var(--run)}.sh-badge.warn{background:var(--acc-soft);color:var(--old)}
#sh-toast{position:fixed;left:50%;bottom:calc(88px + env(safe-area-inset-bottom));transform:translateX(-50%);z-index:2147483000;max-width:min(92vw,460px);padding:10px 16px;border-radius:12px;
 background:var(--fg);color:var(--bg);font-size:14px;line-height:1.5;box-shadow:0 6px 24px rgba(0,0,0,.28);opacity:0;pointer-events:none;transition:opacity .2s}
#sh-toast.on{opacity:1}
.sh-again{display:block;margin:14px auto 0;min-height:40px;padding:0 18px;border:1px solid var(--line);border-radius:var(--r);background:var(--card);color:var(--fg);font:14px var(--sans);cursor:pointer}
.sh-again:hover{background:var(--sunk)}
"""

SHARE_SHIM_JS = r"""
(function(){
var B=location.pathname.replace(/\/+$/,'').replace(/\/(?:s|i)\/.*$/,''),meta=document.querySelector('meta[name=share-csrf]'),CSRF=meta?meta.content:'';
var NS=/^\/s\/[^\/?#]+\/(.*)$/,DOC=/^\/(?:f|v|session-file)\//,toastT=0;
function empty(){return new Response('{}',{status:200,headers:{'Content-Type':'application/json'}})}
function mapUrl(u){
  var a;try{a=new URL(u,location.href)}catch(e){return null}
  if(a.origin!==location.origin)return null;
  var p=a.pathname,m=NS.exec(p);
  if(m)return B+'/s/'+m[1]+a.search;
  if(p.indexOf('/i/')===0||DOC.test(p))return B+p+a.search;
  if(p===B||p.indexOf(B+'/')===0)return a.pathname+a.search;
  return false}
function toast(t){var e=document.getElementById('sh-toast');if(!e){e=document.createElement('div');e.id='sh-toast';e.setAttribute('role','status');document.body.appendChild(e)}
  e.textContent=t;e.classList.add('on');clearTimeout(toastT);toastT=setTimeout(function(){e.classList.remove('on')},9000)}
window.__shToast=toast;
var LABEL={readonly:['只读',''],direct:['','ok'],approve:['需审批','']};
function paint(s){if(!s)return;window.dispatchEvent(new CustomEvent('sh-share',{detail:s}));var b=document.body,cl=b.classList;['sh-ro','sh-ap','sh-dr','sh-pause'].forEach(function(c){cl.remove(c)});
  if(s.mode==='readonly')cl.add('sh-ro');else{if(s.paused)cl.add('sh-pause');cl.add(s.exec_policy==='approve'?'sh-ap':'sh-dr')}
  var l=s.mode==='readonly'?LABEL.readonly:s.paused?['已暂停','warn']:(LABEL[s.exec_policy]||['受限会话','']),t=l[0]+(s.pending?(l[0]?'（'+s.pending+' 条待审批）':s.pending+' 条待审批'):'');
  var e=document.getElementById('sh-badge'),host=document.querySelector('.head .acts');
  if(!e){e=document.createElement('span');e.id='sh-badge'}
  e.className='sh-badge '+l[1];e.textContent=t;e.hidden=!t;
  if(host&&e.parentNode!==host)host.insertBefore(e,host.firstChild)}
var realFetch=window.fetch.bind(window);
// 首份对话随页面一起到（#share-first）：脚本头几秒要完整对话时直接给它，不再跑一趟；之后照常走网络
var asked=false,firstAt=0,failed=false,calm='正在加载对话…';  // failed：正显示着没取到；calm：取得到时该说的话
function first(){var e=document.getElementById('share-first');if(!e)return null;
  if(firstAt&&Date.now()-firstAt>5000){e.remove();return null}
  firstAt=firstAt||Date.now();return new Response(e.textContent,{status:200,headers:{'Content-Type':'application/json'}})}
// 对话区还是空的时，写清楚是在取、没取到还是真的没有；已经有对话就不动它
function say(t,again,below){var c=document.getElementById('chat');if(!c&&below)document.addEventListener('DOMContentLoaded',function(){say(t,again,below)});if(!c||!below&&c.querySelector('[data-id]'))return;failed=!!again&&!below;
  var e=c.querySelector('.hint');if(!e){e=document.createElement('div');e.className='hint';e.setAttribute('role','status');c.appendChild(e)}
  e.textContent=t;if(!again)return;var b=document.createElement('button');b.type='button';b.className='sh-again';b.textContent=again;
  b.addEventListener('click',function(){if(below||!asked)return location.reload();say('正在加载对话…');window.dispatchEvent(new Event('online'))});e.appendChild(b);
  if(below)c.scrollTop=c.scrollHeight}
function why(s){return s===404||s===410?'这条分享已失效，或会话已经关闭':s===403?'这台设备不能打开这条分享':'对话没取到，服务暂时没有回应'}
// 取到了就按这次的说：没有 msgs 是「没变化」，只把之前的失败提示收掉
function told(d,net){if(!d)return;if('msgs' in d){if(net){var e=document.getElementById('share-first');if(e)e.remove()}  // 有更新的了，页里那份作废
    calm=!d.msgs?'还没有对话记录，有了会自动出现':'（还没有对话文字）';if(!d.msgs||!d.msgs.length)say(calm)}else if(failed)say(calm)}
window.__shBoot=function(){paint(window.__shareInit);var c=document.getElementById('chat');if(c)c.scrollTop=c.scrollHeight};
// 传到一半断了、或线路太慢：12 秒还没好就说出来，给一个重新加载；之后脚本到了自己收掉
var slow=false;
setTimeout(function(){var e=document.getElementById('shLoad');if(!asked){slow=true;say('网络有点慢，页面还没加载完','重新加载',true)}else if(e&&e.textContent==='正在加载对话…')say('网络有点慢，对话还没取到','重试')},12000);
function came(){asked=true;if(!slow)return;slow=false;var c=document.getElementById('chat'),e=c&&c.querySelector('.hint');if(!e)return;if(c.querySelector('[data-id]'))e.remove();else say('正在加载对话…')}
window.addEventListener('error',function(e){var t=e.target;if(t&&(t.tagName==='SCRIPT'||t.tagName==='LINK'&&t.rel==='stylesheet'))say('页面没有加载完整','重新加载',true)},true);
window.addEventListener('submit',function(e){if(!asked){e.preventDefault();e.stopPropagation();toast('页面还在加载，马上就能发送')}},true);
// 样式存一份：下次打开直接用，不再随页面重下
window.addEventListener('load',function(){var m=document.querySelector('meta[name=share-keep]');if(!m)return;var n=m.content.split(' ');
  setTimeout(function(){Promise.all(n.map(function(x){return realFetch(B+'/_a/'+x).then(function(r){if(!r.ok)throw 0;return r.arrayBuffer()})})).then(function(){
    document.cookie='sh_a='+n.map(function(x){return x.slice(0,8)}).join('.')+';path='+B+';max-age=31536000;samesite=lax'+(location.protocol==='https:'?';secure':'')}).catch(function(){})},1500)});
window.fetch=function(input,init){
  var url=typeof input==='string'?input:(input&&input.url)||String(input),mapped=mapUrl(url),method=((init&&init.method)||(input&&input.method)||'GET').toUpperCase();
  if(mapped===null)return realFetch(input,init);
  if(mapped===false)return Promise.resolve(method==='GET'||method==='HEAD'?empty():new Response('{"error":"访客不能做这个操作"}',{status:403,headers:{'Content-Type':'application/json'}}));
  var o=Object.assign({},init||{}),h=new Headers(o.headers||(typeof input!=='string'&&input.headers)||{});
  if(h.has('X-Board-Token')){h.delete('X-Board-Token')}
  h.set('X-Share-Token',CSRF);o.headers=h;o.credentials='same-origin';
  var isFeed=method==='GET'&&/\/s\/m(?:\?(?!.*(?:before|after|until|qindex)=)|$)/.test(mapped),isSend=method==='POST'&&/\/s\/send(?:\?|$)/.test(mapped);
  var whole=isFeed&&!/[?&]since=/.test(mapped);if(isFeed)came();
  var ready=whole&&/\/s\/m$/.test(mapped)?first():null;
  return(ready?Promise.resolve(ready):realFetch(mapped,o)).catch(function(e){if(isFeed&&!(e&&e.name==='AbortError'))say('网络断了，对话没取到','重试');throw e}).then(function(r){
    if(isFeed&&r.ok)r.clone().json().then(function(d){paint(d&&d.share);told(d,!ready)}).catch(function(){});
    else if(isFeed)say(why(r.status),'重试');
    if(isSend&&r.status===202&&r.headers.get('X-Share-Queued')==='1')toast('已提交，等待管理员审批通过后送达');
    return r})};
function hookSrc(P){var d=Object.getOwnPropertyDescriptor(P,'src');
  if(d&&d.set)Object.defineProperty(P,'src',{configurable:true,enumerable:d.enumerable,get:d.get,set:function(v){var m=typeof v==='string'?mapUrl(v):null;d.set.call(this,m||v)}})}
hookSrc(HTMLImageElement.prototype);hookSrc(HTMLIFrameElement.prototype);
var sa=Element.prototype.setAttribute;
Element.prototype.setAttribute=function(k,v){if((this.tagName==='IMG'||this.tagName==='IFRAME')&&k==='src'&&typeof v==='string'){var m=mapUrl(v);if(m)v=m}return sa.call(this,k,v)};
var wo=window.open;window.open=function(u){var m=mapUrl(u);return m?wo.call(window,m,'_blank','noopener'):null};
document.addEventListener('click',function(e){var a=e.target&&e.target.closest&&e.target.closest('a[href]');if(!a)return;var h=a.getAttribute('href')||'';
  if(h.charAt(0)==='/'&&h.charAt(1)!=='/'&&mapUrl(h)===false){e.preventDefault();e.stopPropagation()}
  else if(/^\/(?:s|i|f|v|session-file)\//.test(h)){var m=mapUrl(h);if(m){a.setAttribute('href',m)}}},true);
document.addEventListener('DOMContentLoaded',function(){paint(window.__shareInit);var tx=document.getElementById('txt');if(tx)tx.placeholder=window.innerWidth<=820?'输入消息…':'输入消息…（回车发送，Shift+回车换行）'});
})();
"""


def csp(nonce):
    return (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "font-src 'self' data:; connect-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'; frame-ancestors 'none'")


LOADING = '<div class="hint" role="status" id="shLoad">正在加载对话…</div>'
BOOT = "window.__shBoot&&__shBoot()"


def _boot(body):
    """主脚本前先摆好：贴到最新一句、写上权限徽章，不等大脚本下完。"""
    at = body.find("<script")
    return body[:at] + f"<script>{BOOT}</script>" + body[at:] if at >= 0 else body


def _body_class(share):
    look = "sh-" + guest_status.style_of(share) + " "
    if share["mode"] == "readonly":
        return look + "sh-ro"
    return look + ("sh-pause " if share["paused"] else "") + ("sh-ap" if share["exec_policy"] == "approve" else "sh-dr")


def _with_first(page, first, nonce):
    """首份对话（访客自己取 /s/m 会拿到的那份 JSON，已净化）直接画进对话区，脚本没到也能看；同一份再放进数据块交给脚本。"""
    try:
        data = json.loads(first or "null")
    except ValueError:
        data = None
    msgs = data.get("msgs") if isinstance(data, dict) else None
    if not isinstance(msgs, list) or page.count(LOADING) != 1:
        return page  # 没取到：留着「正在加载对话…」，由脚本去取
    shown = "".join(m.get("html") or "" for m in msgs) or '<div class="hint" role="status">（还没有对话文字）</div>'
    rev = html.escape(str(data.get("history_rev") or ""), quote=True)
    block = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    boot = f'<script nonce="{nonce}">{BOOT}'
    page = page.replace(boot, f'<script type="application/json" id="share-first">{block}</script>{boot}', 1)
    return page.replace(' data-history-rev=""', f' data-history-rev="{rev}"', 1).replace(LOADING, shown, 1)


def build(page_html, share, csrf, nonce, *, first=None, base="", known=()):
    """原生会话页 HTML -> 访客页 HTML（见模块说明）。first：首份对话 JSON；base：/share/<token>，给了才把大块拆成文件；known：浏览器存过的样式。"""
    page_html = re.sub(r"<style>(.*?)</style>", lambda m: f"<style>{guest_assets.strip_nav(m[1])}</style>", page_html, flags=re.S)
    page_html = page_html.replace(ui_modal.JS, "")  # 主人的分享弹窗，访客用不到
    ahead = ""
    if base:
        page_html, ahead = guest_assets.split(page_html, base, nonce, csrf, known)
    page_html = re.sub(r"<body\b[^>]*>.*", lambda m: _boot(m[0]), page_html, count=1, flags=re.S)
    page_html = page_html.replace('<meta charset="utf-8">', '<meta charset="utf-8">' + theme_ui.HEAD, 1)
    doc = re.sub(r"<script(?=[\s>])", f'<script nonce="{nonce}"', page_html)
    style = guest_status.meta(share)
    init = f'window.__shareInit={{mode:{share["mode"]!r},exec_policy:{share["exec_policy"]!r},paused:{str(bool(share["paused"])).lower()},pending:0,bridge:{str(bool(share.get("bridge"))).lower()},helper:{bridge_ui.helper_url()},style:{style["style"]!r},left:{json.dumps(style["left"])},rev:{style["rev"]!r},renew:{json.dumps(style["renew"])}}};'
    head = (f'<meta name="share-csrf" content="{html.escape(csrf)}"><meta name="robots" content="noindex,nofollow"><meta name="referrer" content="no-referrer">'
            f'<style id="share-shell">{SHARE_SHELL_CSS}{bridge_ui.CSS}{guest_files_ui.CSS}{theme_ui.CSS}{guest_status.CSS}</style><script nonce="{nonce}">{init}{SHARE_SHIM_JS}{guest_files_ui.JS}{theme_ui.JS}{guest_status.JS}{bridge_ui.JS}</script>{ahead}')
    doc = doc.replace('<meta charset="utf-8">', '<meta charset="utf-8">' + head, 1)
    doc = re.sub(r"<title>.*?</title>", lambda _: f"<title>{html.escape(share['title'])}</title>", doc, count=1, flags=re.S)
    if share.get("past"):  # 换过工具：新会话的自动标题讲的是交接，页头用分享自己的标题
        name = html.escape(share["title"])
        doc = re.sub(r'(<(?:b|span) class="nm">)(<span class="lt-tx">)?[^<]*', lambda m: m[1] + (m[2] or "") + name, doc)
    doc = re.sub(r"<body(?: class=\"([^\"]*)\")?", lambda m: f'<body class="{(m[1] + " " if m[1] else "")}{_body_class(share)}"', doc, count=1)
    return _with_first(doc, first, nonce)  # 最后才放对话：前面那步给 <script> 打 nonce，不能碰到对话里的文字
