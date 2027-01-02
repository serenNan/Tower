"""mirror_ui_ring.py — 会话页输入框右侧的上下文圆环和悬停小卡片（整页和内嵌面板都有）。数据来自 mirror_ctx.card：首屏放在 #ctxr 的 data-d，
之后跟 /s/<pane>/m 长轮询里的 ring 字段刷新。顶上一行模型 · 思考程度；下面照 claude-hud 终端状态栏：◐ 上下文 / ⚡ 5h / 7d，写「42% (2h 42m)」（已用百分比 + 剩余时间）；颜色阈值同它：<50% 上下文绿、额度蓝，50~89% 黄，≥90% 红；电脑悬停/聚焦出卡片，手机点一下开合；支持 /compact 的可写会话在卡片底部提供二次点击确认的一键压缩。字号走全站 --fz 阶梯。"""

RING_CSS = """.say .ctxr{position:relative;flex:none;align-self:center;display:grid;place-items:center;width:30px;height:30px;border-radius:50%;cursor:default;outline:0;--rc:var(--run)}
.ctxr[hidden]{display:none}.ctxr.mid{--rc:var(--wait)}.ctxr.hi{--rc:var(--old)}
.say .ctxr svg{width:26px;height:26px;transform:rotate(-90deg)}.ctxr circle{fill:none;stroke-width:3.2}.ctxr .bg{stroke:var(--line)}.ctxr .fg{stroke:var(--rc);stroke-linecap:round;transition:stroke-dasharray .4s}
.ctxr:hover,.ctxr:focus-visible,.ctxr.open{background:var(--sunk)}
.ctxc{display:none;position:absolute;z-index:20;right:-6px;bottom:calc(100% + 10px);width:max-content;min-width:230px;max-width:min(340px,86vw);padding:12px 14px;border-radius:12px;background:var(--card);color:var(--fg);border:1px solid var(--line);box-shadow:0 8px 28px rgba(0,0,0,.22);font-size:var(--fz-s);line-height:1.4;text-align:left}
.ctxr:hover .ctxc,.ctxr:focus-visible .ctxc,.ctxr.open .ctxc{display:block}
.ctxc p{margin:0 0 10px}.ctxc p:last-child{margin:0}.ctxc p span{display:flex;justify-content:space-between;align-items:baseline;gap:14px;margin-bottom:4px;white-space:nowrap}.ctxc p span b{font-weight:600}.ctxc p span em{font-style:normal;color:var(--mute);text-align:right}.ctxc p span em u{text-decoration:none;color:var(--rc);font-weight:600}
.ctxc i{position:relative;display:block;height:5px;border-radius:3px;background:var(--line);overflow:visible}.ctxc i s{position:relative;z-index:1;display:block;height:100%;border-radius:3px;background:var(--rc)}
.ctxc i .tr{position:absolute;left:0;top:0;bottom:0;border-radius:3px;background:color-mix(in srgb,var(--fg) 16%,transparent)}
.ctxc i .tm{position:absolute;top:-2px;bottom:-2px;z-index:2;width:2px;margin-left:-1px;border-radius:1px;background:color-mix(in srgb,var(--fg) 75%,transparent)}
.ctxc p.ctxm span{margin:0}.ctxc p.ctxm em{color:var(--fg)}.ctxc p.ctxgit span{align-items:flex-start;white-space:normal}.ctxc p.ctxgit em{min-width:0;overflow-wrap:anywhere}.ctxc p.ctxgit b{flex:none}.ctxc p{--rc:var(--done)}.ctxc p.cx{--rc:var(--run)}.ctxc p.mid{--rc:var(--wait)}.ctxc p.hi{--rc:var(--old)}
.ctxc .ctx-act{margin:10px 0 0;padding-top:9px;border-top:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;gap:10px}
.ctxc .ctx-tip{font-size:var(--fz-xs);color:var(--mute);line-height:1.35}
.ctxc .ctx-tip.warn{color:var(--wait)}.ctxc .ctx-tip.hot{color:var(--old)}
.say .ctxc .ctx-cmp{width:auto!important;height:auto!important;min-width:0;margin:0;flex:none;display:inline-flex;align-items:center;gap:5px;min-height:30px;padding:0 10px;border:1px solid var(--line);border-radius:var(--r-sm)!important;background:var(--sunk);color:var(--fg);font:500 var(--fz-xs)/1 var(--sans);cursor:pointer;white-space:nowrap}
.say .ctxc .ctx-cmp:hover{background:var(--sel)}
.say .ctxc .ctx-cmp.arm{background:var(--fg);color:var(--bg);border-color:var(--fg);font-weight:600}
.say .ctxc .ctx-cmp:disabled{opacity:.6;cursor:wait}
.say .ctxc .ctx-cmp svg{width:13px!important;height:13px!important;flex:none;transform:none!important;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
@media (max-width:600px){.say .ctxc .ctx-cmp{min-height:40px;padding:0 12px;font-size:var(--fz-s)}}"""

