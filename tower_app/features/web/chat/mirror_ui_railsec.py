"""mirror_ui_railsec.py — 会话页右栏分区壳（Kettu Session Board 同款）：产物 / 任务 / 改动三区同屏上下堆叠；插件给了「手下的会话」就多一区，排最前。
每区一根紧凑标题栏：折叠三角 + 标题 + 右侧摘要（产物「N 份」带未读点、任务「完成/总数」、改动「N 个文件」）。
单击标题栏独立折叠/展开；改动区默认收成一行（分支、文件数、增减行数），点开才查文件，只对当前会话有效、不存；按住标题栏上下拖动（超过 5px）即可自由换序，拖动中画插入线、右栏暂停重画，松手即按新顺序重排；
键盘：标题栏上按 Enter/空格 折叠、按 ↑/↓ 换序。顺序与折叠态存 localStorage（键 tower-rail-sections-v1：{order,collapsed}），刷新、切会话都保持。
没内容的分区不画；三区全空 secHtml() 返回空串，右栏照旧藏着。
RAILSEC_CSS / RAILSEC_JS 并进 mirror_sessions_ui（共用 $ / esc / rail / GOALH / ARTS / tgRailHtml）；rail() 在 mirror_ui_diff。"""

RAILSEC_CSS = """@media (min-width:1100px) and (orientation:landscape){
/* 右栏是纵向 flex：可选的 Codex 页签条 + 产物/任务/改动三个分区（.rsec）；Codex 内容 .rcx 占满并自己滚动 */
.rail,.rail[hidden]{display:flex;flex-direction:column;overflow:hidden}.rail>.rtab{flex:none}
.rail>.rhalf{min-height:120px;overflow-y:auto;overscroll-behavior:contain}.rail>.rcx{flex:1 1 0}
.rail>.rsec[data-sec=goals]:not(.off){flex:1 1 0;min-height:160px}
.rail>.rsec[data-sec=goals]:not(.off)>.rsec-b{display:flex;flex-direction:column}
.rail>.rsec[data-sec=goals]:not(.off)>.rsec-b>.gc{flex:1 1 auto;display:flex;flex-direction:column}
.rail>.rsec[data-sec=goals]:not(.off)>.rsec-b>.gc>.rv{margin-top:auto}
.rail>.rsec:last-child{margin-bottom:0}}
.rsec{flex:0 1 auto;min-height:0;display:flex;flex-direction:column;margin-bottom:8px;border:1px solid var(--line);border-radius:12px;background:var(--card);position:relative}
.rsec.off{flex:none}.rsec[data-sec=git]:not(.off){flex:1 1 0;min-height:160px}
.rsec-h{flex:none;display:flex;align-items:center;gap:4px;min-height:34px;padding:0 10px;border-radius:12px;cursor:pointer;user-select:none;touch-action:none;font-size:13px}
.rsec-h:hover{background:var(--sunk)}.rsec-h:focus-visible{outline:2px solid var(--you);outline-offset:-2px}
.rsec:not(.off)>.rsec-h{border-bottom-left-radius:0;border-bottom-right-radius:0;border-bottom:1px solid var(--line)}
.rsec-c{flex:none;display:inline-flex;align-items:center;justify-content:center;width:10px;color:var(--mute);font-style:normal;font-size:10px;line-height:1}
.rsec-h b{flex:1;min-width:0;font-weight:600}
.rsec-s{flex:none;display:inline-flex;align-items:center;gap:5px;color:var(--mute);font-size:12px}
.rsec[data-sec=git] .rsec-h b{flex:none}.rsec[data-sec=git] .rsec-s{flex:1 1 0;min-width:0;justify-content:flex-end;white-space:nowrap}
.rsec-s .art-dot{width:7px;height:7px;background:var(--wait)}
.rsec-b{flex:1 1 auto;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding:6px}
.rsec-b .rc{margin:0;padding:0;border:0;background:none}.rsec-b .gc>h4{display:none}
.rsec-cr{margin-bottom:8px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.rsec-crh{display:flex;align-items:center;gap:5px;padding:2px 4px 4px;font-size:11.5px;font-weight:600;color:var(--mute)}
.rsec-crh svg{width:13px;height:13px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;color:var(--oth);flex:none}
.rsec-crl{display:flex;flex-direction:column;gap:3px}
.rsec-cri{display:flex;align-items:center;gap:6px;min-height:26px;padding:2px 4px;font-size:12.5px}
.rsec-crt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--fg)}
.rsec-crs{flex:none;padding:1px 6px;border-radius:6px;background:color-mix(in srgb,var(--oth) 14%,transparent);color:var(--oth);font-size:11px;font-weight:600;white-space:nowrap}
.rsec:has(.tg-wtp){z-index:30}.rsec:has(.tg-wtp) .rsec-b{overflow:visible}
.rsec.dragging{opacity:.5}.rsec.drop-a{box-shadow:0 -3px 0 0 var(--you)}.rsec.drop-b{box-shadow:0 3px 0 0 var(--you)}
body.rsec-drag{user-select:none;cursor:grabbing}
@media (prefers-reduced-motion:no-preference){.rsec-c{transition:transform .12s}}"""

