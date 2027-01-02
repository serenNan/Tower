"""mirror_ui_fold.py — 会话页电脑宽屏的两栏折叠：聊天区标题栏最左一个按钮折左栏（会话列表），最右一个折右栏（任务和改动 / 资料）；折起后中间聊天区占满，
按钮还在，再点展开。状态存 localStorage（读写都 try/catch），刷新保持。只在宽屏出现（左 >=900px 横向、右 >=1100px 横向），右栏没内容时右按钮隐藏，手机不显示。"""

from tower_app.features.web.chat import mirror_left_resize

_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M%s 4v16"/></svg>'
LEFT_ICON = _SVG % 9
FOLD_BTN_L = '<button type="button" class="pill ico foldbtn" id="fdl" data-f="nofl" aria-label="折叠会话列表" title="折叠会话列表">' + LEFT_ICON + "</button>"
FOLD_BTN_R = '<button type="button" class="pill ico foldbtn" id="fdr" data-f="nofr" aria-label="折叠任务和资料栏" title="折叠任务和资料栏">' + _SVG % 15 + "</button>"

FOLD_CSS = """.foldbtn{display:none}.foldbtn svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.foldbtn.off svg rect{fill:var(--sunk)}
/* 电脑上语音小球钉在顶栏正中：--orb-cut 是标题栏到它左边还有多宽，标题再长也不伸到它底下 */
@media(min-width:900px){.head>.hl{max-width:var(--orb-cut,none);margin-right:auto}}
.head .hl{overflow:hidden;container-type:inline-size}@container (max-width:300px){.hl .meta{display:none}}.head .hl .nm{flex:0 1 auto;min-width:8em}.head .hl .meta{flex:0 100 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}  /* 标题栏挤时标题区窄于 300px 就整个藏起「在跑 · 时间」副字（不露半个字），会话名保持完整 */
@media (min-width:900px) and (orientation:landscape){#fdl{display:inline-flex;margin-right:6px}.wrap{position:relative;overflow:clip}.wrap,.tn{--left-size:clamp(160px,var(--preferred-left,calc(var(--fz) * 19)),min(520px,48vw))}
body:not(.emb) .wrap>.side{width:var(--left-size);transition:margin-left .2s cubic-bezier(.2,.8,.2,1),visibility 0s}
body.nofl:not(.emb) .wrap>.side{margin-left:calc(-1 * var(--left-size));visibility:hidden;transition:margin-left .2s cubic-bezier(.2,.8,.2,1),visibility 0s .2s}
body.nofl .left-resize{display:none}}
@media (min-width:1100px) and (orientation:landscape){#fdr{display:inline-flex}#fdr[hidden]{display:none}
body.nofr .main>.rrz{display:none}body.nofr .main.railon{padding-right:0}body.nofr .main.railon .rail{transform:translateX(100%);visibility:hidden}body.nofr .main.railon .sht{right:0}body.nofr .main.railon .latest{left:50%}}"""

FOLD_CSS += mirror_left_resize.CSS + "@media(prefers-reduced-motion:reduce){body .wrap>.side{transition:none!important}}"

FOLD_JS = """
// 两栏折叠：body 上的 nofl / nofr 类驱动样式；按会话 P 存 localStorage（未动过默认都显示；隐私模式等读写会抛，吞掉照常用）。按钮在会话标题栏里，切会话会重建，所以事件走委托、每次 mount 重画
var railUnfold,railFolded;
(function(){var K={nofl:"l",nofr:"r"},KS="tower-fold-sessions",MAX=200,MEM={},MEMONLY=false,NM={nofl:"会话列表",nofr:"任务和资料栏"},RO2=null;
function sMap(){if(MEMONLY)return MEM;var m=null;try{m=JSON.parse(localStorage.getItem(KS)||"null")}catch(e){MEMONLY=true;return MEM}
if(!m||typeof m!=="object"||Array.isArray(m))return{};return m}
function sSave(m){var ks=Object.keys(m);if(ks.length>MAX){ks.sort(function(a,b){return ((m[a]&&m[a].t)||0)-((m[b]&&m[b].t)||0)});for(var i=0;i<ks.length-MAX;i++)delete m[ks[i]]}
MEM=m;if(MEMONLY)return;try{localStorage.setItem(KS,JSON.stringify(m))}catch(e){MEMONLY=true}}
function get(k){if(!P)return false;var m=sMap(),s=m[P];return !!(s&&typeof s==="object"&&s[K[k]]===1)}
function put(k,v){if(!P)return;var m=sMap(),cur=m[P]&&typeof m[P]==="object"?m[P]:{};cur[K[k]]=v?1:0;cur.t=Date.now();m[P]=cur;sSave(m)}
function paint(){Object.keys(K).forEach(function(k){var b=document.querySelector('.foldbtn[data-f="'+k+'"]');if(!b)return;var on=document.body.classList.contains(k);
b.classList.toggle("off",on);b.setAttribute("aria-pressed",on?"true":"false");b.title=(on?"展开":"折叠")+NM[k];b.setAttribute("aria-label",b.title)});sync()}
function sync(){var b=$("fdr"),r=$("rail");if(b)b.hidden=!r||r.hidden}  // 右栏没内容（rail 被藏）时右按钮也藏
function apply(){var emb=document.body.classList.contains("emb");Object.keys(K).forEach(function(k){document.body.classList.toggle(k,!emb&&get(k))});paint()}
apply();
var go=0;function slide(){document.body.classList.add("rail-go");clearTimeout(go);go=setTimeout(function(){document.body.classList.remove("rail-go")},260)}  // 右栏只在手动折叠、展开时滑
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest(".foldbtn");if(!b)return;var k=b.dataset.f;if(k==="nofr")slide();var on=document.body.classList.toggle(k);put(k,on);paint();if(k==="nofr"&&!on&&RAIL_EXT.wake)RAIL_EXT.wake()});
railFolded=function(){return document.body.classList.contains("nofr")};
railUnfold=function(){if(!document.body.classList.contains("nofr"))return;slide();document.body.classList.remove("nofr");put("nofr",false);paint();if(RAIL_EXT.wake)RAIL_EXT.wake()};  // 别的入口要看右栏时先把它展开
mounts.push(function(){apply();if(RO2)RO2.disconnect();var r=$("rail");if(r&&window.MutationObserver){RO2=new MutationObserver(sync);RO2.observe(r,{attributes:true,attributeFilter:["hidden"]})}})})();"""
