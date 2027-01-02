"""tip_ui.py — 输入框上方「额度快用完，建议换工具」提示条和换之前的确认窗。内容全由 /s/<pane>/m 的 quota_tip 画。"""
import html
import json

from tower_app.features.web.core import mirror_icons as icons


def bar(pane):
    return f'<div class="qt" id="qtBar" data-pane="{html.escape(pane, quote=True)}" role="region" aria-label="额度提醒" hidden></div>'


CSS = """
.qt{display:flex;align-items:center;flex-wrap:wrap;gap:8px 10px;margin:4px var(--col) 6px;padding:9px 10px 9px 14px;border:1px solid color-mix(in srgb,var(--wait) 34%,var(--line));border-radius:var(--r-lg);background:color-mix(in srgb,var(--wait) 7%,var(--card));color:var(--fg);font-size:var(--fz-s);box-sizing:border-box}
.qt[hidden]{display:none}
.qt.calm{border-color:var(--line);background:var(--card)}
.qt>svg{flex:none;width:16px;height:16px;fill:none;stroke:var(--wait);stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.qt.calm>svg{stroke:var(--mute)}.qt.done>svg{stroke:var(--run)}
.qt-tx{flex:1 1 220px;min-width:0;line-height:1.45;overflow-wrap:anywhere}
.qt-tx b{display:block;font-weight:600}.qt-tx small{display:block;color:var(--mute);font-size:var(--fz-xs)}
.qt-err{color:var(--old);font-size:var(--fz-xs)}.qt-err:empty{display:none}
.qt-acts{display:flex;gap:6px;margin-left:auto}
.qt-b{height:32px;padding:0 13px;border:0;border-radius:var(--r-sm);background:color-mix(in srgb,var(--fg) 8%,var(--card));color:var(--fg);font:500 var(--fz-s)/1 var(--sans);white-space:nowrap;cursor:pointer}
.qt-b:hover:not(:disabled){background:color-mix(in srgb,var(--fg) 14%,var(--card))}
.qt-b.pri{background:var(--fg);color:var(--bg);font-weight:600}.qt-b.pri:hover:not(:disabled){background:color-mix(in srgb,var(--fg) 86%,var(--bg))}
.qt-b:disabled{opacity:.55;cursor:default}
.qt-b:focus-visible{outline:2px solid var(--fg);outline-offset:2px}
.qt-veil{position:fixed;inset:0;z-index:950;display:flex;align-items:center;justify-content:center;padding:20px;background:rgba(0,0,0,.42)}
html:has(>body>.qt-veil)>tower-voice{visibility:hidden}  /* 语音小球在最上层，会压住字 */
.qt-win{width:min(430px,100%);max-height:100%;overflow-y:auto;padding:18px;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card);color:var(--fg);box-shadow:var(--sh);font:400 var(--fz-s)/1.5 var(--sans);box-sizing:border-box}
.qt-win h3{margin:0 0 4px;font:600 var(--fz-h)/1.4 var(--sans)}.qt-win p{margin:0;color:var(--mute)}
.qt-row{margin-top:14px}.qt-row div:first-child{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 10px}
.qt-row b{font-weight:600}.qt-row span{color:var(--mute)}.qt-row.w span{color:var(--wait)}
.qt-m{position:relative;height:6px;margin-top:6px;border-radius:3px;background:color-mix(in srgb,var(--fg) 12%,var(--card))}
.qt-m i{position:absolute;inset:0 auto 0 0;border-radius:3px;background:var(--run)}.qt-row.w i{background:var(--wait)}
.qt-m u{position:absolute;top:-3px;width:2px;height:12px;margin-left:-1px;background:var(--fg)}
.qt-win .qt-key{margin-top:10px;font-size:var(--fz-xs)}
.qt-win .qt-err{margin-top:10px}
.qt-end{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}
@media (prefers-reduced-motion:no-preference){.qt.busy>svg{animation:qt-r 1s linear infinite}@keyframes qt-r{to{transform:rotate(360deg)}}}
@media (max-width:820px),(pointer:coarse){.qt-b{height:40px}}
@media (max-width:600px){.qt-acts{width:100%}.qt-acts .qt-b,.qt-end .qt-b{flex:1}
.qt-veil{padding:0;align-items:flex-end}.qt-win{width:100%;border-width:1px 0 0;border-radius:var(--r-lg) var(--r-lg) 0 0;padding-bottom:calc(16px + env(safe-area-inset-bottom))}}
"""