RING_JS = r"""
// 输入框圆环：#ctxr 的数据来自首屏 data-d 和长轮询的 d.ring；null（不支持 / 读不到）就整个藏起来
var cmpArm=false,cmpBusy=false,cmpT=0,cmpData=null;
function K(n){return n>=1000?Math.round(n/1000)+"K":String(n)}
function lv(p){return p>=90?"hi":p>=50?"mid":"lo"}
function leftPct(s){if(!s)return null;var d=/(\d+)\s*d/.exec(s),h=/(\d+)\s*h/.exec(s),m=/(\d+)\s*m/.exec(s);
 if(!d&&!h&&!m)return null;var rem=(d?+d[1]*1440:0)+(h?+h[1]*60:0)+(m?+m[1]:0);
 if(rem>11088)return null;return Math.round(Math.max(0,Math.min(100,(10080-rem)/100.8))*10)/10}
function row(ic,t,pct,val,cx,elp){var l=lv(pct==null?0:pct),
 tr=elp==null?"":"<b class='tr' style='width:"+elp+"%'></b><b class='tm' style='left:"+elp+"%' title='本周时间已过 "+elp+"%'></b>";
 return"<p class='"+(l==="lo"?(cx?"cx":""):l)+"'><span><b>"+ic+" "+t+"</b><em>"+val+"</em></span><i>"+tr+"<s style='width:"+(pct==null?0:Math.min(100,pct))+"%'></s></i></p>"}
function H(s){return String(s).replace(/[&<>"']/g,function(c){return"&#"+c.charCodeAt(0)+";"})}
function md(d){var s=typeof LAST==="object"&&LAST&&LAST.status_line||{},m=s.model||d.model,e=s.effort||d.effort;  // 跟状态行用同一份：刚切完就变，不等下一条回复
return m?"<p class='ctxm' data-mm='1'><span><b>模型</b><em>"+H(m)+(e?" · "+H(e):"")+"</em></span></p>":""}
function gt(d){return d.git?"<p class='ctxgit'><span><b>分支</b><em title='"+H(d.git.text)+"'>"+H(d.git.text)+"</em></span></p>":""}
function st(d){return(d.ran?"<p class='ctxm'><span><b>已开</b><em>"+H(d.ran)+"</em></span></p>":"")+(d.cost?"<p class='ctxm'><span><b>花费</b><em>"+H(d.cost)+"</em></span></p>":"")}
function qt(x){return x?"<u>"+x.pct+"%</u>"+(x.left?" ("+x.left+")":""):"—"}
function plain(t,v){return"<p class='ctxm'><span><b>"+t+"</b><em>"+v+"</em></span></p>"}
function balance(x){var at=x&&x.updated_at?new Date(x.updated_at*1000).toLocaleString():"";
return plain("剩余额度",x?H(x.value)+(x.stale?"（已过期）":"")+(at?"<br><small>"+H(at)+"</small>":""):"—")}
function canCompact(){var sf=$("say"),ch=$("chat");if(!sf||!sf.dataset||!sf.dataset.tok)return false;
 var rt=ch&&ch.dataset?(ch.dataset.sendRuntime||""):"";return rt==="claude"||rt==="agy"||rt==="pi"}
function cmpHtml(d){if(!canCompact()||d.pct==null)return"";
 var tip=cmpBusy?"正在发送 /compact…":cmpArm?"再次点击将发送 /compact":d.pct>=75?"占用较高，建议压缩":"保留摘要释放空间";
 var cls=d.pct>=90?"ctx-tip hot":d.pct>=75?"ctx-tip warn":"ctx-tip";
 var lbl=cmpBusy?"压缩中…":cmpArm?"再点确认压缩":"压缩上下文";
 return '<div class="ctx-act"><span class="'+cls+'">'+tip+'</span><button type="button" class="ctx-cmp'+(cmpArm?' arm':'')+'" data-ctx-cmp="1"'+(cmpBusy?' disabled':'')+'><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7"/></svg>'+lbl+'</button></div>'}
function cmpReset(){if(!cmpArm)return;cmpArm=false;clearTimeout(cmpT);if(cmpData)ring(cmpData)}
function cmpNote(msg){var n=$("saymsg");if(!n)return;n.textContent=msg;setTimeout(function(){if(n.textContent===msg)n.textContent=""},4500)}
function cmpClick(){if(cmpBusy||!canCompact())return;
 if(!cmpArm){cmpArm=true;clearTimeout(cmpT);cmpT=setTimeout(cmpReset,5000);if(cmpData)ring(cmpData);return}
 clearTimeout(cmpT);cmpArm=false;cmpBusy=true;if(cmpData)ring(cmpData);
 var sf=$("say"),ch=$("chat"),p0=typeof P==="string"?P:"",tok=sf.dataset.tok,ident=ch&&ch.dataset?(ch.dataset.sendIdentity||""):"";
 var sid="cmp-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,7);
 fetch("/s/"+encodeURIComponent(p0)+"/send",{method:"POST",credentials:"same-origin",
  headers:{"Content-Type":"application/json","X-Board-Token":tok,"X-Send-Id":sid,"X-Send-Identity":ident},
  body:JSON.stringify({text:"/compact"})}).then(function(resp){
  return resp.text().then(function(txt){
   var same=(typeof P==="string"?P:"")===p0;if(!same)return;cmpBusy=false;
   if(resp.status===202){var r=$("ctxr");if(r&&r.classList)r.classList.remove("open");cmpNote("已发送 /compact，正在压缩上下文…");if(typeof poll==="function"){setTimeout(poll,500);setTimeout(poll,1500)}}
   else{cmpNote("压缩失败："+(txt||resp.status))}
   if(cmpData)ring(cmpData)})
 }).catch(function(err){if((typeof P==="string"?P:"")!==p0)return;cmpBusy=false;cmpNote("压缩失败："+(err&&err.message||"网络错误"));if(cmpData)ring(cmpData)})}
// 桌面状态行：只读 feed 的 status_line（同 pane 当前终端 footer），不拿历史 ring 兜底。
function slq(q){return q&&typeof q.pct==="number"&&Number.isFinite(q.pct)&&q.pct>=0&&q.pct<=100&&["used","remaining"].includes(q.kind)?(q.kind==="used"?"已用":"剩余")+Math.trunc(q.pct)+"%":"未知"}
function slH(v){return String(v).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#x27;"}[c]})}
function slcell(k,v){return '<span class="mb-cell" title="终端观测"><span class="mb-k">'+k+'</span><b>'+slH(v)+'</b></span>'}
function g6(v){var n=Number(v);if(!isFinite(n)||n===0)return"0";var a=Math.abs(n);if(a<1e-9)return"0";var d=Math.min(100,Math.max(0,5-Math.floor(Math.log10(a))));var t=d?n.toFixed(d):n.toFixed(0);return d?t.replace(/[.]?0+$/,""):t}
function vq(q){return!!q&&typeof q.pct==="number"&&isFinite(q.pct)&&q.pct>=0&&q.pct<=100&&(q.kind==="used"||q.kind==="remaining")}
function crv(c){if(!c||typeof c.remaining!=="number"||typeof c.total!=="number"||!isFinite(c.remaining)||!isFinite(c.total)||c.total<=0)return"未知";return "剩余 "+g6(c.remaining)+"/"+g6(c.total)}
function modelbar(d){var b=$("modelbar");if(!b)return;d=d&&typeof d==="object"?d:{};
 var c=[["模型",String(d.model||"").trim()||"未知"],["思考",String(d.effort||"").trim()||"未知"]];
 if(d.runtime==="opencode"||d.runtime==="pi")c.push(["积分",crv(d.credits)]);
 else if(d.runtime==="agy"){if(vq(d.five))c.push(["5h",slq(d.five)]);if(vq(d.seven))c.push(["周",slq(d.seven)])}
 else{if(d.runtime!=="codex")c.push(["5h",slq(d.five)]);c.push(["周",slq(d.seven)])}
 var h=c.map(function(x){return slcell(x[0],x[1])}).join("");if(b._h!==h){b._h=h;b.innerHTML=h}}  // 内容没变不重写：长轮询每秒都来，重写会把按下去还没松开的点击吞掉
function ring(d){var r=$("ctxr");if(!r)return;cmpData=d;if(!d){r.hidden=true;return}r.hidden=false;var l=lv(d.pct),C=2*Math.PI*11;
// 额度行：有 balance 就只画那一行；否则只画传给前端的那些键——agy 没采集到额度时整行不画（不再编一行空的 7d）
var quo="balance" in d?balance(d.balance):(("five" in d||"seven" in d)?(("five" in d?row("⚡","5h",d.five&&d.five.pct,qt(d.five)):"")+("seven" in d?row("","7d",d.seven&&d.seven.pct,qt(d.seven),0,leftPct(d.seven&&d.seven.left)):"")):"");
r.className="ctxr "+(l==="lo"?"":l)+(r.classList.contains("open")?" open":"");
var pctTxt=d.pct==null?"—":d.pct+"%";
var h='<svg viewBox="0 0 26 26" aria-hidden="true"><circle class="bg" cx="13" cy="13" r="11"/><circle class="fg" cx="13" cy="13" r="11" stroke-dasharray="'+(C*d.pct/100).toFixed(1)+" "+C.toFixed(1)+'"/></svg><span class="ctx-v" aria-hidden="true"><svg class="ctx-ic" viewBox="0 0 24 24"><path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"/></svg>'+pctTxt+'</span><div class="ctxc">'+md(d)+gt(d)+st(d)+
(d.pct==null?plain("◐ 上下文","—"):row("◐","上下文",d.pct,"<u>"+d.pct+"%</u> ("+K(d.used)+"/"+K(d.win)+(d.win_estimated?" 估算":"")+")",1))+quo+cmpHtml(d)+"</div>";
if(r._h!==h){r._h=h;r.innerHTML=h}
r.setAttribute("aria-label",d.pct==null?"上下文 —":"上下文已用 "+d.pct+"%")}
hooks.push(function(d){if("ring" in d)ring(d.ring)});
hooks.push(function(d){if("status_line" in d)modelbar(d.status_line)});
mounts.push(function(){var r=$("ctxr");cmpArm=false;cmpBusy=false;clearTimeout(cmpT);if(!r)return;r._h="";try{var d=JSON.parse(r.dataset.d||"null");ring(d)}catch(e){ring(null)}
r.addEventListener("click",function(e){var b=e&&e.target&&e.target.closest?e.target.closest("[data-ctx-cmp]"):null;
if(b){if(e.stopPropagation)e.stopPropagation();cmpClick();return}
if(e&&e.target&&e.target.closest&&e.target.closest(".ctxc"))return;
var on=r.classList.toggle("open");if(!on)cmpReset()})});
mounts.push(function(){var b=$("modelbar");if(!b)return;try{modelbar(JSON.parse(b.dataset.statusLine||"null"))}catch(e){modelbar(null)}});
document.addEventListener("click",function(e){var r=$("ctxr");if(r&&!e.target.closest("#ctxr")){r.classList.remove("open");cmpReset()}});"""
