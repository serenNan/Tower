"""mirror_ui_jump.py — 会话页按提问跳转，手机收成圆点菜单；⌥↑ ⌥↓ 快捷键，目录列出本页已载入的用户消息（前 40 字 + 时间）。
JS 并进 mirror_sessions_ui.JS 的闭包（共用 c / mounts）；click、keydown 全挂 document，长轮询新消息和换会话页都不用重挂。"""

from tower_app.features.web.home.mirror_ui_jumpmini import MINI_CSS, MINI_JS

JUMP_CSS = r""".chat>.b.qhi:not(#_q){content-visibility:visible}
.b.ai.qhi{border-radius:var(--r)}
.qhi{animation:qhi 1.5s ease-out}@keyframes qhi{0%,60%{box-shadow:0 0 0 2px color-mix(in srgb,var(--done) 72%,transparent),0 0 12px color-mix(in srgb,var(--done) 28%,transparent)}100%{box-shadow:0 0 0 2px transparent,0 0 12px transparent}}
.qj{position:absolute;right:10px;bottom:8px;z-index:6;display:flex;gap:6px}
.qj button{min-width:34px;height:32px;padding:0 10px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--mute);font:inherit;font-size:var(--fz-s);cursor:pointer;box-shadow:var(--sh);white-space:nowrap}
/* 对话底下留一条空带，「最新」和这组按钮都落在带里，不盖正文；打字时、要批准时不留；宽屏换成刻度条后只在「最新」露面时留（见下）。
   这几个状态由脚本挂类名（appr-on 要批准、qj-in 按钮在、lat-on「最新」露着、qtop-on 顶上那排展开）：写成 :has() 的话，每次切会话浏览器都要把整页样式重算好几遍。
   类名写两遍是为了和原来的优先级一样 */
body:not(.kb) .main:not(.appr-on.appr-on) .cw.qj-in{padding-bottom:48px}body:not(.kb) .cw.qj-in:not(.lw)>.chat{padding-bottom:8px}
.cw>.latest{bottom:4px}
/* 整组按钮在场时「最新」靠左，两边都放得下；栏太窄（.tight）或打字时没有空带，照旧上移一排 */
@media (min-width:701px){html body:not(.emb) .main .cw.cw>.latest{left:__COL__;transform:none}:is(body.kb .cw,.cw.tight)>.latest{bottom:52px}}
.qnav-actions{display:contents}.qj .qnav-dot,.qj [data-q=d] .lg{display:none}
.qd{position:absolute;right:10px;bottom:52px;z-index:7;width:min(380px,calc(100% - 20px));max-height:60%;overflow-y:auto;padding:6px;border:1px solid var(--line);border-radius:12px;background:var(--bg);box-shadow:0 10px 32px rgba(0,0,0,.3)}
.qd button{display:flex;gap:10px;align-items:baseline;width:100%;padding:8px 10px;border:0;border-radius:8px;background:none;color:var(--fg);font:inherit;font-size:var(--fz-s);text-align:left;cursor:pointer}
.qd button:hover{background:var(--sel)}.qd small{flex:none;font-size:var(--fz-xs);color:var(--faint)}.qd span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.qd .no{padding:10px;color:var(--mute);font-size:var(--fz-s)}
.qd button.cur{background:var(--sel);font-weight:600}.qd button.cur small{color:var(--mute)}
/* 窄屏目录复用同一条左边线：语义给颜色，选中态（.sel）只加粗不改色，跟「此刻滚动到哪」的 .cur 底色区分开 */
.qd button[data-m=quote]{box-shadow:inset 2px 0 var(--wait)}
.qd button[data-m=reply]{box-shadow:inset 2px 0 var(--oth)}
.qd button.sel[data-m=quote]{box-shadow:inset 3px 0 var(--wait)}
.qd button.sel[data-m=reply]{box-shadow:inset 3px 0 var(--oth)}
.qd button.sel span{font-weight:600}
/* 进会话没手选时的一键入口：直奔最近一条本人提问，不用先翻历史；选过就收起来 */
.qj .qnav-recent{color:var(--acc)}
/* 宽屏：对话列左侧空白够（≥48px，脚本给 .cw 加 lw）就把这组胶囊按钮换成竖排刻度条——一轮一条短横线，
   多了自动压缩间距、整列不超过视口；当前那轮更长更亮；悬停出浮层（第 N / 总数 轮 + 前两行 + 附件数），点一下跳过去。
   空白不够就没有 lw，退回右下角原来那组按钮（窄屏同样）。 */
@media (min-width:1100px) and (orientation:landscape){
.cw.lw>.qrb{display:flex}
.cw.lw>.qj{display:none}
html body:not(.kb) .main:not(.appr-on.appr-on) .cw.lw.qj-in:not(.lat-on.lat-on){padding-bottom:0}html body:not(.emb) .main .cw.cw.lw>.latest{left:50%;transform:translateX(-50%)}
}
/* 间距和横线长的默认值放在 .cw 上（刻度条的父层）：写在 .qrb 自己身上会盖住继承下来的值，
   想整体换一套数值（比如换主题）只改这一行 */
.cw{--qr-gap:20px;--qr-len:13px;--qr-len-cur:19px;--qr-len-hov:33px}
.qrb{display:none;position:absolute;left:8px;top:0;bottom:0;z-index:6;flex-direction:column;align-items:center;justify-content:center;padding:12px 0;box-sizing:border-box;overflow:hidden;
gap:var(--qr-gap-fit,var(--qr-gap));
width:max(var(--qr-len),var(--qr-len-cur),var(--qr-len-hov))}  /* 容器宽度跟着最长那条（悬停）走，放大到头也装得下 */
.qrb[hidden]{display:none!important}
/* 线自己不接指针：整条竖带罩一块透明感应区（.qhit），鼠标在带里任意位置都按 y 取最近那条，
   不用把光标精准压在那根 1.5px 的横线上 */
.qrb button{flex:none;display:flex;align-items:center;justify-content:flex-start;width:100%;height:2px;padding:0;border:0;background:none;cursor:pointer;border-radius:3px;pointer-events:none}
/* 长度用 scaleX 而不是 width：只动合成层，不引起布局。--qs 由脚本按「离最近那条多远」写，
   .18s 的曲线过渡让它像 Dock 那样由短变长、由长变短地流动（不是跳变）。
   横线左对齐、从左边长出来：容器宽度就是最长那条（--qr-len-on），放大到头也正好填满不被裁掉 */
.qrb button::before{content:"";width:var(--qr-len);height:1.5px;border-radius:1px;background:color-mix(in srgb,var(--mute) 55%,transparent);
transform:scaleX(var(--qs,1));transform-origin:left;transition:transform .18s cubic-bezier(.2,.8,.2,1),background .18s}
/* 三档长度分开：普通 --qr-len，当前所在 --qr-len-cur，悬停 --qr-len-hov（悬停最长）。
   颜色也分开：当前所在用强调色 --acc，悬停在这同一个强调色上把亮度抬高一点（相对色 oklch，深色模式下 --acc 已经顶格就还是它；不支持这句的浏览器退回上面那行 --acc）。
   悬停的长由脚本写 --qs 放大，这里只定宽和色，免得和 Dock 的缩放打架。 */
.qrb button.cur::before{width:var(--qr-len-cur);height:2px;background:var(--acc)}
.qrb button.hov::before{height:2px;background:var(--acc);background:oklch(from var(--acc) min(1,calc(l + .14)) c h)}
.qrb button:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
/* 轮次语义只改原有的线本身，不加文字/图标/徽标：两种来源两种颜色，都点回本人原文——
   橙 quote=明确引用了卡里的事项再追问，蓝 reply=用〔等你〕/整句选项正式回了卡。
   橙用 --wait、蓝用 --oth（各主题里 --oth 都是蓝；--you 在亮色主题是橘，会跟橙撞色，不用它）。
   这些规则排在 .cur/.hov 之后且带属性选择器，特异性不低，悬停/当前轮/滚动都吃不掉颜色：
   当前轮仍靠 .cur 的长度和粗细认，悬停在这条语义色上提亮，两者都不改色相。语义写在 title/aria，不占版面。 */
.qrb button[data-m=quote]::before{background:var(--wait)}
.qrb button[data-m=reply]::before{background:var(--oth)}
.qrb button[data-m=quote].hov::before,.qrb button[data-m=quote].cur.hov::before{background:color-mix(in srgb,var(--wait) 72%,var(--fg))}
.qrb button[data-m=reply].hov::before,.qrb button[data-m=reply].cur.hov::before{background:color-mix(in srgb,var(--oth) 72%,var(--fg))}
.qrb button[data-m].cur::before{height:2px}
/* 感应区：就是刻度条那一竖条（宽度＝悬停最长那条，left/width 由脚本按刻度条位置写），透明，绝不压到中栏可点元素上；
   纵向从第一条上方半格到最后一条下方半格，只在刻度条出现时存在 */
.qhit{display:none;position:absolute;left:0;top:0;z-index:7;background:none;cursor:pointer}
.cw.lw>.qhit{display:block}
.qhit[hidden]{display:none!important}  /* 没有刻度条时整块撤掉，别留一块透明层压着 */
@media (prefers-reduced-motion:reduce){.qrb button::before{transition:none}}
/* 悬停浮层：跟着刻度条浮在中栏左侧，不遮住正在读的那行（pointer-events 关掉，鼠标穿过不出闪烁） */
.qrt{position:fixed;z-index:30;max-width:min(320px,44vw);padding:10px 12px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--fg);box-shadow:0 8px 24px rgba(0,0,0,.22);font-size:var(--fz-s);line-height:1.45;pointer-events:none}
.qrt[hidden]{display:none}
.qrt .qn{display:block;margin-bottom:4px;color:var(--faint);font-size:var(--fz-xs)}
.qrt .qp{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere;white-space:pre-line}
.qrt .qa{margin-top:6px;color:var(--mute);font-size:var(--fz-xs)}
.qrt .qa[hidden]{display:none}
@media (max-width:700px){
.qj{right:8px}
.main>.chat:has(~.qj){padding-right:48px}  /* 子任务页没有外层 .cw、底下不留带，按钮还靠右边让位 */
.qnav-dot{position:relative}.qnav-dot::before{content:"";position:absolute;inset:-5px}
.qj .qnav-dot{display:block;min-width:32px;width:32px;height:32px;padding:0;font-size:18px;opacity:.55;transition:opacity .18s}
.qnav-scrolling .qnav-dot{opacity:.18}.qnav-open .qnav-dot{opacity:1}
.qnav-actions{display:none;position:absolute;right:0;bottom:40px;min-width:120px;padding:6px;gap:4px;border:1px solid var(--line);border-radius:14px;background:var(--card);box-shadow:var(--sh)}
.qnav-open .qnav-actions{display:flex;flex-direction:column}.qnav-actions button{height:40px;text-align:left;box-shadow:none;border:0}
.qj [data-q=d] .lg{display:inline}
.qj .qnav-recent .lg{display:inline}
}
/* 手机右下角是语音圆钮，提问导航排在它左边 */
@media (max-width:899px){html:has(>tower-voice) .qj{right:calc(32px + var(--orb-size,44px))}html:has(>tower-voice) .main>.qj{right:8px;bottom:calc(48px + var(--orb-size,44px))}}
.main.appr-on.appr-on .qj{display:none!important}""" + MINI_CSS

