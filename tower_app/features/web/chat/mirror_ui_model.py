"""mirror_ui_model.py — 会话页状态行「模型 X / 思考 Y」点一下弹出切换菜单（Claude Code、Codex、agy 终端会话）。
菜单两段：模型、思考档位，当前项打勾；会话在跑也照样直接切，等确认时整个置灰并写原因；选中 -> POST /s/<pane>/model（见 mirror_model_switch），
菜单里显示「切换中…」，成功后状态行和圆环卡片立刻改成读回验证过的新值，失败把原因写在菜单里；现在切不了的会排队（待生效、可取消）。
窄屏（状态行被藏起来的手机/竖屏 iPad）入口是上下文圆环小卡片里的「模型」那一行，菜单从底部弹出。
JS 并进 mirror_sessions_ui.JS 的闭包（共用 hooks / mounts / LAST / P / f / t / note / poll / modelbar）；
mm-pure 段是不碰 DOM 的纯函数，单测用 node 直接跑。
面板标 role=dialog：输入框常驻聚焦（mirror_ui_blankfocus）见到可见的 dialog 就不抢焦点。"""
import json

import tower_app.features.web.chat.mirror_model_switch as sw


def data():
    """菜单数据，每次现取：出页面时由 fill() 填进脚本，点开菜单时再经 GET /models 刷新（页面常开着好几天不重载）。"""
    d = {rt: {"models": [{"id": m["id"], "label": m["label"]} for m in sw.models(rt)], "efforts": list(efforts)}
         for rt, efforts in sw.runtimes().items()}
    return json.dumps(dict(d, idle=list(sw.IDLE)), ensure_ascii=False).replace("<", "\\u003c")


def fill(js):
    """把脚本里的占位换成当前菜单数据；每次出页面都要调。"""
    return js.replace("__MM__", data())

MODEL_CSS = """.modelbar .mb-btn{cursor:pointer;border-radius:6px;margin:0 -4px;padding:0 4px;min-height:1.5em}
.modelbar .mb-btn:hover,.modelbar .mb-btn:focus-visible{background:var(--sunk);outline:0}.modelbar .mb-btn b::after{content:" ▾";color:var(--faint);font-weight:400}
.ctxr[data-mm-on] [data-mm]{cursor:pointer;text-decoration:underline dotted;text-underline-offset:3px}
.mm{position:fixed;inset:0;z-index:2147483000}.mm[hidden]{display:none}
.mm-p{position:fixed;min-width:230px;max-width:min(92vw,320px);max-height:min(72dvh,540px);overflow:auto;box-sizing:border-box;padding:6px;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:14px;box-shadow:var(--sh);font-size:var(--fz)}
.mm-h{padding:8px 12px 4px;font-size:var(--fz-s);font-weight:600;color:var(--faint)}
.mm-i{display:flex;align-items:center;gap:6px;width:100%;min-height:40px;padding:0 12px 0 6px;border:0;border-radius:10px;background:none;color:var(--fg);text-align:left;font:inherit}
.mm-i:hover:not([disabled]),.mm-i:focus-visible{background:var(--sel);outline:0}.mm-i[disabled]{opacity:.45;cursor:default}
.mm-ck{flex:none;width:1.4em;text-align:center;color:var(--run)}.mm-i small{margin-left:auto;font-size:var(--fz-xs);color:var(--mute)}
.mm-s{margin:2px 6px 6px;padding:7px 10px;border-radius:8px;background:var(--sunk);color:var(--mute);font-size:var(--fz-s);line-height:1.45}.mm-s:empty{display:none}
.mm-s.busy{background:var(--waitbg);color:var(--fg)}.mm-s.err{color:var(--old)}.mm-s.queued{background:var(--waitbg);color:var(--fg)}
.mm-c{margin:2px 6px 6px}.mm-c button{min-height:40px;padding:0 12px;border:1px solid var(--line);border-radius:10px;background:none;color:var(--fg);font:inherit;font-size:var(--fz-s)}
@media (max-width:900px){.mm{background:color-mix(in srgb,var(--fg) 30%,transparent)}.mm-p{left:0!important;right:0;bottom:0!important;top:auto!important;max-width:none;max-height:78dvh;border-radius:16px 16px 0 0;padding-bottom:calc(10px + env(safe-area-inset-bottom))}.mm-i{min-height:48px}}"""

