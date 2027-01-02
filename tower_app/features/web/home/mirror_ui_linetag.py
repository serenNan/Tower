"""mirror_ui_linetag.py — 桌面右键和手机长按共用「急 / 普通 / 稍后」及「置顶 / 取消置顶」菜单。
选中走 POST /sessions/tag（带 X-Board-Token，入参 {id, pane, created, tag}）；改名、换分组走 POST /sessions/meta，台账里的线归属开线时就定了，不给换分组；置顶项自己带 data-pin/data-on（dataset 赋值，不拼进 innerHTML），
命中 document 上已有的 [data-pin] 写入口走 POST /pins，成功才关菜单、失败把「失败，重试」留在菜单上。菜单开着时盯 .side 的 scroll 关菜单（scroll 不冒泡）。
通知按行的 data-pid 设置，不依赖台账登记。
LT_JS 并进 mirror_sessions_ui.JS 的闭包（共用 sl / $）。"""

LT_CSS = """.lt-menu{position:fixed;touch-action:manipulation;z-index:60;display:flex;flex-direction:column;min-width:104px;padding:4px;border:1px solid var(--line);border-radius:8px;background:var(--card);box-shadow:0 4px 16px rgba(0,0,0,.25)}
.lt-menu button{display:flex;align-items:center;justify-content:space-between;gap:10px;border:0;border-radius:5px;background:none;color:var(--fg);font-size:13px;padding:6px 10px;cursor:pointer;text-align:left}
.lt-menu button:hover,.lt-menu button:focus-visible{background:var(--sel);outline:none}
.lt-menu:not([role=menu]) button[aria-pressed="true"]::after{content:"\\2713";color:var(--faint)}
.lt-menu[role=menu]{min-width:178px;padding:5px;max-height:calc(100dvh - 8px);overflow:auto;box-sizing:border-box}
.lt-menu button{min-height:32px}@media(hover:none){.lt-menu button{min-height:40px}}.lt-menu button>svg{color:var(--remind,#d98016)}
.lt-menu :is([aria-pressed=false],[aria-checked=false])>svg{visibility:hidden}.lt-menu .lt-heading{margin:4px 3px 0;padding:7px 7px 4px;border-top:1px solid var(--line);font-size:11px;color:var(--faint)}
.lt-menu [data-error=true]::after{content:"失败，重试";font-size:11px;color:var(--old)}.lt-menu [data-error=true]>svg{display:none}
.side a .notify-mark{color:var(--faint)}
.notify-mark svg{fill:none;stroke:currentColor;stroke-width:1.8;stroke-linejoin:round;stroke-linecap:round}
.lt-menu .pinitem{margin-top:2px;border-top:1px solid var(--line);border-radius:0 0 5px 5px;padding-top:8px}
.lt-menu .urgent{color:var(--old)}.lt-menu .later{color:var(--mute)}.lt-menu .normal{color:var(--you)}
.lt-menu i{display:inline-flex;align-items:center;gap:8px;font-style:normal;color:var(--fg)}.lt-menu i small{font-size:11px;color:var(--faint)}.lt-menu svg{width:15px;height:15px}.lt-menu .urgent i svg{color:var(--old)}.lt-menu .normal i svg{color:var(--mute)}.lt-menu .later i svg{color:var(--faint)}
.side .ct.ut{background:none!important;border:0!important;padding:0!important;display:inline-flex;vertical-align:-2px}.side .ct.ut svg{width:14px;height:14px}.side .ct.ut.urgent{color:var(--faint)}.side a[data-you] .ct.ut.urgent{color:var(--old)}.side .ct.ut.later{color:var(--mute)}.side .ct.ut.shared{color:var(--done)}.lt-menu button:is(:disabled,[aria-disabled=true]){opacity:.55}
.lt-toast{position:fixed;z-index:61;left:50%;bottom:24px;transform:translateX(-50%);padding:6px 14px;border-radius:999px;background:var(--card);border:1px solid var(--line);color:var(--old);font-size:13px}"""