JUMP_JS = r"""
var QINDEX=[],QTOTAL=0,QIDX_GEN=0;  // QTOTAL：整个会话一共问过几次；目录只列最近 20 问
function qms(){return c?[].slice.call(c.querySelectorAll(".b.me")):[]}
/* 一轮 = 一条本人提问。统一成 {id,text,t,shots,mark,el}：页里有元素就用元素，没载入就用全量索引补位；
   两边都有的按 id 合并，顺序按真实时间（索引只盖最近 20 轮，索引外的按它在 DOM 里的位置归位）。
   mark=这一问有据地回了在等你卡（后端只算最近 20 轮），
   没载入的轮次也照样带标记，所以左侧刻度条的颜色不用等那一轮翻出来才认得。 */
function qlist(){var a=qms(),byId={};
a.forEach(function(e){var id=e.dataset&&e.dataset.id;if(id)byId[id]=e});
function it(e){return{id:(e.dataset&&e.dataset.id)||"",text:"",t:(e.dataset&&e.dataset.t)||"",shots:0,mark:"",el:e}}
if(!QINDEX.length)return a.map(it);
var qs=QINDEX.map(function(q){return{id:q.id,text:q.text||"",t:q.t||"",shots:q.shots||0,
mark:q.mark||"",el:byId[q.id]||null}});
/* 按真实时间归并，不能把索引外的提问一股脑怼到末尾（老提问会掉到最下面变成「第 1 轮」）:
   索引只覆盖最近 20 轮，DOM 里可能还有更老（比 QINDEX[0] 还早）和更新（含刚发的乐观气泡、还没 id）的提问。
   先用 DOM 里第一条/最后一条命中索引的位置切三段：命中之前的一律排最上面，命中之间未载入索引的
   插在前一条已命中项后面（保 DOM 顺序），最后一条命中之后的一律排最下面（最新）。
   DOM 与索引完全无交集时没法判断先后，退回「索引在前、DOM 接后」。 */
var hitAt={};QINDEX.forEach(function(q,i){hitAt[q.id]=i});
var marks=a.map(function(e){var id=(e.dataset&&e.dataset.id)||"";return id&&id in hitAt?hitAt[id]:-1});
var posFirst=-1,posLast=-1,i;
for(i=0;i<marks.length;i++)if(marks[i]>=0){if(posFirst<0)posFirst=i;posLast=i}
if(posFirst<0)return qs.concat(a.map(it));
var head=[],tail=[],mid={},last=-1;  // head=索引之前、tail=索引之后、mid[索引下标]=夹在中间那条索引项后面
for(i=0;i<marks.length;i++){
if(marks[i]>=0){last=marks[i];continue}
var x=it(a[i]);
if(i<posFirst)head.push(x);
else if(i>posLast)tail.push(x);
else if(last>=0)(mid[last]=mid[last]||[]).push(x)}
var out=head;
qs.forEach(function(q,k){out.push(q);if(mid[k])out=out.concat(mid[k])});
return out.concat(tail)}
function qel(x){return !x?null:(x.getBoundingClientRect?x:(x.el||null))}
function qrel(e){return e.getBoundingClientRect().top-c.getBoundingClientRect().top}
var QGO_SEQ=0,QGO_T=0,QGO_RAF=0;
function qgoCancel(){QAIM=null;QGO_SEQ++;clearTimeout(QGO_T);if(QGO_RAF&&typeof cancelAnimationFrame==="function"){cancelAnimationFrame(QGO_RAF);QGO_RAF=0}}
function qgoFlash(e){e.classList.remove("qhi");void e.offsetWidth;e.classList.add("qhi");clearTimeout(e._qhiT);e._qhiT=setTimeout(function(){e.classList.remove("qhi")},1500)}
function qgo(e){if(!e||!c)return;qgoCancel();var seq=QGO_SEQ,pad=10,d0=qrel(e)-pad,far=c.clientHeight>0&&Math.abs(d0)>c.clientHeight*1.5;
qgoFlash(e);
if(c.scrollTo)c.scrollTo({top:Math.max(0,c.scrollTop+d0),behavior:far?"auto":"smooth"});else c.scrollTop=Math.max(0,c.scrollTop+d0);
// 图片等晚到的内容会把历史气泡撑高，分帧补校准直到精准落位；用户一旦主动滚轮/触屏立刻让权
var left=far?6:4;
function settle(){QGO_RAF=0;if(seq!==QGO_SEQ||!c||e.isConnected===false)return;
var err=qrel(e)-pad,maxTop=Math.max(0,c.scrollHeight-c.clientHeight),want=Math.min(maxTop,Math.max(0,c.scrollTop+err));
if(Math.abs(want-c.scrollTop)>4&&left-->0){c.scrollTop=want;if(typeof requestAnimationFrame==="function")QGO_RAF=requestAnimationFrame(settle);else QGO_T=setTimeout(settle,60);return}
if(far)qgoFlash(e)}
if(typeof requestAnimationFrame==="function")QGO_T=setTimeout(function(){if(seq===QGO_SEQ)QGO_RAF=requestAnimationFrame(settle)},far?40:320)}
/* 页面上按 id 找气泡：扫已有的 .b 列表，不另拼选择器（id 里可能有引号/中文，且入口只有这一处） */
function qbyId(id){if(!id)return null;var a=qbubs();for(var i=0;i<a.length;i++)if(a[i].dataset&&a[i].dataset.id===id)return a[i];return null}
/* 按 id 跳：页面上有这条就滚过去，没有就抓 id 翻历史把它翻出来 */
function qgoId(id){if(!id)return;var t=qbyId(id)
if(t){qgo(t);return}
if(typeof loadUntil==="function")loadUntil(id,function(el){if(el){qrail();qselMark();qgo(el)}})}
/* 点击只回本人原文：语义标记只说明这一问回了卡，从来不把点击引到 AI 那条回答上 */
function qgoItem(x){if(!x)return;var e=qel(x);if(e){qgo(e);return}
qgoId(x.id)}
/* ---- 提问锚点 ----
   QSEL=用户亲手选的那一问（按会话存 sessionStorage，刷新/热切/未载入都靠它找回）；
   目录/刻度上还有 .cur=滚动推出来的「此刻在哪」。两个东西各管各的：滚动、同步只动 .cur，绝不覆盖 .cur 以外的选择。 */
var QSEL="";
function qselKey(){var p=typeof P!=="undefined"?P:"";return p?"tn-qsel-"+p:""}  // 页面壳里的 P 是当前会话；单独跑脚本时没有就当不记
function qselLoad(){QSEL="";var k=qselKey();if(!k)return;try{QSEL=sessionStorage.getItem(k)||""}catch(e){}}
function qselSave(id){QSEL=id?String(id):"";var k=qselKey();if(!k)return
try{if(QSEL)sessionStorage.setItem(k,QSEL);else sessionStorage.removeItem(k)}catch(e){}}
var QLASTP=null;  // 上次挂载的会话；null=还没挂载过，按同会话算，刷新/热切仍按存储恢复
function qselIdx(a){a=a||qlist();for(var i=0;i<a.length;i++)if(a[i].id&&a[i].id===QSEL)return i;return -1}
/* 把选中标记铺到刻度条、目录上（`.sel` 跟 `.cur` 不同色，一眼分开）；返回选中那问在列表里的下标，没选 -1 */
function qselMark(){var a=qlist(),k=qselIdx(a),n=0,w=c&&c.parentNode
var r=w&&w.querySelector(".qrb"),d=document.querySelector(".qd")
if(r)r.querySelectorAll("button").forEach(function(b,i){b.classList.toggle("sel",i===k);if(i===k)n++})  // n 只为读代码时看得出确实铺了
if(d)d.querySelectorAll("button").forEach(function(b,i){b.classList.toggle("sel",i===k)})
var chip=document.querySelector(".qnav-recent");if(chip)chip.hidden=!!QSEL||!a.length  // 选过就收起兼底入口
return k}  // 返回选中那问的下标（没选 -1），测试和「回到回答」都靠它
/* 当前瞄准那一问：选过的优先（哪怕它不在本页）；没选过就用本页最后一条本人提问兼底 */
function qaim(){var a=qlist(),k=qselIdx(a)
if(k>=0)return{id:a[k].id,el:qel(a[k]),i:k,recent:false}
var i=a.length-1;return i>=0?{id:a[i].id,el:qel(a[i]),i:i,recent:true}:{id:"",el:null,i:-1,recent:false}}
function qpick(x){if(!x||!x.id)return;qselSave(x.id);qselMark()}
/* 历史是否已经翻到底（页面壳里的 moreOld 为假才算数；拿不到这个状态就当没到底，宁可不判断） */
function qhistEnd(){return typeof moreOld!=="undefined"&&!moreOld}
/* 选的那一问确认没了（历史改写/删掉，且已经翻到底）：内存里放开它，回退「最近一问」，
   sessionStorage 里那条 id 不删——清掉会让「只是还没载入」的老问题永久丢失。 */
function qselDrop(){QSEL="";qselMark()}
/* 选的那一问还没载入：抓着 id 翻历史直到它出现，出现了再标上、跳过去；找不到就分清「还没载入」和「真没了」 */
function qselRecover(){if(!QSEL)return;var a=qlist(),k=qselIdx(a)
if(k>=0&&qel(a[k])){qselMark();return}  // 已经在页面上，不用翻
if(typeof loadUntil!=="function"){if(qhistEnd())qselDrop();else{qselMark()}return}
loadUntil(QSEL,function(el){if(!el){if(qhistEnd()){qselDrop();return}
qselMark();return}  // 还没翻到底：只说没找到，不算它没了
qrail();var a2=qlist();if(qselIdx(a2)>=0)qgo(qel(a2[qselIdx(a2)]));qselMark()})}
function qbubs(){return c&&c.children?[].slice.call(c.children).filter(function(n){return n.classList&&n.classList.contains("b")}):[]}
/* 连点：上一下还在滑就接着从它要去的那一问数，不然快点几下会一直落在同一问 */
var QAIM=null;
function qstep(d){var a=qms(),t=null,i,at=QAIM&&Date.now()-QAIM.t<700?a.indexOf(QAIM.e):-1;
if(at>=0)t=a[at+d]||null;
else if(d<0){for(i=a.length-1;i>=0;i--)if(qrel(a[i])<-12){t=a[i];break}}else{for(i=0;i<a.length;i++)if(qrel(a[i])>12){t=a[i];break}}
if(t){qgo(t);QAIM={e:t,t:Date.now()};return}
if(d<0&&QINDEX.length){var ls=qlist(),firstEl=a[0],fi=-1;for(i=0;i<ls.length;i++)if(qel(ls[i])===firstEl){fi=i;break}
if(fi>0)qgoItem(ls[fi-1])}}
function qtopOn(on){var m=document.querySelector("#main");if(m&&m.classList)m.classList.toggle("qtop-on",on)}
function qcollapse(){var n=document.querySelector(".qj");qtopOn(false);if(!n)return;n.classList.remove("qnav-open");n.querySelector(".qnav-dot").setAttribute("aria-expanded","false")}
function qcur(){var a=qlist(),d=document.querySelector(".qd");if(!d)return;var k=-1,i;
for(i=0;i<a.length;i++){var e=qel(a[i]);if(e&&qrel(e)<=12)k=i}  // 当前所在问：顶到或越过视口顶部的最后一条
if(k<0&&a.length){for(i=0;i<a.length;i++)if(qel(a[i])){k=i;break}if(k<0)k=0}
if(qmini()&&qcurAt>=0)k=qcurAt;  // 手机上跟状态行写的同一问
[].forEach.call(d.querySelectorAll("button"),function(b,j){b.classList.toggle("cur",j===k)})}
function qshut(){qcollapse();qsheetOff();var d=document.querySelector(".qd");if(d)d.remove()}
function qdir(){if(document.querySelector(".qd")){qshut();return}var a=qlist(),h="";
a.forEach(function(e,i){var tm=e.dataset?e.dataset.t:(e.t||""),mk=qmark(e)
h+='<button type="button" data-i="'+i+'"'+qattr(mk)+"><span></span><small>"+qesc(tm||"")+"</small></button>"});
h='<div class="qd" role="dialog" aria-label="提问目录">'+(h||'<div class="no">还没有提问</div>')+"</div>";
var mini=qmini();if(mini)qsheet(h,a);else c.parentNode.insertAdjacentHTML("beforeend",h);
document.querySelectorAll(".qd span").forEach(function(s,i){var item=a[i],el=qel(item),t=el?((el.querySelector(".in")||el).textContent.replace(/\s+/g," ").trim()):(item.text||"");s.textContent=t.length>40?t.slice(0,40)+"…":t});qcur();qselMark();if(mini)qsheetAt()}  // 文字用 textContent 填，不拼进 HTML
/* 刻度条的数据件：纯函数、不摸 DOM，测试可直接调。
   一轮 = 一条用户消息（.b.me 或全量提问索引项）；附件数 = 那一轮里的 .shots .shot（回形针数量）。 */
function qesc(s){return String(s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
/* 轮次语义：quote=明确引用了卡里的事项再追问（橙），reply=用〔等你〕/整句选项正式回了卡（蓝），
   空=普通轮次（后端只算最近 20 轮）。只改原有的线 + 写 title/aria，不加文字、图标、徽标。
   两边都只说「回应」，不说已批准：〔等你〕里是自由输入，未必是决定。 */
var QMARK={quote:"引用了在等你的事项追问",reply:"回应了在等你的卡"};
function qmark(e){var m=e&&(e.mark||"");return QMARK[m]?m:""}
function qattr(mk){return mk?' data-m="'+mk+'" title="'+qesc(QMARK[mk])+'"':""}
function qrown(i,n){return "第 "+(i+1)+" / "+n+" 轮"}
function qshot(e){if(!e)return 0;var el=qel(e);if(el&&el.querySelectorAll)return el.querySelectorAll(".shots .shot").length;return e.shots||0}
function qtext(e){if(!e)return"";var el=qel(e);if(el){var t=el.querySelector?el.querySelector(".in"):null;var s=((t||el).textContent||"").replace(/\s+/g," ").trim();return s.length>120?s.slice(0,120)+"…":s}
var tx=String(e.text||"").replace(/\s+/g," ").trim();return tx.length>120?tx.slice(0,120)+"…":tx}
function qtips(i,a){var e=a[i]||{},n=qshot(e);return{rown:qrown(i,a.length),text:qtext(e),shots:n,mark:qmark(e)}}
/* 浮层：只用 textContent 填，用户消息里的尖括号引号不会当 HTML 解析 */
function qpaint(i,a){var t=document.querySelector(".qrt");if(!t)return null;var d=qtips(i,a)
t.querySelector(".qn").textContent=d.rown;t.querySelector(".qp").textContent=d.text
var qa=t.querySelector(".qa"),ms=[]
if(d.mark)ms.push(QMARK[d.mark]);if(d.shots)ms.push("\u{1F4CE} "+d.shots)
qa.textContent=ms.join(" · ");qa.hidden=!ms.length;return d}
/* 悬停浮层：量的是被悬停那条的位置，浮层浮在刻度条右侧、跟那条横线对齐；移开就收 */
var qhov=null;
// 当前所在那条不受悬停的任何影响：正对着它、在靠近区、邻居被悬停的放大镜，都不加 hov 类、不改长度，
// 只保持自己那档长度和强调色（浮层照弹）。
function qhovOn(b){if(qcurTick(b))b=null;if(qhov===b)return;if(qhov)qhov.classList.remove("hov")
qhov=b;if(b)b.classList.add("hov")}  // 悬停那条加粗变亮，颜色走 .18s 过渡
function qcurTick(b){return !!(b&&b.classList&&b.classList.contains("cur"))}
function qtipAt(b){qhovOn(b);var t=document.querySelector(".qrt");if(!t||!b)return
var r=b.getBoundingClientRect(),a=qlist();qpaint(+b.dataset.i,a);t.hidden=false
var top=r.top+r.height/2-t.offsetHeight/2;t.style.left=Math.round(r.right+10)+"px";t.style.top=Math.round(Math.max(8,top))+"px"}
function qtipOff(){var t=document.querySelector(".qrt");if(t)t.hidden=true;qhovOn(null)}
/* 整条刻度带的感应：鼠标落在刻度条那一竖条里（或横向离它 1px、纵向离它 16px 以内）就按 y 坐标取最近的一轮，
   越靠近越像 Dock 那样被「吸」起来；离开就全部平滑缩回原样。横向几乎不留余量：
   刻度条右边紧跟着就是正文，扫过正文时不该被带起来；纵向留 16px 供上下扫时略微提前预热。
   dx 与 dy 各按自己的阈值归一化后取较大的「远近」，谁先出界算谁。
   几何量在视口坐标里算（.cw 的偏移也带上），每帧现量不做缓存——刻度条位置会被窗口高度、
   间距滑杆、轮数改动，缓存过期比重新量一次更贵。 */
var QG=null,QLEN={b:13,cur:19,hov:33},QHOV=-1,QNEAR=0,QNEARX=1,QNEARY=16;
function qgeom(){var w=c&&c.parentNode,r=w&&w.querySelector(".qrb");if(!r||!w)return null
var bs=r.querySelectorAll("button"),n=bs.length;if(!n)return null
var rr=r.getBoundingClientRect(),f=bs[0].getBoundingClientRect(),l=bs[n-1].getBoundingClientRect()
var cv=getComputedStyle(r)
QLEN.b=parseFloat(cv.getPropertyValue("--qr-len"))||13
QLEN.cur=parseFloat(cv.getPropertyValue("--qr-len-cur"))||19  // 兜底取 CSS 里的默认值，量不到也照样分档
QLEN.hov=Math.max(QLEN.cur,parseFloat(cv.getPropertyValue("--qr-len-hov"))||33)
var fm=f.top+f.height/2,lm=l.top+l.height/2,step=n>1?(lm-fm)/(n-1):(f.height||2)+8
return {n:n,step:step,mid0:fm,top:fm-step/2,bot:lm+step/2,left:rr.left,right:rr.right,w:w,cw:w.getBoundingClientRect()}}
function qg(){var g=qgeom();if(g)QG=g;return g}
/* 感应区（视口坐标）：横向就是刻度条那一条本身——从刻度条左缘到悬停最长那条的右端，左右都不再外扩，
   紧贴右缘就是正文，扫过正文时不该被刻度条抢走；纵向从第一条上方半格到最后一条下方半格。 */
function qzone(g){return {left:g.left,right:g.left+QLEN.hov,top:g.top,bot:g.bot}}
function qidxAt(g,y){var k=Math.floor((y-g.mid0)/g.step+0.5);return k<0?0:(k>g.n-1?g.n-1:k)}
/* 每条的目标长度：悬停那条到 --qr-len-hov，上下邻按 75%/50%/25% 递减（像放大镜），
   还没进感应区时整组乘上 0..1 的靠近强度，浅浅地先动起来。长度只用 --qs 缩放，不改布局。 */
var QDOCK=[1,.75,.5,.25];
// 关了动效的用户只要「变亮」，不要邻居跟着伸缩（放大镜是靠动画看出来的，静止的跳变反而碍眼）
function qcalm(){return typeof window.matchMedia==="function"&&window.matchMedia("(prefers-reduced-motion: reduce)").matches}
function qdock(){var r=c&&c.parentNode&&c.parentNode.querySelector(".qrb");if(!r||!qg())return
var calm=qcalm()
r.querySelectorAll("button").forEach(function(b,i){var d=QHOV<0?99:Math.abs(i-QHOV)
var k=calm?0:(d<QDOCK.length?QDOCK[d]*QNEAR:0)
// 当前所在那条永远保持它自己的长度：邻居放大镜、「靠近预放大」、正对它悬停都不让它变长（浮层照弹）
var cur=qcurTick(b),base=cur?QLEN.cur:QLEN.b
var want=cur?base:(calm?base:base+(QLEN.hov-base)*k),qs=base?want/base:1
var old=b._qs;if(old!==undefined&&Math.abs(old-qs)<0.004)return
b._qs=qs
// 回到原长就把变量撤掉（CSS 里 --qs 缺省就是 1），别留一堆 1.000 的垃圾内联值
if(Math.abs(qs-1)<0.004)b.style.removeProperty("--qs");else b.style.setProperty("--qs",qs.toFixed(3))})}
function qsweep(x,y){var g=QG||qg();if(!g)return
var z=qzone(g),dx=x<z.left?z.left-x:(x>z.right?x-z.right:0),dy=y<z.top?z.top-y:(y>z.bot?y-z.bot:0)
var d=Math.max(dx/QNEARX,dy/QNEARY)  // 各自归一化：横向容差窄、纵向容差宽
if(d>1){if(QHOV>=0||QNEAR){QHOV=-1;QNEAR=0;qtipOff();qdock()}return}
var i=qidxAt(g,y),bs=g.w.querySelector(".qrb").querySelectorAll("button")
QHOV=i
if(d<=0){QNEAR=1;qdock();qtipAt(bs[i])}  // 在感应区里：完全放大 + 浮层
else{QNEAR=1-d;qtipOff();qhovOn(bs[i]);qdock()}}  // 在附近：按距离浅浅变长变亮，不弹浮层（当前所在不加类不点亮）
/* 透明感应区只盖在刻度条那一条上（宽度＝悬停最长那条），点一下跳到当前最近那轮 */
function qhitZone(){var w=c&&c.parentNode,r=w&&w.querySelector(".qrb"),h=w&&w.querySelector(".qhit");if(!w||!r||!h)return
var g=qg();if(!g){h.hidden=true;return}
h.hidden=false
var z=qzone(g)
h.style.left=Math.round(z.left-g.cw.left)+"px";h.style.width=Math.round(Math.max(24,z.right-z.left))+"px"
h.style.top=Math.round(z.top-g.cw.top)+"px";h.style.height=Math.round(Math.max(24,z.bot-z.top))+"px"}
/* 刻度条：一轮一条短横线，多了各自行高自动压矮（整列不超过视口）；当前那轮更长更亮 */
function qrail(){var w=c&&c.parentNode,r=w&&w.querySelector(".qrb");if(!r)return
var a=qlist(),sig=a.length+"|"+a.map(function(e){return (e.id||"")+":"+qmark(e)}).join(",")  // id 进签名：满 20 轮窗口滑动时长度和 mark 都不变，只有首尾换了人
if(r.dataset.m!==sig){r.dataset.m=sig;r.dataset.n=String(a.length)
r.querySelectorAll("button").forEach(function(b){b.remove()})  // 轮次或轮次语义变了才重铺，删旧的加新的
r.insertAdjacentHTML("beforeend",a.map(function(e,i){var mk=qmark(e);return'<button type="button" data-i="'+i+'"'+qattr(mk)+' aria-label="'+qesc(qrown(i,a.length)+(mk?"，"+(QMARK[mk]||""):""))+'"></button>'}).join(""))
qcurAt=-2}  // 只有重铺（按钮全换新）才把游标清掉：没重铺时留着，让 qrailCur 摘掉旧的那条再去标新的
// 实际步长 = min(滑杆间距 + 线高, 可用高度 / 轮数)：放得下就照滑杆来（拖大就变疏），
// 放不下才等比压缩，压完仍然均匀、不重叠；按钮 flex:none 不参与收缩，所以只能靠间距让步。
// 压出来的是 --qr-gap-fit，用户设的 --qr-gap 原样留着，下一轮还能拿它重新算。
qbust();QG=null;QHOV=-1;QNEAR=0
if(r.style)r.style.setProperty("--qr-gap-fit",qgapFit(r,a.length)+"px")
qrailCur();qdock();qhitZone();qselMark()}  // 间距/长度一变，感应区和放大基准都跟着重算；重铺后选中标记也重新铺上
/* 可用竖向空间：刻度条自己的高度（上下各留 12px 内边距）；它还没显示时量到 0 就当
   「父层高度 - 内边距」用，绝不能把 0 当成「放不下」——那会把几十条压成一团。 */
function qavail(){var r=c&&c.parentNode&&c.parentNode.querySelector(".qrb")
var h=(r&&+r.clientHeight)||0,w=r&&r.parentNode  // 刻度条自己量到 0 说明还没显示，退回父层高度
if(h<=24)h=(w&&+w.clientHeight)||(typeof window!=="undefined"&&+window.innerHeight)||800
return Math.max(24,h-24)}
function qgapFit(r,n){var want=parseFloat(getComputedStyle(r).getPropertyValue("--qr-gap"))||0
if(!isFinite(want))want=0
n=n||1
var step=Math.min(want+2,qavail()/n)  // 每格 = 线高 2 + 间隙
return Math.max(0,Math.min(want,step-2))}
/* 各轮的位置缓存：滚动里只做二分查找（每次 getBoundingClientRect 都要重排，逐条量会掉帧）。
   内容高度或列宽一变缓存就作废——图片加载、流式输出、展开折叠都会改 scrollHeight，
   只盯 #chat 自己的盒子大小是盯不到的（它的高度一直不变）。 */
var QTOPS=null,QSH=-1,QCW=-1;
function qtops(){var sh=c.scrollHeight||0,cw=c.clientWidth||0,ls=qlist()
if(QTOPS&&QSH===sh&&QCW===cw&&QTOPS.length===ls.length)return QTOPS
var r=c.getBoundingClientRect(),st=c.scrollTop  // 记的是内容坐标（含滚动量），滚起来不用重量
QSH=sh;QCW=cw
/* 单调保护：极少数中间一轮没载入（量不到位置）时沿用上一条的值，别让 -1e9 把有序数组
   打出个谷底——滚动里靠二分查找定位当前轮，一乱就会认错轮次。 */
var prev=-1e9
QTOPS=ls.map(function(x){var e=qel(x);if(!e)return prev;prev=e.getBoundingClientRect().top-r.top+st;return prev})
return QTOPS}
function qbust(){QTOPS=null;QSH=-1;QCW=-1}
function qroom(){return Math.max(0,(c.scrollHeight||0)-(c.clientHeight||0)-c.scrollTop)}  // 离底还有多少
/* 当前轮 = 顶部已越过「视口顶 + 视口高 1/3」这条线的最后一轮。滚到底时最后一轮可能才刚到这条线以下，
   所以到底直接算最后一轮；还在最顶上则算第一轮。 */
function qcurIdxIn(t,st,vh,room){var n=t.length;if(!n)return -1
if(room<=8)return n-1
var line=st+Math.max(40,(vh||600)/3),lo=0,hi=n-1,k=-1
while(lo<=hi){var m=(lo+hi)>>1;if(t[m]<=line){k=m;lo=m+1}else hi=m-1}
return k<0?0:k}
function qcurIdx(){return qcurIdxIn(QTOPS||qtops(),c.scrollTop,c.clientHeight,qroom())}
/* 滚动中实时跟：requestAnimationFrame 节流，每帧最多算一次；当前轮变了才动那两条的 class */
var qcurAt=-2,QRAF=0;
function qrailCur(){var r=c&&c.parentNode&&c.parentNode.querySelector(".qrb")
if(!r||r.dataset.n!==String(qlist().length))return
var k=qcurIdxIn(qtops(),c.scrollTop,c.clientHeight,qroom());if(k===qcurAt)return
var bs=r.querySelectorAll("button");if(bs[qcurAt])bs[qcurAt].classList.remove("cur")
if(bs[k])bs[k].classList.add("cur");qcurAt=k;qcount(k,bs.length)}
function qrailTick(){QRAF=0;qrailCur()}
function qrailSoon(){if(!QRAF)QRAF=requestAnimationFrame(qrailTick)}
/* 左侧空白够不够：至少「最长那条横线 + 两侧余量」才换成刻度条，不够就退回右下角原来那组按钮。
   横线长度可调（预览页滑杆），所以按当前变量现算，不写死 48px。 */
function qneed(){var r=c&&c.parentNode&&c.parentNode.querySelector(".qrb");if(!r)return 48
var cv=getComputedStyle(r),a=parseFloat(cv.getPropertyValue("--qr-len"))||13
var b=parseFloat(cv.getPropertyValue("--qr-len-cur"))||a,c=parseFloat(cv.getPropertyValue("--qr-len-hov"))||a
return Math.max(a,b,c)+16}
/* 一排放不下「最新」和这组按钮时记成 tight，「最新」上移一排；「最新」平时藏着量不到宽，按 100 算 */
function qtight(w,n){var l=w.querySelector(".latest");w.classList.toggle("tight",n.offsetWidth+Math.max(l?l.offsetWidth:0,100)+40>w.clientWidth)}
function qfit(){qplace();var w=c&&c.parentNode,n=qnav();if(!w||!n)return
w.classList.toggle("lw",typeof railSide==="function"&&railSide().left>=qneed());qtight(w,n);qbust();qrail()}
var qnavTimer,QRO=null,QMOVE=0,qmvX=-1,qmvY=-1;
/* 提问索引：拿到就整份换上（旧的不先清空——请求失败/世代过期时留着上一份，
   刻度条的橙蓝不会因为一次抖动全掉成灰）。世纪号 QIDX_GEN 保证只有最新那次能落地。
   QIDX_END 是「这份索引对应的页面末尾快照」，跟当前末尾比就知道索引是不是又落后了。 */
var QIDX_END="",QIDX_OK=false;
function qloadIndex(){var g=++QIDX_GEN;if(typeof fetch!=="function"||typeof FEED!=="string"||!FEED||FEED==="/s//m")return  // 列表页没选会话，没有索引可取
var end=qend()  // 发请求那一刻的末尾：请求途中才进来的回答不该被这份响应当成「已经包含了」
fetch(FEED+"?qindex=1",{credentials:"same-origin"}).then(function(r){return r.ok?r.json():null}).then(function(d){
if(g!==QIDX_GEN||!d||!Array.isArray(d.questions))return
QINDEX=d.questions;QTOTAL=+d.total||0;QIDX_END=end;QIDX_OK=true;qrail();if(qcurAt>=0)qcount(qcurAt,qlist().length);qselRecover()}).catch(function(){})}  // 索引回来就试着把选中的那问找回；轮询不碰 QSEL
/* 页面末尾那条消息（提问、回答都算）的 id */
function qend(){var a=qbubs(),n=a[a.length-1];return (n&&n.dataset&&n.dataset.id)||("n"+a.length)}
/* 末尾对不上 = 索引之后又长出了新内容：同一个提问下新来的 AI 回答也算（提问 id 不变，
   只比最后一问就会漏掉这一轮的颜色），所以跟的是最后一条气泡的 id，不是最后一问。
   节流 1500ms（新消息连着来只刷一次），并走 qloadIndex 自己的世代号，旧响应不会盖掉新的。 */
var QIDX_T=0,QIDX_GAP=1500;
/* 还没拿到过（含空索引）或末尾变了就算落后；成功拿到的空索引也算数，
   否则空会话会每 1.5 秒无脑重拉一次。 */
function qindexStale(){return !QIDX_OK||qend()!==QIDX_END}
function qindexSoon(){if(QIDX_T)return;QIDX_T=setTimeout(function(){QIDX_T=0;if(qindexStale())qloadIndex()},QIDX_GAP)}
function qindexDrop(){QINDEX=[];QTOTAL=0;QIDX_END="";QIDX_OK=false;clearTimeout(QIDX_T);QIDX_T=0}  // 切会话：旧索引和等着的计时器一起清掉，别让上一场去刷新这一场
mounts.push(function(){qgoCancel();clearTimeout(qnavTimer);
// 换了会话（含经列表空页回来）就把上一次的选择连存储一起清掉：留着会恢复旧问、翻历史把它翻出来、顶掉挂载后的贴底
var curP=typeof P!=="undefined"?P:"",sameP=QLASTP===null||curP===QLASTP;QLASTP=curP;
qselLoad();if(!sameP)qselSave("");
qindexDrop();qloadIndex();var w=c&&c.parentNode;if(!w)return;w.querySelectorAll(".qj,.qd,.qrt,.qhit").forEach(function(x){x.remove()});qsheetOff();document.querySelectorAll(".cp-top .qj").forEach(function(x){x.remove()});
qtopOn(false);if(w.classList)w.classList.add("qj-in");w.insertAdjacentHTML("beforeend",'<div class="qrb" role="navigation" aria-label="提问刻度"></div><div class="qhit" aria-hidden="true"></div><div class="qj"><button type="button" class="qnav-dot" data-q="toggle" aria-label="提问导航" aria-expanded="false" aria-controls="qnav-actions">•</button><div class="qnav-actions" id="qnav-actions"><button type="button" data-q="-1" title="上一问 ⌥↑"><span class="lg">上一</span>问</button><button type="button" data-q="1" title="下一问 ⌥↓"><span class="lg">下一</span>问</button><button type="button" class="qnav-recent" data-q="recent" title="回到最近一问" hidden><span class="lg">最近</span>问</button><button type="button" data-q="d" title="提问目录" aria-label="提问目录"><span class="lg">目录</span></button></div></div><div class="qrt" role="tooltip" hidden><span class="qn"></span><span class="qp"></span><span class="qa" hidden></span></div>');
qKeyHints();var n=w.querySelector(".qj");if(c._qnavScroll)c.removeEventListener("scroll",c._qnavScroll);
if(c._qgoStop){c.removeEventListener("wheel",c._qgoStop);c.removeEventListener("touchstart",c._qgoStop)}
c._qgoStop=function(e){qgoCancel();if(e&&e.type==="wheel")qcollapse()};
if(!c._qmvStop){c._qmvStop=1;c.addEventListener("touchmove",function(){if(qmini())qcollapse()},{passive:true})}  // 滑动对话就收起那一排
c.addEventListener("wheel",c._qgoStop,{passive:true});c.addEventListener("touchstart",c._qgoStop,{passive:true});
// 目录展开时跟着滚动更新当前问；并进同一个 180ms 防抖，别每个 scroll 事件都对全部按钮切一次 class
// 停手 180ms 后再算一次：滚到底时最后一轮可能刚加载完（图、代码块），当前轮要跟着纠正
c._qnavScroll=function(){qrailSoon();n.classList.add("qnav-scrolling");clearTimeout(qnavTimer);qnavTimer=setTimeout(function(){n.classList.remove("qnav-scrolling");qbust();qrailCur();qcur();qtipOff()},180)};
c.addEventListener("scroll",c._qnavScroll,{passive:true});turns();
qselMark();qselRecover();  // 重挂（刷新/切会话）后把选中的那问重新标上；没载入就翻历史找回
qfit();  // 挂载后量一次；下面用 ResizeObserver 跟着 .cw 变宽变窄（窗口缩放、git 右栏开合、侧栏收起）
// 切会话时 .cw 是新的、旧的那个已经从文档里拿掉了：先把上一个解除，再盯新的，否则窄屏起步之后再拖宽永远出不来刻度条
if(typeof ResizeObserver!=="undefined"&&w){if(!QRO)QRO=new ResizeObserver(function(){qhitZone();qfit()});else QRO.disconnect();QRO.observe(w)}
// 对话内容自己长高时位置缓存会过期：图片/iframe 加载完补算一次（高度变化由 qtops 自己按 scrollHeight 兜住）
if(!c._qnResize){c._qnResize=function(){qbust();qrailSoon()}
c.addEventListener("load",c._qnResize,true)}});
// 新消息/翻页后轮次变了要重铺刻度；每次长轮询跑一次，数量没变就什么都不做。
// 轮询只重铺、不动 QSEL：后台同步绝不能盖掉用户亲手选的那一问。
function qKeyHints(){if(!globalThis.towerKeys)return;
for(const [dir,id,label] of [['-1','prevQ','上一问'],['1','nextQ','下一问']]){const button=document.querySelector('[data-q="'+dir+'"]');if(button)button.title=label+' '+globalThis.towerKeys.label(id)}}
hooks.push(function(){qplace();qrail();qselMark();qindexSoon()});if(!window.__tnJump){window.__tnJump=1;
// 整条刻度带的感应：鼠标在刻度条竖条里（或横向离 1px、纵向离 16px 以内）就按 y 取最近那轮，rAF 节流，一帧最多算一次
document.addEventListener("mousemove",function(e){if(qmvX===e.clientX&&qmvY===e.clientY)return;qmvX=e.clientX;qmvY=e.clientY
if(!QMOVE)QMOVE=requestAnimationFrame(function(){QMOVE=0;qsweep(qmvX,qmvY)})},{passive:true});
document.addEventListener("click",function(e){var t=e.target.closest?e.target:null;if(!t)return;var b=t.closest(".qj button"),d=t.closest(".qd button"),k=t.closest(".qrb button");
if(k){qtipOff();qpick(qlist()[+k.dataset.i]);qgoItem(qlist()[+k.dataset.i]);return}
if(t.closest(".qhit")){var gi=QHOV>=0?QHOV:qidxAt(qg()||{},e.clientY);qtipOff();qpick(qlist()[gi]);qgoItem(qlist()[gi]);return}
if(b){var q=b.dataset.q;if(q==="toggle"){var n=b.closest(".qj"),on=n.classList.contains("qnav-open");qshut();if(!on){n.classList.add("qnav-open");qtopOn(qmini());b.setAttribute("aria-expanded","true");qdodge(n)}}
else if(q==="d"){qcollapse();qdir()}
else if(q==="recent"){if(qmini()){var ql=qlist(),qe=ql[ql.length-1];if(qe){qpick(qe);qgoItem(qe)}return}qshut();var qr=qaim();if(qr.id)qpick(qr);else if(qr.el)qgo(qr.el)}  // 未手选：一键回最近一问
else{if(!qmini())qshut();qstep(+q)}return}
if(d){var m=qlist()[+d.dataset.i];qshut();qpick(m);qgoItem(m);return}
if(!t.closest(".qd,.qj,.qrb")&&(t.closest(".qds-x")||!t.closest(".qds-h")))qshut()});
globalThis.addEventListener?.('tower-keys',qKeyHints);
document.addEventListener("keydown",function(e){if(e.key==="Escape"&&document.querySelector(".qd,.qnav-open")){qshut();return}
var jump=window.towerKeys?.action(e);
if(!c||(window.towerKeys?!['prevQ','nextQ'].includes(jump):!e.altKey||e.metaKey||e.ctrlKey||e.shiftKey||(e.key!=="ArrowUp"&&e.key!=="ArrowDown")))return;
var t=e.target,ty=t&&(t.tagName==="INPUT"||t.tagName==="TEXTAREA"||t.isContentEditable);if(ty&&t.value&&!c.contains(t))return;  // 输入框有草稿时不抢光标
e.preventDefault();qstep((jump?jump==='prevQ':e.key==="ArrowUp")?-1:1)})}
""" + MINI_JS
