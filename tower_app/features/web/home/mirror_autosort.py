"""mirror_autosort.py — 会话列表「手动/自动」排序：档位判定（服务端）、设置里的开关、自动排序前端脚本。

服务端只给每行输出元数据（data-rank / data-mt / data-fold），顺序与置顶仍由 mirror_list 原样出；
自动模式在前端按元数据重排，关掉即把服务端原样 HTML 放回。JS 并进 mirror_sessions_ui.JS 的闭包（共用 sl / filt / mark）。
同档同区内：紧急（i.ut.urgent）> 蓝点未读（a.unread，选中不算）> 活动桶 > 原位。
档位：0 在等我（含等点选）、1 后台运行中、2 运行中、3 闲置、4 建议休眠、5 已停。已停只认明确的「不在/已停/已终止」，做完但窗口还在一律算闲置；建议休眠整体沉底，不被历史火苗/等你顶到前面。
整线状态优先：子会话只在整线闲置时把父行提上来，不覆盖整线的在等我/后台运行/运行中。
自动模式只保留有置顶时的「置顶 / 未置顶」分区标题，不显示档位标题，也不自动折叠，所有行直接平铺。"""

WAIT, BG, RUN, IDLE, SLEEP_SUG, STOP = 0, 1, 2, 3, 4, 5
STOPPED = ("不在", "已停", "已终止")
BASE = {"run": RUN, "old": WAIT, "you": WAIT, "oth": IDLE, "idle": IDLE}
KID_RANK = {"old": WAIT, "you": WAIT, "back": BG, "run": RUN}


def rank(p, state, kid_states=()):
    """整线状态 state（old/you/run/oth/idle）-> 档位；kid_states 是折叠子会话的提醒（old/you/back/run）。"""
    if p.get("status") in STOPPED:
        return STOP
    if p.get("sleep_suggested"):
        return SLEEP_SUG
    if p.get("status") == "等确认":
        own = WAIT
    elif (state == "run" and p.get("line_bg")) or (state not in ("old", "you") and p.get("own_bg")):
        own = BG
    else:
        own = BASE.get(state, IDLE)
    if own < IDLE:
        return own
    return min([own] + [KID_RANK[k] for k in kid_states if k in KID_RANK])


def foldable(r, stuck, has_kids, nested, state):
    """服务端折叠资格标记（保留输出，前端自动模式不再自动折叠）。"""
    return r >= IDLE and state != "oth" and not stuck and not has_kids and not nested


def attrs(p, r, fold):
    return f' data-rank="{r}" data-mt="{int(p.get("mt") or 0)}" data-fold="{1 if fold else 0}"'


PANEL = ('<h4>会话列表排序</h4><p class="srt-p">自动：等你的、在跑的排前面，置顶的一直在上。手动：按你拖的顺序。</p>'
         '<div class="srt" role="group" aria-label="会话列表排序"><button type="button" data-autosort="manual" aria-pressed="true">手动</button>'
         '<button type="button" data-autosort="auto" aria-pressed="false">自动</button></div>')
PANEL_CSS = """.srt-p{margin:0 0 10px;color:var(--mute);font-size:13px;line-height:1.5}.srt{display:inline-flex;gap:2px;margin:0 0 18px;padding:3px;border-radius:var(--r);background:var(--sel)}
.srt button{min-width:76px;height:32px;padding:0 14px;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);font:600 13px var(--sans);cursor:pointer}
.srt button:hover{color:var(--fg)}.srt button[aria-pressed=true]{background:var(--card);color:var(--fg)}.srt button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
@media (max-width:899px){.srt button{height:40px}}
"""
# 设置在每一页都能开，列表脚本只在会话页有：别的页点了只记下来，开着的会话页听到变化自己跟上
PANEL_JS = """<script>(function(){var K="tower.sessionSort";function mark(){var v="";try{v=localStorage.getItem(K)||""}catch(e){}
document.querySelectorAll(".srt [data-autosort]").forEach(function(b){b.setAttribute("aria-pressed",String((b.dataset.autosort==="auto")===(v==="auto")))})}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest(".srt [data-autosort]");if(b)try{localStorage.setItem(K,b.dataset.autosort)}catch(e){}
if(b||e.target.closest&&e.target.closest("#tnSet"))mark()},true);window.addEventListener("storage",function(e){if(e.key===K)mark()});mark()})()</script>"""