_ICONS = json.dumps({"warn": icons.svg("triangle-alert"), "busy": icons.svg("loader-circle"), "ok": icons.svg("check")})

JS = r"""
(function(){var IC=__ICONS__,tip=null,win=null,timer=0,sent={},drawn="",from=null;
var STEP={created:"正在请旧会话写交接…",awaiting_doc:"旧会话正在写交接…",launching:"正在开新会话…",awaiting_ack:"新会话正在读交接…",migrating:"正在搬置顶和提醒…",closing:"正在收尾…"};
function box(){var b=$("qtBar");return b&&b.dataset.pane===P?b:null}
function el(t,c,x){var e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}
function btn(text,run,pri){var b=el("button","qt-b"+(pri?" pri":""),text);b.type="button";b.onclick=function(){run(b)};return b}
function ask(body){return fetch("/quota/tip",{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(body)})
.then(function(r){return r.text().then(function(raw){var d=null;try{d=JSON.parse(raw)}catch(e){}if(!r.ok||!d){var e=new Error(d&&d.error||(r.status===403?"页面凭证已更新，请刷新后重试":"没办成，请稍后再试"));e.gone=r.status===404&&!!body.id;throw e}return d})})}
function err(where,e){var n=where&&where.querySelector(".qt-err");if(n)n.textContent=e&&e.message||"网络不通，请稍后再试"}
function lock(where,on){if(where)where.querySelectorAll("button").forEach(function(b){b.disabled=on})}
function shut(){if(!win)return;win.remove();win=null;if(from&&from.isConnected)from.focus({preventScroll:true});from=null}
function set(next){tip=next;draw()}
function run(where,body,then){var p=P;lock(where,true);err(where,{message:" "});return ask(body).then(function(d){if(p===P)then(d)}).catch(function(e){if(p!==P)return;if(e.gone)return over();lock(where,false);err(where&&where.isConnected?where:box(),e)})}
function over(){set(null);if(window.__tnPoll)__tnPoll()}  // 作业在别处收起或过期了：不再盯着，按最新额度重画
function hide(){var b=box(),p=P;run(b,{pane:p,action:"hide"},function(){sent[p]=1;set(null)})}
function open(b){shut();from=b;var t=tip,to=t.to,v=el("div","qt-veil"),w=el("div","qt-win");w.setAttribute("role","dialog");w.setAttribute("aria-modal","true");w.setAttribute("aria-label","换到 "+to.name);
w.appendChild(el("h3","","把这个会话换到 "+to.name+"？"));w.appendChild(el("p","","会先写好交接，再开新会话接着做（"+to.label+"），旧会话随后关闭。"));
t.rows.forEach(function(r){var x=el("div","qt-row"+(r.warn?" w":"")),h=el("div"),m=el("div","qt-m"),i=el("i"),u=el("u");h.appendChild(el("b","",r.name));h.appendChild(el("span","",r.text));i.style.width=Math.min(100,r.used)+"%";u.style.left=r.time+"%";m.appendChild(i);m.appendChild(u);x.appendChild(h);x.appendChild(m);w.appendChild(x)});
w.appendChild(el("p","qt-key","竖线是本周时间过了多少；彩条超过竖线，就是用得偏快。"));var e=el("div","qt-err");e.setAttribute("role","alert");w.appendChild(e);
var end=el("div","qt-end"),no=btn("取消",shut);end.appendChild(no);end.appendChild(btn("换到 "+to.name,function(){run(w,{pane:t.pane,action:"switch"},function(d){shut();set(d.tip)})},true));w.appendChild(end);
v.appendChild(w);v.onclick=function(ev){if(ev.target===v)shut()};document.body.appendChild(v);win=v;no.focus({preventScroll:true})}
function act(name){var b=box(),id=tip.job.id;run(b,{id:id,action:name},function(d){if(name==="retry")set({pane:P,job:d.job});else over()})}
function visit(){var u="/s/"+encodeURIComponent(tip.job.new_pane);if(window.towerReminderNavigate)towerReminderNavigate(u);else location.href=u}
function follow(){clearTimeout(timer);if(!tip||!tip.job||!tip.job.busy)return;var p=P,id=tip.job.id;timer=setTimeout(function(){if(p!==P)return;ask({id:id,action:"status"}).then(function(d){if(p!==P||!tip||!tip.job||tip.job.id!==id)return;if(d.job)set({pane:p,job:d.job});else over()}).catch(function(e){if(p!==P||!tip||!tip.job||tip.job.id!==id)return;if(e.gone)over();else follow()})},2000)}
function draw(){var b=box();if(!b)return;var key=JSON.stringify(tip);if(key===drawn&&b.dataset.on===(tip?"1":"0"))return follow();drawn=key;b.dataset.on=tip?"1":"0";
var w=gap()<=80;b.textContent="";b.hidden=!tip;b.className="qt";if(tip){var j=tip.job,icon="warn",head,sub,acts=[];
if(!j){head=tip.title;sub=tip.sub;acts=tip.to?[btn("先不换",hide),btn("换到 "+tip.to.name,open,true)]:[btn("知道了",hide)]}
else if(j.stage==="done"||j.stage==="close_failed"){icon="ok";b.className="qt calm done";head="已换到 "+j.name+"，接着做";sub=j.stage==="done"?"前面的进度已交接过去":"进度已交接过去，但旧窗口没关掉，可以手动关";if(j.new_pane)acts=[btn("打开新会话",visit,true)];if(j.stage!=="done")acts.unshift(btn("知道了",function(){act("drop")}))}
else if(j.busy){icon="busy";b.className="qt calm busy";head="正在换到 "+j.name;sub=STEP[j.stage]||"处理中…";if(j.can_cancel)acts=[btn("不换了",function(){act("cancel")})]}
else{head="没换到 "+j.name;sub=j.reason||"中途停住了";acts=[j.can_cancel?btn("不换了",function(){act("cancel")}):btn("知道了",function(){act("drop")})];if(j.can_retry)acts.push(btn("重试",function(){act("retry")},true))}
b.innerHTML=IC[icon];var x=el("div","qt-tx");x.appendChild(el("b","",head));x.appendChild(el("small","",sub));var e=el("span","qt-err");e.setAttribute("role","alert");x.appendChild(e);b.appendChild(x);
if(acts.length){var a=el("div","qt-acts");acts.forEach(function(n){a.appendChild(n)});b.appendChild(a)}}
if(w)down(false);follow()}
hooks.push(function(d){if(!d||!("quota_tip" in d))return;var next=d.quota_tip||null;if(next&&next.pane!==P)return;
if(!next)delete sent[P];else if(!next.job&&sent[P])return;  // 刚点了「先不换」，路上那份旧数据不再弹出来
if(tip&&tip.job&&!(next&&next.job))return;  // 换的过程以作业进度为准，路上的旧数据不盖回去
if(sending(next))return;tip=next;draw()});
function sending(next){var b=box();return !!(b&&b.querySelector("button:disabled")&&!(next&&next.job))}  // 正在提交，别把按钮重画掉
mounts.push(function(){clearTimeout(timer);shut();tip=null;drawn=""});
document.addEventListener("keydown",function(e){if(!win)return;if(e.key==="Escape"&&!e.isComposing){e.preventDefault();e.stopImmediatePropagation();shut()}
else if(e.key==="Tab"){var q=[].slice.call(win.querySelectorAll("button:not(:disabled)")),i=q.indexOf(document.activeElement);if(q.length){e.preventDefault();q[(i+(e.shiftKey?-1:1)+q.length)%q.length].focus()}}},true)})();
""".replace("__ICONS__", _ICONS)