LT_JS = """
var LTL={urgent:"急",normal:"普通",later:"稍后"},LTI=__LTI__,ltM=null,ltSc=null;
function ltClose(){if(ltM){ltM.remove();ltM=null}if(ltSc){ltSc.removeEventListener("scroll",ltClose);ltSc=null}}
function ltToast(t){var n=document.createElement("div");n.className="lt-toast";n.setAttribute("role","status");n.textContent=t;document.body.appendChild(n);setTimeout(function(){n.remove()},2500)}
function ltMark(a,tag){a.dataset.tag=tag;var b=a.querySelector(".row-bottom");if(!b)return;var o=b.querySelector(".ct.urgent,.ct.later");if(o)o.remove();
if(tag!=="normal"){var i=document.createElement("i");i.className="ct ut "+tag;i.setAttribute("role","img");i.title=LTL[tag];i.setAttribute("aria-label",LTL[tag]);i.innerHTML=LTI[tag];b.appendChild(i)}}
function ltSet(a,tag){var side=document.querySelector(".side"),s=$("say"),tk=(side&&side.dataset.tok)||(s&&s.dataset.tok)||"";
if(a.dataset.tag===tag)return;if(!tk){ltToast("取不到页面令牌，刷新后再试");return}
fetch("/sessions/tag",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tk},
body:JSON.stringify({id:a.dataset.id||"",pane:a.dataset.lpane||a.dataset.pid||"",created:a.dataset.created||"",tag:tag})})
.then(function(r){return r.json().catch(function(){return{}}).then(function(j){return{r:r,j:j}})})
.then(function(x){if(!x.r.ok||!x.j.ok)throw new Error(x.j.error||("保存失败（"+x.r.status+"）"));ltMark(a,tag)})
.catch(function(err){ltToast(err.message||"保存失败")})}
function ltMeta(a,patch,onOk){var side=document.querySelector(".side"),s=$("say"),tk=(side&&side.dataset.tok)||(s&&s.dataset.tok)||"";
if(!tk){ltToast("取不到页面令牌，刷新后再试");return}
var body=Object.assign({id:a.dataset.id||"",pane:a.dataset.lpane||a.dataset.pid||"",created:a.dataset.created||""},patch);
fetch("/sessions/meta",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tk},body:JSON.stringify(body)})
.then(function(r){return r.json().catch(function(){return{}}).then(function(j){return{r:r,j:j}})})
.then(function(x){if(!x.r.ok||!x.j.ok)throw new Error(x.j.error||("保存失败（"+x.r.status+"）"));if(onOk)onOk(x.j)})
.catch(function(err){ltToast(err.message||"保存失败")})}
function ltSleep(a,act){var side=document.querySelector(".side"),s=$("say"),tk=(side&&side.dataset.tok)||(s&&s.dataset.tok)||(document.body&&document.body.dataset&&document.body.dataset.csrf)||"";
if(!tk){ltToast("取不到页面令牌，刷新后再试");return}
ltToast(act==="wake"?"正在唤醒…":"正在休眠…");
fetch("/s/"+encodeURIComponent(a.dataset.pid)+"/"+act,{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":tk},body:"{}"})
.then(function(r){return r.json().catch(function(){return{}}).then(function(j){if(!r.ok||!j.ok)throw new Error(j.message||j.error||("操作失败（"+r.status+"）"));return j})})
.then(function(j){ltToast(j.message||(act==="wake"?"已唤醒":"已休眠"));if(typeof poll==="function")poll();else setTimeout(function(){location.reload()},400)})
.catch(function(err){ltToast(err.message||"操作失败")})}
function ltRename(a){var nm=a.querySelector(".nm"),full=(nm&&nm.textContent||"").trim(),line=!!a.dataset.id,no=line?(/^#\\S+\\s+/.exec(full)||[""])[0]:"",cur=full.slice(no.length);  // 台账线的编号不让改，保存时由后端补回
towerAsk({title:"改名",note:line?"":"留空恢复默认名字",input:cur},[{label:"取消"},{label:"保存",value:true,tone:"main"}]).then(function(val){
if(val===undefined)return;val=val.trim();if(val===cur)return;if(line&&!val){ltToast("名字不能为空");return}
ltMeta(a,{name:val},function(){if(nm&&val)nm.textContent=no+val})})}
function ltOpen(a,x,y,touch){var pr=a.closest(".pr"),pb=pr?pr.querySelector(".pin"):null,curHub=(pr&&pr.dataset.hub)||"work",nextHub=curHub==="personal"?"work":"personal",slp=!!a.closest("details.sleepfold");
ltClose();var m=document.createElement("div");m.className="lt-menu";m.setAttribute("role","menu");
m.innerHTML=((a.dataset.id||a.dataset.lpane)?["urgent","normal","later"].map(function(k){return '<button type="button" role="menuitem" class="'+k+'" data-tag="'+k+'" aria-pressed="'+(a.dataset.tag===k)+'"><i>'+LTI[k]+LTL[k]+(k==="urgent"?"<small>资源优先</small>":"")+"</i>"+LTI.check+"</button>"}).join(""):"")
+'<button type="button" role="menuitem" data-act="rename"><i>'+LTI.edit+'改名</i></button>'
+(a.dataset.id?"":'<button type="button" role="menuitem" data-act="group" data-group="'+nextHub+'"><i>'+LTI.folder+(nextHub==="personal"?"移到个人":"移到工作")+'</i></button>')
+(pb?'<button type="button" role="menuitem" class="pinitem"><i>'+LTI.pin+(pb.dataset.on==="1"?"置顶":"取消置顶")+"</i></button>":"")
+(window.__tnSleep?'<button type="button" role="menuitem" class="sleepitem" data-sl-act="'+(slp?"wake":"sleep")+'"><i>'+LTI[slp?"sun":"moon"]+(slp?"唤醒会话":"休眠会话")+"</i></button>":"")
+(window.towerNotifySwitches?'<div class="lt-heading">通知</div>'+["手机 Bark","电脑桌面"].map(function(label,index){
return '<button type="button" role="menuitemcheckbox" aria-checked="false" aria-disabled="true"><i>'+LTI[index?'monitor':'phone']+label+'</i>'+LTI.check+'</button>'}).join(""):"");
var pi=m.querySelector(".pinitem");  // 置顶值走 dataset 赋值：行上 data-pin 是 HTML 转义过的，拼进 innerHTML 会串味；自带 data-pin/data-on 也不怕轮询换掉原行
if(pi&&pb){pi.dataset.pin=pb.dataset.pin;pi.dataset.on=pb.dataset.on}
document.body.appendChild(m);ltM=m;if(window.towerNotifySwitches)window.towerNotifySwitches(m,a.dataset.pid);
m.style.left=Math.max(4,Math.min(x,innerWidth-m.offsetWidth-4))+"px";
var ty=touch?y-m.offsetHeight-12:y;  // 手指长按：菜单让到指尖上方，松手那次点击砸不到首项；鼠标右键仍贴光标
m.style.top=Math.max(4,Math.min(ty,innerHeight-m.offsetHeight-4))+"px";
ltSc=document.querySelector(".side");if(ltSc)ltSc.addEventListener("scroll",ltClose,{passive:true});  // 真正滚的是 .side，且 scroll 不冒泡，只能盯它
m.addEventListener("click",function(e){var k=e.target.closest("button");if(!k)return;
if(k.getAttribute('role')==='menuitemcheckbox'){if(k.dataset.covered==='true')ltClose();return}  // 被「设置 → 通知」盖住的，点了去设置页
if(k.classList.contains("pinitem"))return;  // 置顶交给 document 的 [data-pin] 写入口：成功才关菜单，失败把「失败，重试」留在菜单上
if(k.dataset.act==="rename"){ltClose();ltRename(a);return}
if(k.dataset.act==="group"){ltClose();var g=k.dataset.group;ltMeta(a,{group:g},function(){if(pr)pr.dataset.hub=g;var hb=a.querySelector(".hb-pill");if(hb){hb.textContent=g==="personal"?"个人":"工作";hb.setAttribute("aria-label","归属："+hb.textContent)}});return}
if(k.classList.contains("sleepitem")){ltClose();ltSleep(a,k.dataset.slAct);return}
ltClose();ltSet(a,k.dataset.tag)});var f=m.querySelector("button");if(f)f.focus()}
if(sl){sl.addEventListener("contextmenu",function(e){var a=e.target.closest(".pr>a[data-pid]");if(!a||!matchMedia("(hover:hover)").matches||(e.pointerType&&e.pointerType!=="mouse"))return;e.preventDefault();ltOpen(a,e.clientX,e.clientY)})}
document.addEventListener("pointerdown",function(e){if(ltM&&!e.target.closest(".lt-menu"))ltClose()},true);  // 鼠标按下、手指点外部都走这一条，不再重复挂 mousedown
document.addEventListener("keydown",function(e){if(ltM&&e.key==="Escape")ltClose()});
window.addEventListener("resize",ltClose);"""
import json as _json
import tower_app.features.web.chat.mirror_ui_waitlist as _wl
_ICONS = {
    **_wl._PATH,
    'check': '<path d="M20 6 9 17l-5-5"/>',
    'pin': '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
    'edit': '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z"/>',
    'folder': '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.93a2 2 0 0 1-1.66-.9l-.82-1.2A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>',
    'moon': '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
    'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    'phone': '<rect width="14" height="20" x="5" y="2" rx="2" ry="2"/><path d="M12 18h.01"/>',
    'monitor': '<rect width="20" height="14" x="2" y="3" rx="2"/><line x1="8" x2="16" y1="21" y2="21"/><line x1="12" x2="12" y1="17" y2="21"/>',
}
LT_JS = LT_JS.replace("__LTI__", _json.dumps({key: _wl._SVG.format(path) for key, path in _ICONS.items()}))
