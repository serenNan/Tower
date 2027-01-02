"""mirror_ui_screen.py — 会话页顶栏「看屏」按钮 + 终端实时快照浮层 + 切远程桌面。

点按钮才请求一次 GET /s/<pane>/screen（只读、脱敏由服务端做），等宽 <pre> 展示当前终端画面与更新时间；
顶部操作栏有「刷新」「切远程桌面」「关闭」。切远程桌面先 POST /focus 聚焦 Mac 上这个会话的终端（失败不阻塞），
再跳 /remote/crossdesk?pane=<pane>。壳层与脚本并进会话闭包（用 $ / mounts / P 与 csrf），类名 id 全部 sc 开头专属；
按钮由 mirror_ui_browser 那样在 mounts 里注入 .head .acts，图标尺寸同顶栏其它图标（mirror_ui_toolbar 统一管）。
"""
ICON = ('<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2.5" y="4" width="19" height="13" rx="2"/>'
        '<path d="M8 21h8M12 17v4"/></svg>')

CSS = """.sc-btn svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.sc-layer{position:fixed;inset:0;z-index:70;display:flex;align-items:center;justify-content:center;padding:calc(16px + env(safe-area-inset-top)) calc(16px + env(safe-area-inset-right)) calc(16px + env(safe-area-inset-bottom)) calc(16px + env(safe-area-inset-left));background:rgba(0,0,0,.45)}
.sc-layer[hidden]{display:none}
.sc-box{display:flex;flex-direction:column;width:min(980px,100%);max-height:calc(100dvh - 48px);background:var(--bg);color:var(--fg);
border:1px solid var(--line);border-radius:14px;box-shadow:0 12px 40px #0003;overflow:hidden}
.sc-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 10px;border-bottom:1px solid var(--line);background:var(--card)}
.sc-bar b{font-size:var(--fz-s);font-weight:600}
.sc-at{margin-right:auto;color:var(--faint);font-size:var(--fz-xs)}
.sc-bar button{min-height:30px;padding:0 12px;border:1px solid var(--line);border-radius:8px;background:none;color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.sc-bar button:hover{background:var(--sunk)}
.sc-bar .sc-x{width:30px;padding:0;font-size:15px;line-height:1}
.sc-pre{flex:1;min-height:0;margin:0;padding:12px 14px;overflow:auto;background:var(--code);
font:12.5px/1.5 var(--mono);white-space:pre;overflow-wrap:normal;tab-size:4}
.sc-msg{padding:12px 14px;color:var(--old);font-size:var(--fz-s)}
.sc-msg[data-ok="1"]{color:var(--mute)}"""

JS = r"""
var scLayer=null,scBusy=false;
function scTok(){return (document.body&&document.body.dataset.csrf)||""}
function scPane(){var m=$("main");return (m&&m.dataset.pid)||P||""}
function scAt(txt){var a=scLayer&&scLayer.querySelector(".sc-at");if(a)a.textContent=txt||""}
function scNote(msg,ok){var p=scLayer&&scLayer.querySelector(".sc-msg");if(!p)return;p.textContent=msg||"";p.hidden=!msg;p.setAttribute("data-ok",ok?"1":"0");
var pre=scLayer&&scLayer.querySelector(".sc-pre");if(pre)pre.hidden=!!msg}
function scShow(){var pane=scPane();if(!pane){return}
if(!scLayer){scLayer=document.createElement("div");scLayer.className="sc-layer";scLayer.id="sclayer";scLayer.hidden=true;
scLayer.innerHTML='<div class="sc-box" role="dialog" aria-modal="true" aria-label="当前终端画面">'
+'<div class="sc-bar"><b>当前终端画面</b><span class="sc-at"></span>'
+'<button type="button" class="sc-refresh">刷新</button><button type="button" class="sc-remote">切远程桌面</button>'
+'<button type="button" class="sc-x" aria-label="关闭">✕</button></div>'
+'<p class="sc-msg" hidden></p><pre class="sc-pre" tabindex="0"></pre></div>';
document.body.appendChild(scLayer)}
scLayer.hidden=false;scNote("",false);scLoad()}
function scHide(){if(scLayer)scLayer.hidden=true}
function scPaint(d){var at=scLayer&&scLayer.querySelector(".sc-at");if(at&&d&&d.at)at.textContent="更新 "+String(d.at).replace("T"," ").replace(/\+.*$/,"");
var pre=scLayer&&scLayer.querySelector(".sc-pre");if(pre)pre.textContent=(d&&typeof d.text==="string"?d.text:"")}
function scFail(msg){scNote(msg||"终端画面读不到，稍后再点刷新",false)}
function scLoad(){var pane=scPane();if(!pane||scBusy)return;scBusy=true;
fetch("/s/"+encodeURIComponent(pane)+"/screen",{credentials:"same-origin",cache:"no-store"})
.then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw Error((d&&d.error)||("读取失败（"+r.status+"）"));return d})})
.then(function(d){scPaint(d)}).catch(function(e){scFail(e&&e.message)})
.then(function(){scBusy=false})}
function scRemote(){var pane=scPane(),url=pane?"/remote/crossdesk?pane="+encodeURIComponent(pane):"/remote/crossdesk";
if(pane)fetch("/focus",{method:"POST",credentials:"same-origin",cache:"no-store",keepalive:true,
headers:{"Content-Type":"application/json","X-Board-Token":scTok()},body:JSON.stringify({pane:pane})}).catch(function(){});
var w=null;try{w=window.open(url,"_blank","noopener")}catch(e){}
if(!w)location.href=url}  // 同步新窗防 Safari 拦截；被拦时降级同页跳
document.addEventListener("click",function(e){var t=e.target;if(!t||!t.closest)return;
if(t.closest(".sc-btn")){e.preventDefault();scShow();return}
if(!scLayer||scLayer.hidden)return;
if(t.closest(".sc-x")){scHide();return}
if(t.closest(".sc-refresh")){scNote("",false);scLoad();return}
if(t.closest(".sc-remote")){scRemote();return}
if(t===scLayer){scHide()}});
document.addEventListener("keydown",function(e){if(e.key!=="Escape"||!scLayer||scLayer.hidden)return;scHide();e.preventDefault();e.stopImmediatePropagation()},true);
mounts.push(function(){scHide();var h=document.querySelector(".main .head");if(!h)return;var a=document.querySelector(".head .acts");
if(!a){a=document.createElement("div");a.className="acts";h.appendChild(a)}
if(a.querySelector(".sc-btn"))return;var b=document.createElement("button");b.type="button";b.className="pill ico sc-btn";
b.title="看屏";b.setAttribute("aria-label","看屏");b.innerHTML='__ICON__';a.appendChild(b)});
"""

JS = JS.replace("__ICON__", ICON)