RAILSEC_JS = r"""
var SECGIT=null;  // 改动区默认收成一行，只对点开的那个会话展开：换会话又是一行，切换不用等 Git
var SEC_KEY="tower-rail-sections-v1",SEC_DEF=["kids","arts","goals","git"],SEC_TT={kids:"手下的会话",arts:"产物",goals:"任务",git:"改动"},SECD=null,SECP=null,SECSKIP=false,SEC=secLoad(),SECCRONS=[],
SEC_CLK='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 1.5M5 3 2 6m20 0-3-3"/></svg>';  // SECP：按下待判是否拖；SECD：已进入拖动（此时 rail() 不重画）
function secLoad(){var s={order:SEC_DEF.slice(),collapsed:{}};try{var o=JSON.parse(localStorage.getItem(SEC_KEY)||"{}")||{};
if(Array.isArray(o.order)){var ord=o.order.filter(function(k,i){return SEC_DEF.indexOf(k)>=0&&o.order.indexOf(k)===i});SEC_DEF.forEach(function(k){if(ord.indexOf(k)<0){if(k==="kids")ord.unshift(k);else ord.push(k)}});s.order=ord}
if(o.collapsed&&typeof o.collapsed==="object")SEC_DEF.forEach(function(k){s.collapsed[k]=!!o.collapsed[k]})}catch(e){}
SEC_DEF.forEach(function(k){if(s.collapsed[k]===undefined)s.collapsed[k]=false});
Object.defineProperty(s.collapsed,"git",{enumerable:true,get:function(){return SECGIT!==P},set:function(v){SECGIT=v?null:P}});return s}
function secSave(){try{localStorage.setItem(SEC_KEY,JSON.stringify(SEC))}catch(e){}}
function secGitN(){return RAIL_EXT.railCount?RAIL_EXT.railCount():0}
function secCronHtml(){if(!SECCRONS.length)return"";
var rows=SECCRONS.map(function(x){return '<div class="rsec-cri"><span class="rsec-crt">'+esc(x.title||"定时任务")+'</span><span class="rsec-crs">'+esc(x.schedule||x.cron||"")+"</span></div>"}).join("");
return '<div class="rsec-cr"><div class="rsec-crh">'+SEC_CLK+'<span>定时任务</span></div><div class="rsec-crl">'+rows+"</div></div>"}
function secSum(k){if(k==="kids")return RAIL_EXT.kidsSum?RAIL_EXT.kidsSum():"";
if(k==="arts"){var n=ARTS.length,u=artUnread();return n+" 份"+(u?'<i class="art-dot" title="'+u+' 份没读"></i>':"")}
if(k==="goals"){var gh=typeof GOALH==="string"?GOALH:"",m=gh.match(/完成\s*(\d+)\s*\/\s*(\d+)/),c=gh.match(/<li\b/g),
base=m?m[1]+"/"+m[2]:c?c.length+" 项":"",cn=SECCRONS.length;
return [base,cn?cn+" 定时":""].filter(Boolean).join(" · ")}
var gs=RAIL_EXT.railSum?RAIL_EXT.railSum():"";if(gs)return gs;var g=secGitN();return g?g+" 个文件":""}
function secBodies(){var cr=secCronHtml(),g=typeof GOALH==="string"?GOALH:"";return{kids:RAIL_EXT.kidsHtml?RAIL_EXT.kidsHtml():"",arts:ARTS.length?artsHtml():"",goals:cr||g?(cr+g):"",git:RAIL_EXT.railHtml?RAIL_EXT.railHtml()||"":""}}
function secOne(k,b,multi){var off=!!SEC.collapsed[k],t=SEC_TT[k];
return '<section class="rsec'+(off?" off":"")+'" data-sec="'+k+'"><div class="rsec-h" role="button" tabindex="0" aria-expanded="'+(off?"false":"true")+'" data-sfold="'+k+'"'+(multi?' data-sdrag="1"':"")+'>'
+'<i class="rsec-c">'+(off?"▸":"▾")+"</i><b>"+t+'</b><span class="rsec-s">'+secSum(k)+"</span></div>"+(off?"":'<div class="rsec-b">'+b+"</div>")+"</section>"}
function secVisible(b){return SEC.order.filter(function(k){return !!b[k]})}
function secHtml(){var b=secBodies(),v=secVisible(b);return v.map(function(k){return secOne(k,b[k],v.length>1)}).join("")}
function secToggle(k){if(SEC_DEF.indexOf(k)<0)return;SEC.collapsed[k]=!SEC.collapsed[k];secSave();rail();if(k==="git"&&!SEC.collapsed.git&&RAIL_EXT.wake)RAIL_EXT.wake()}
function secReorder(k,to,after){if(k===to||SEC.order.indexOf(k)<0||SEC.order.indexOf(to)<0)return false;var o=SEC.order.filter(function(x){return x!==k});
o.splice(o.indexOf(to)+(after?1:0),0,k);var same=o.join()===SEC.order.join();SEC.order=o;if(!same)secSave();return !same}
function secMove(k,dir){var v=secVisible(secBodies()),i=v.indexOf(k),j=i+dir;if(i<0||j<0||j>=v.length)return false;secReorder(k,v[j],dir>0);rail();return true}
function secFocus(k){var h=document.querySelector&&document.querySelector('.rsec[data-sec="'+k+'"] .rsec-h');if(h&&h.focus)h.focus()}
function secMarks(t,a){var r=$("rail");if(!r||!r.querySelectorAll)return;Array.prototype.forEach.call(r.querySelectorAll(".rsec"),function(s){s.classList.remove("drop-a","drop-b","dragging");if(SECD&&s.dataset.sec===SECD.k)s.classList.add("dragging");if(t&&s.dataset.sec===t)s.classList.add(a?"drop-b":"drop-a")})}
function secOver(y){var r=$("rail"),t=null,a=false;
var list=Array.prototype.filter.call(r.querySelectorAll(".rsec"),function(s){return s.dataset.sec!==SECD.k});
for(var i=0;i<list.length;i++){var bb=list[i].getBoundingClientRect();if(y<bb.top+bb.height/2){t=list[i];a=false;break}t=list[i];a=true}
SECD.t=t?t.dataset.sec:null;SECD.a=a;secMarks(SECD.t,a)}
function secDrop(ok){SECP=null;var d=SECD;if(!d)return;SECD=null;SECSKIP=true;document.body.classList.remove("rsec-drag");secMarks(null,false);if(ok&&d.t)secReorder(d.k,d.t,d.a);rail();secFocus(d.k)}
document.addEventListener("pointerdown",function(e){var h=e.target.closest&&e.target.closest(".rsec-h[data-sdrag]");if(!h||e.button>0)return;var s=h.closest(".rsec");if(!s)return;
SECP={k:s.dataset.sec,y:e.clientY||0};SECSKIP=false});
document.addEventListener("pointermove",function(e){var y=e.clientY||0;if(!SECD&&SECP&&Math.abs(y-SECP.y)>5){SECD={k:SECP.k,t:null,a:false};document.body.classList.add("rsec-drag")}if(SECD)secOver(y)});
document.addEventListener("pointerup",function(){secDrop(true)});
document.addEventListener("pointercancel",function(){secDrop(false)});
document.addEventListener("click",function(e){var t=e.target;if(!t||!t.closest)return;var h=t.closest(".rsec-h");if(!h||!h.dataset.sfold)return;if(SECSKIP){SECSKIP=false;return}secToggle(h.dataset.sfold)});
document.addEventListener("keydown",function(e){var t=e.target;if(!t||!t.closest)return;var h=t.closest(".rsec-h");if(!h||t!==h)return;
if(h.dataset.sdrag&&(e.key==="ArrowUp"||e.key==="ArrowDown")){e.preventDefault();var k=h.dataset.sfold;if(secMove(k,e.key==="ArrowUp"?-1:1))secFocus(k)}
else if(e.key==="Enter"||e.key===" "){e.preventDefault();secToggle(h.dataset.sfold)}});
mounts.push(function(){var s=$("cronsrc"),a=[];try{a=JSON.parse(s&&s.dataset&&s.dataset.crons||"[]")}catch(er){}SECCRONS=Array.isArray(a)?a:[]});
hooks.push(function(d){if(d.crons===undefined)return;SECCRONS=Array.isArray(d.crons)?d.crons:[];rail()});
mounts.push(function(){if(SECGIT!==P)SECGIT=null});
window.tnRailSections={state:function(){return JSON.parse(JSON.stringify(SEC))},toggle:secToggle,move:secMove,reorder:function(k,to,after){var ok=secReorder(k,to,after);if(ok)rail();return ok}};
"""