MODEL_JS = """
// ---- 点状态行「模型 / 思考」切换（Claude Code）----
var MMD=__MM__,mmBox=null,mmSt="",mmAnchor=null,mmReq=null,mmMsg=null,mmShown="",mmUp=0,mmPend=null;
// mm-pure:begin
function mmEsc(s){return String(s).replace(/[&<>"']/g,function(c){return"&#"+c.charCodeAt(0)+";"})}
function mmSq(s){return String(s).toLowerCase().replace(/[^0-9a-z]/g,"")}
function mmSame(name,label){name=String(name||"").trim().toLowerCase();label=label.toLowerCase();return!!name&&(mmSq(name)===mmSq(label)||name.indexOf(label+" ")===0)}
function mmCur(rt,sl){sl=sl||{};var D=MMD[rt],e=String(sl.effort||"").trim().toLowerCase(),m=D.models.filter(function(x){return mmSame(sl.model,x.label)})[0];return{model:m?m.id:"",effort:D.efforts.indexOf(e)>=0?e:""}}
function mmBusy(st){return st==="等确认"?"会话在等确认，先处理确认框":""}  // 在跑不禁选：直接在终端里切
function mmDone(d){return(d.same?"已经是 ":d.kind==="effort"?"思考档位已切换为 ":"模型已切换为 ")+(d.model||d.effort)+(d.next?"，下一句起用":"")+(d.warn?"。"+d.warn:"")}
function mmPending(pend,kind){return (pend&&pend.items||[]).filter(function(x){return x.kind===kind})[0]||null}
function mmItem(kind,v,label,cur,off,hint,pend){var p=mmPending(pend,kind),queued=!!p&&p.state==="queued"&&p.value===v,on=cur[kind]===v;  // 待生效只标在「选了的那一项」上，且不用 ✓ 冒充已生效
return'<button type="button" class="mm-i" aria-pressed="'+on+'" data-k="'+kind+'" data-v="'+mmEsc(v)+'"'+(off?" disabled":"")+'><span class="mm-ck">'+(on?"✓":"")+"</span><span>"+mmEsc(label)+"</span>"+(queued?"<small>待生效</small>":hint?"<small>"+mmEsc(hint)+"</small>":"")+"</button>"}
function mmFails(pend){return ((pend&&pend.items)||[]).filter(function(x){return x.state==="failed"}).map(function(x){return x.kind+"："+x.error})}
function mmStatus(st,pend,msg){if(mmBusy(st))return["busy",mmBusy(st)];if(pend&&pend.inflight)return["","切换中…"];var f=mmFails(pend);
if(f.length)return["err","待切换没成功 —— "+f.join("；")];var q=((pend&&pend.items)||[]).filter(function(x){return x.state!=="failed"});
if(q.length)return["queued","已排队，等这一轮跑完生效（不打断当前这步）："+q.map(function(x){return (x.kind==="model"?"模型 ":"思考 ")+x.value}).join("、")];
return msg?["err",msg]:["",""]}
function mmHtml(rt,cur,st,pend,msg){var D=MMD[rt],off=!!mmBusy(st)||!!(pend&&(pend.inflight||pend.cancelling)),top=mmStatus(st,pend,msg);
return'<div class="mm-p" role="dialog" aria-label="切换模型和思考档位"><div class="mm-s '+top[0]+'" role="status">'+mmEsc(top[1])+'</div><div class="mm-h">模型</div>'+
D.models.map(function(m){return mmItem("model",m.id,m.label,cur,off,"",pend)}).join("")+'<div class="mm-h">思考档位</div>'+
D.efforts.map(function(e){return mmItem("effort",e,e,cur,off,e==="max"?"仅本会话":"",pend)}).join("")+
(((pend&&pend.items)||[]).length?'<div class="mm-c"><button type="button" data-mm-cancel="1">取消待切换</button></div>':"")+"</div>"}
// mm-pure:end
function mmRt(){var s=LAST.status_line,rt=s&&s.runtime;return rt&&MMD[rt]&&rt!=="idle"&&!(f&&f.dataset.codex==="1")?rt:""}  // 桌面原生 Codex（data-codex=1）不走终端，不开菜单
function mmCurNow(){var r=mmRt();return r?mmCur(r,LAST.status_line):{model:"",effort:""}}
function mmPaint(){if(!mmBox||mmBox.hidden)return;var h=mmHtml(mmRt(),mmCurNow(),mmSt,mmReq?{items:[],when:"next-turn",inflight:1}:mmPend,mmMsg);if(h===mmShown)return;mmShown=h;mmBox.innerHTML=h;mmPlace()}  // 内容没变不重画：长轮询每秒都会进来，重画会丢键盘焦点
function mmPlace(){var p=mmBox.querySelector(".mm-p");if(!p||!mmAnchor||!document.contains(mmAnchor)&&p.style.left)return;if(innerWidth<=900){p.style.left=p.style.bottom="";return}
var r=mmAnchor.getBoundingClientRect(),w=p.offsetWidth;p.style.left=Math.max(8,Math.min(r.left,innerWidth-w-8))+"px";p.style.bottom=Math.max(8,innerHeight-r.top+6)+"px";p.style.top="auto"}
function mmShut(){if(mmBox)mmBox.hidden=true;mmMsg=null;mmShown="";if(t&&document.contains(t)&&!matchMedia("(pointer: coarse)").matches)t.focus({preventScroll:true})}  // 关菜单后焦点回输入框（触屏不弹键盘）
function mmGhost(){return Date.now()-mmUp<800}  // 手指点开菜单后紧跟着的合成点击会落在刚弹出来的菜单上：不算选了那一项，也不算点了空白；有新的按下就是真点击
function mmOpen(anchor){if(!mmRt())return;if(!mmBox){mmBox=document.createElement("div");mmBox.className="mm";mmBox.id="mm";mmBox.hidden=true;document.body.appendChild(mmBox);
mmBox.addEventListener("pointerdown",function(){mmUp=0},true);mmBox.addEventListener("mousedown",function(e){if(e.target===mmBox&&!mmGhost())mmShut()});
mmBox.addEventListener("click",function(e){if(mmGhost())return;var c=e.target.closest&&e.target.closest("[data-mm-cancel]");if(c)return mmCancel();var b=e.target.closest&&e.target.closest(".mm-i");if(b&&!b.disabled)mmPick(b.dataset.k,b.dataset.v)});
document.addEventListener("keydown",function(e){if(e.key==="Escape"&&mmBox&&!mmBox.hidden){e.preventDefault();e.stopPropagation();mmShut()}},true)}
mmAnchor=anchor;mmMsg=null;mmShown="";mmBox.hidden=false;mmPaint();mmLoad();var b=mmBox.querySelector('.mm-i[aria-pressed="true"]:not([disabled])')||mmBox.querySelector(".mm-i:not([disabled])");if(b)b.focus()}
function mmLoad(){fetch("/models",{credentials:"same-origin"}).then(function(r){return r.ok?r.json():null}).then(function(d){if(d&&d.claude){MMD=d;mmPaint()}}).catch(function(){})}  // 取不到就用出页面时那份
function mmPick(kind,v){var cur=mmCurNow();if(mmReq||mmBusy(mmSt)||cur[kind]===v)return;var p0=P,body={};body[kind]=v;mmReq={kind:kind,v:v};mmMsg=null;mmPaint();
fetch("/s/"+encodeURIComponent(p0)+"/model",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:JSON.stringify(body)})
.then(function(r){return r.text().then(function(x){if(!r.ok)throw new Error(x||"切换失败");return JSON.parse(x)})})
.then(function(d){mmReq=null;if(p0!==P)return;
if(d.queued){mmPend={items:(mmPend&&mmPend.items||[]).filter(function(x){return x.kind!==d.kind}).concat([{kind:d.kind,value:d.model||d.effort,state:"queued",error:""}]),when:"next-turn"};mmMsg=null;mmPaint();note.textContent="已排队，等这一轮跑完生效";return}  // 现在切不了：只排队，绝不假装已切
var sl=Object.assign({},LAST.status_line||{});if(d.model)sl.model=d.model;if(d.effort)sl.effort=d.effort;LAST.status_line=sl;modelbar(sl);if(LAST.ring)ring(LAST.ring);mmDeco();
note.textContent=mmDone(d);mmShut()})  // 不调 poll()：它会清空 LAST，长轮询只发变化的字段，状态行数据就一直回不来
.catch(function(e){mmReq=null;if(p0!==P)return;mmMsg=e instanceof TypeError?"网络不通，没切成":e.message;mmPaint()})}
function mmDeco(){var b=$("modelbar"),on=!!mmRt();if(!b)return;if(on)[].slice.call(b.querySelectorAll(".mb-cell"),0,2).forEach(function(c){c.classList.add("mb-btn");c.setAttribute("role","button");c.tabIndex=0;c.setAttribute("aria-haspopup","dialog");c.title="点击切换模型 / 思考档位"});
var r=$("ctxr");if(r){if(on)r.setAttribute("data-mm-on","");else r.removeAttribute("data-mm-on")}if(typeof cpSync==="function")cpSync()}
function mmCancel(){if(mmReq)return;mmReq={cancel:1};mmPend=Object.assign({items:(mmPend&&mmPend.items)||[]},{cancelling:1});mmPaint();
fetch("/s/"+encodeURIComponent(P)+"/modelcancel",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:"{}"})
.then(function(r){return r.text().then(function(x){if(!r.ok)throw new Error(x||"取消失败");return JSON.parse(x)})})
.then(function(){mmReq=null;mmPend=null;mmMsg=null;mmPaint();note.textContent="已取消待切换"})
.catch(function(e){mmReq=null;mmMsg=e instanceof TypeError?"网络不通，没取消":e.message;mmPaint()})}
hooks.push(function(d){mmSt=d.status;if("model_pending" in d)mmPend=d.model_pending;if("status_line" in d)mmDeco();if(mmBox&&!mmBox.hidden){if(!mmRt())mmShut();else mmPaint()}});
mounts.push(function(){mmReq=null;mmMsg=null;mmPend=(LAST&&LAST.model_pending)||null;mmSt=(LAST&&LAST.status)||"";if(mmBox)mmBox.hidden=true;mmDeco();
var b=$("modelbar");if(b){b.addEventListener("click",function(e){var c=e.target.closest(".mb-btn");if(c)mmOpen(c)});
b.addEventListener("keydown",function(e){var c=e.target.closest&&e.target.closest(".mb-btn");if(c&&(e.key==="Enter"||e.key===" ")){e.preventDefault();mmOpen(c)}})}
var r=$("ctxr");if(r){r.addEventListener("pointerup",function(e){var c=e.button===0&&e.target.closest&&e.target.closest("[data-mm]");if(c&&mmRt()){mmUp=Date.now();mmOpen(c)}},true);
r.addEventListener("click",function(e){if(Date.now()-mmUp<800){e.stopPropagation();e.preventDefault()}},true)}});  // 圆环卡片每秒被重写：用 pointerup 认目标，别等 click（按下和松开不在同一个节点上就不触发）；随后的 click 吞掉，免得卡片被收起"""