CSS = """.auto-sort>h3:not(.asg){display:none!important}.side h3.asg{display:flex;align-items:baseline;gap:6px}.side h3.asg small{font-size:11.5px;color:var(--faint);font-weight:400}
.side h3.asec{margin:10px 10px 4px;padding:0;font-size:12px;font-weight:600;color:var(--mute);letter-spacing:.04em}.side h3.asec[data-sec="rest"]{margin-top:14px;padding-top:10px;border-top:1px solid var(--line)}.side h3.asec small{font-weight:400}.auto-sort .pin-grip{display:none!important}.auto-sort .pr.pinned>a:first-child{cursor:pointer}"""

JS = r"""
var AUTO_KEY="tower.sessionSort",AUTO_STABLE=2000,AUTO_BUCKET=30,AUTO_META=["data-rank","data-mt","data-fold"];
var autoOn=false,autoRaw=null,autoCur=null,autoMap=null,autoHeads=null,autoOth=null,autoEff={},autoTimer=null,autoDue=0,autoPend=false,autoPendDue=null,autoDownAt=0,autoQuiet=0,autoDeferred=false;
try{autoOn=localStorage.getItem(AUTO_KEY)==="auto"}catch(e){}
/* 按住：不设超时强拆，靠松开/取消/失焦等事件解锁；滚动与松开后的一小段静默期只暂停重排，不挡刷新 */
function autoHeld(now){return autoDownAt>0||now<autoQuiet}
function autoUnlock(){if(autoDownAt){autoDownAt=0;autoQuiet=Date.now()+300;autoKick()}}
function autoMouseCheck(e){if(autoDownAt&&e.pointerType==="mouse"&&e.buttons===0)autoUnlock()}
/* 纯函数：行上的紧急标签（i.ut.urgent）与蓝点未读（a.unread）；当前选中的行 class 是 sel，不会被当成未读 */
function autoMarks(r){return{urg:!!r.querySelector("i.ut.urgent"),unr:!!r.querySelector("a.unread"),sel:!!(r.querySelector("a.sel")||r.querySelector(".subw.subsel"))}}
/* 纯函数：items=[{id,rank,mt,pin,urg,unr}]（DOM 顺序）；eff 记每行已采纳的 (档位,紧急,未读,活动桶)，新值稳定 AUTO_STABLE 毫秒才采纳；hold 时不采纳。
返回 order、pend（还有待采纳）、due（最近一个待采纳值到点的时刻，没有则 null；给单次唤醒用） */
function autoPlan(items,eff,now,hold){var pend=false,due=null,seen={};
items.forEach(function(it){seen[it.id]=1;var b=Math.floor((it.mt||0)/AUTO_BUCKET),u=it.urg?1:0,n=it.unr?1:0,e=eff[it.id];
if(!e){eff[it.id]={r:it.rank,b:b,u:u,n:n,pr:null,pb:null,pu:null,pn:null,at:0,pos:null};return}
if(e.n===1&&n===0&&it.sel)n=1;  /* 刚点开的未读：选中期间保持未读档位原位，切走后再按正常稳定期归位 */
if(!hold&&it.sel&&(it.rank===1||it.rank===2)&&e.r!==it.rank){e.r=it.rank;e.b=b;e.u=u;e.n=n;e.pr=null;e.pb=null;e.pu=null;e.pn=null;return}  /* 正在看的会话变后台/运行中：立刻归位不等 2 秒防跳 */
if(it.rank===e.r&&b===e.b&&u===e.u&&n===e.n){e.pr=null;e.pb=null;e.pu=null;e.pn=null;return}
if(e.pr!==it.rank||e.pb!==b||e.pu!==u||e.pn!==n){e.pr=it.rank;e.pb=b;e.pu=u;e.pn=n;e.at=now}
if(!hold&&now-e.at>=AUTO_STABLE){e.r=it.rank;e.b=b;e.u=u;e.n=n;e.pr=null;e.pb=null;e.pu=null;e.pn=null}else{pend=true;if(due==null||e.at+AUTO_STABLE<due)due=e.at+AUTO_STABLE}});
Object.keys(eff).forEach(function(k){if(!seen[k])delete eff[k]});
var rows=items.map(function(it,i){return{id:it.id,i:i,e:eff[it.id],p:it.pin?1:0}});  /* 置顶是用户动作，立刻生效，不走 2 秒稳定 */
rows.sort(function(x,y){var a=x.e,c=y.e;return y.p-x.p||a.r-c.r||c.u-a.u||c.n-a.n||c.b-a.b||(a.pos==null?1e9+x.i:a.pos)-(c.pos==null?1e9+y.i:c.pos)});
rows.forEach(function(r,n){r.e.pos=n});
return{order:rows.map(function(r){return r.id}),pend:pend,due:due}}
/* 纯函数：下次唤醒的绝对时刻（毫秒）。按住不排（松开事件会唤醒）；没有待办也不排；否则取「到点」「静默期结束」「现在」中最晚的；-1 = 不排 */
function autoWake(due,pend,now,downAt,quiet){if(downAt>0||(!pend&&due==null))return -1;return Math.max(due==null?now:due,quiet,now)}
/* 纯函数：blocks 已按计划排好（置顶 > 未置顶，区内按档位等）-> 展示段。有置顶时先「置顶」整区、后「未置顶」整区，各加一个分区标题；
没有置顶就不加标题，所有行直接平铺，不折叠、不输出档位标题 */
function autoLayout(blocks){var out=[],multi=blocks.some(function(b){return b.pin});
[true,false].forEach(function(isPin){var group=blocks.filter(function(b){return !!b.pin===isPin});
if(!group.length)return;if(multi)out.push({kind:"sec",sec:isPin?"pin":"rest",name:isPin?"置顶":"未置顶",blocks:group});
group.forEach(function(b){out.push({kind:"row",block:b})})});
return out}
/* 纯函数：seq[i] = 第 i 个目标节点现在在父节点里的位置（不在则 -1）；返回哪些节点不用动（最长递增子序列），其余才移动/插入 */
function autoKeep(seq){var n=seq.length,keep=[],tails=[],prev=[],i,lo,hi,mid,k;
for(i=0;i<n;i++){keep[i]=false;prev[i]=-1;if(seq[i]<0)continue;lo=0;hi=tails.length;
while(lo<hi){mid=(lo+hi)>>1;if(seq[tails[mid]]<seq[i])lo=mid+1;else hi=mid}
prev[i]=lo?tails[lo-1]:-1;tails[lo]=i}
k=tails.length?tails[tails.length-1]:-1;while(k>=0){keep[k]=true;k=prev[k]}
return keep}
/* 把 p 的子节点整理成 nodes（完整的目标顺序）：多余的删，其余只移最少的几个；返回动了几次 DOM */
function autoSync(p,nodes){var cur=[].slice.call(p.childNodes),pos=new Map(),want=new Set(nodes),ops=0,i,ref=null;
cur.forEach(function(n,j){pos.set(n,j)});
cur.forEach(function(n){if(!want.has(n)){p.removeChild(n);ops++}});
var keep=autoKeep(nodes.map(function(n){return pos.has(n)?pos.get(n):-1}));
for(i=nodes.length-1;i>=0;i--){if(!keep[i]){p.insertBefore(nodes[i],ref);ops++}ref=nodes[i]}
return ops}
function autoSame(p,nodes){var c=p.childNodes,i;if(c.length!==nodes.length)return false;for(i=0;i<nodes.length;i++)if(c[i]!==nodes[i])return false;return true}
function autoSec(g){var h=document.createElement("h3");h.className="asg asec";h.dataset.sec=g.sec;h.innerHTML=g.name+" <small data-asn>"+g.blocks.length+"</small>";return h}
/* 解析一份服务端 HTML（同一份只解析一次）：行（去掉三项排序元数据后取指纹，元数据另存）、父子块、其余节点（页签/旧影子/停放…）按原位置分前后两段 */
function autoParse(raw){var t=document.createElement("template"),box,tops,rows,isRow,blocks=[],first=-1,before=[],after=[];t.innerHTML=raw;box=t.content;
tops=[].slice.call(box.childNodes);
rows=[].slice.call(box.querySelectorAll(".pr[data-rank]")).filter(function(r){return !r.closest("details.stale,details.sleepfold")});isRow=new Set(rows);
if(rows.length)tops.some(function(c,i){if(c.nodeType===1&&c.matches(".pr,details.idlefold:not(.sleepfold)")){first=i;return true}return false});
tops.forEach(function(c,i){if(rows.length&&(isRow.has(c)||(c.nodeType===1&&c.matches("details.idlefold:not(.sleepfold)"))))return;  /* 手动态的行与空闲折叠由自动布局重建；休眠折叠原样保留在底部 */
(first<0||i<first?before:after).push({el:c,sig:c.nodeType===1?c.outerHTML:"#"+c.nodeType+c.data})});
rows.forEach(function(r,i){var a=r.querySelector("a[data-pid]"),m=AUTO_META.map(function(k){return r.getAttribute(k)}),l=blocks[blocks.length-1],
uw=a&&a.querySelector(".uw"),
info={el:r,id:a?a.dataset.pid:"~"+i,rank:+r.dataset.rank||0,mt:+r.dataset.mt||0,m:m,
rowSel:!!(a&&a.classList.contains("sel")),sel:!!(a&&(a.classList.contains("sel")||r.querySelector(".subw.subsel"))),unr:!!(a&&a.classList.contains("unread")),uw:uw?uw.outerHTML:""};
AUTO_META.forEach(function(k){r.removeAttribute(k)});
var fp=r.cloneNode(true),fa=fp.querySelector("a[data-pid]");  /* 行指纹剥离选中/未读这类会原地切换的标记，只比较结构 */
if(fa){fa.classList.remove("sel","unread");if(!fa.classList.length)fa.removeAttribute("class");var fu=fa.querySelector(".uw");if(fu)fu.remove()}
Array.prototype.forEach.call(fp.querySelectorAll(".subw"),function(w){w.classList.remove("subsel");w.removeAttribute("aria-current");if(!w.classList.length)w.removeAttribute("class")});
info.sig=fp.outerHTML;
if(r.classList.contains("sub")&&l)l.rows.push(info);else blocks.push({rows:[info]})});
var items=blocks.map(function(b){var i=b.rows[0],r=i.el,mk=autoMarks(r);b.id=i.id;b.hub=r.dataset.hub||"work";
b.pin=r.classList.contains("pinned");
return{id:b.id,rank:i.rank,mt:i.mt,pin:b.pin,urg:mk.urg,unr:mk.unr,sel:mk.sel}});
return{raw:raw,before:before,after:after,blocks:blocks,items:items}}
function autoAnchor(){var sc=sl.closest(".side")||sl,top=sc.getBoundingClientRect().top,as=sl.querySelectorAll("a[data-pid]");
if(sc.scrollTop<=0)return null;  // 在顶部不补偿，否则一刷新就把页签滚走
for(var i=0;i<as.length;i++){var r=as[i].getBoundingClientRect();if(r.height&&r.bottom>top+1)return{pid:as[i].dataset.pid,off:r.top-top,sc:sc,top:top}}return null}
function autoRestore(k){if(!k)return;var as=sl.querySelectorAll("a[data-pid]");
for(var i=0;i<as.length;i++)if(as[i].dataset.pid===k.pid){var r=as[i].getBoundingClientRect();if(!r.height)return;  // 锚点进了折叠、看不见，也不补偿
k.sc.scrollTop+=r.top-k.top-k.off;return}}
/* 唯一的定时器：只在「最近一个待采纳值到点」（或静默期结束）时醒一次；按住时不排，松开事件来唤醒 */
function autoStop(){if(autoTimer!=null){clearTimeout(autoTimer);autoTimer=null}autoDue=0}
function autoFire(){autoTimer=null;autoDue=0;if(autoOn&&autoRaw!=null)autoRender()}
function autoArm(){var now=Date.now(),at=autoWake(autoPendDue,autoPend,now,autoDownAt,autoQuiet);
if(at<0){autoStop();return}if(autoTimer!=null&&autoDue===at)return;autoStop();autoDue=at;autoTimer=setTimeout(autoFire,Math.max(0,at-now))}
function autoKick(){if(autoOn&&autoRaw!=null&&(autoDeferred||autoPend))autoArm()}
/* 一次重算：同一份 HTML 只解析一次；按住时只记「何时变的」、不落到页面，松开后补上 */
function autoRender(){if(!sl||autoRaw==null)return;var now=Date.now();
if(!autoCur||autoCur.raw!==autoRaw)autoCur=autoParse(autoRaw);
var plan=autoPlan(autoCur.items,autoEff,now,autoHeld(now));
if(autoDownAt)autoDeferred=true;else{autoDeferred=false;autoCommit(plan)}
autoPend=plan.pend||autoDeferred;autoPendDue=plan.due;autoArm()}
/* 把计划落到左栏：能复用的行（指纹没变）一律沿用原 DOM，只移动必要的行；分区标题、其余节点同样按 key/指纹复用 */
function autoCommit(plan){var cur=autoCur,by={},rows=new Map(),heads=new Map(),pool=new Map(),used=[],nodes=[],dirty,k=null;
cur.blocks.forEach(function(b){by[b.id]=b});
(autoOth||[]).forEach(function(o){(pool.get(o.sig)||pool.set(o.sig,[]).get(o.sig)).push(o.el)});
function other(o){var p=pool.get(o.sig),el=p&&p.length?p.shift():o.el;o.el=el;used.push({el:el,sig:o.sig});nodes.push(el)}  /* 回写 o.el：复用旧节点后不再引用离屏副本，免得连带整棵解析树 */
/* 选中以页面当前高亮为准：刚点开另一个会话时，手上这份 HTML 可能还是切换前的，照它写会闪回旧会话 */
var la=sl.querySelector("a.sel[data-pid]"),live=la?la.dataset.pid:null;
if(live!==null&&!cur.blocks.some(function(b){return b.rows.some(function(i){return i.id===live})}))live=null;
function rowEl(info,into){var p=autoMap&&autoMap.get(info.id),reuse=!!(p&&p.sig===info.sig),el=reuse?p.el:info.el;info.el=el;  /* 同上：回写，离屏副本可回收 */
AUTO_META.forEach(function(a,i){if(info.m[i]!==null&&el.getAttribute(a)!==info.m[i])el.setAttribute(a,info.m[i])});
var sel=live!==null?info.id===live:info.rowSel,unr=info.unr&&!sel,uw=sel?"":info.uw;
if(reuse||live!==null){var a=el.querySelector("a[data-pid]");if(a){if(a.classList.contains("sel")!==sel)a.classList.toggle("sel",sel);
if(a.classList.contains("unread")!==unr)a.classList.toggle("unread",unr);
var u=a.querySelector(".uw");if(!uw){if(u)u.remove()}else if(!u){var t=document.createElement("template");t.innerHTML=uw;var nu=t.content.firstChild,pa=a.querySelector(".row-end")||a.querySelector(".tx");if(pa&&pa.parentNode===a&&pa.nextSibling)a.insertBefore(nu,pa.nextSibling);else a.appendChild(nu)}}}
rows.set(info.id,{el:el,sig:info.sig});into.push(el)}
function head(key,g){var h=autoHeads&&autoHeads.get(key)||autoSec(g);heads.set(key,h);nodes.push(h)}
var lay=autoLayout(plan.order.map(function(id){return by[id]}));
cur.before.forEach(other);
lay.forEach(function(g){if(g.kind==="sec")head("sec:"+g.sec,g);
else g.block.rows.forEach(function(i){rowEl(i,nodes)})});
cur.after.forEach(other);
dirty=!autoSame(sl,nodes);
if(dirty&&autoMap)k=autoAnchor();  /* 首次整建不补偿；没变化不读布局 */
if(dirty)autoSync(sl,nodes);
autoMap=rows;autoHeads=heads;autoOth=used;
if(dirty){filt();autoRestore(k)}if(live===null)mark()}
/* 左栏换 HTML 的唯一入口：手动模式原样赋值；自动模式同一份内容直接忽略，否则解析并重算 */
function sideSet(h){if(!autoOn){autoRaw=h;sl.innerHTML=h;filt();return}
if(h===autoRaw&&autoCur)return;autoRaw=h;autoRender()}
function autoPaint(){document.querySelectorAll("[data-autosort]").forEach(function(b){b.setAttribute("aria-pressed",String((b.dataset.autosort==="auto")===autoOn))});
if(sl)sl.classList.toggle("auto-sort",autoOn)}
/* 切换：先停计时、清掉所有缓存与引用；关掉时把最新一份服务端 HTML 原样放回 */
function autoSet(on){if(on===autoOn)return;autoOn=on;try{localStorage.setItem(AUTO_KEY,on?"auto":"manual")}catch(e){}
autoPaint();autoStop();autoEff={};autoCur=null;autoMap=null;autoHeads=null;autoOth=null;autoPend=false;autoPendDue=null;autoDeferred=false;if(!sl)return;
if(on)autoRender();else if(autoRaw!=null){sl.innerHTML=autoRaw;filt();mark()}}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-autosort]");if(b){e.preventDefault();autoSet(b.dataset.autosort==="auto")}});
window.addEventListener("storage",function(e){if(e.key===AUTO_KEY)autoSet(e.newValue==="auto")});
if(sl){autoRaw=sl.innerHTML;
sl.addEventListener("pointerdown",function(){autoDownAt=Date.now()},true);
(sl.closest(".side")||sl).addEventListener("scroll",function(){autoQuiet=Date.now()+600},{passive:true});
["pointerup","pointercancel","lostpointercapture","touchend","touchcancel","mouseup","dragend","contextmenu"].forEach(function(ev){document.addEventListener(ev,autoUnlock,true)});
document.addEventListener("pointermove",autoMouseCheck,true);
window.addEventListener("blur",autoUnlock);window.addEventListener("pagehide",autoUnlock);
document.addEventListener("visibilitychange",function(){if(document.hidden)autoUnlock()});
autoPaint();if(autoOn)autoRender()}
"""
