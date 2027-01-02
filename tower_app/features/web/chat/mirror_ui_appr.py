"""mirror_ui_appr.py — 对话页的「等确认」卡片（方案 A 样式）：标题、说明、命令块、纵向大按钮。
数据来自 mirror_approve.card（q / opts，认得出格式时多 tool / cmd / ask）；按钮仍只发数字（choose(n) 在 mirror_ui_chat）。
提问（free）的最后一项是输入框，写自己的回答；选好的、写好的记在 apOwn，卡片重画或没交上去都还在。
APPR_JS 并进 mirror_sessions_ui.JS 的闭包（共用 ap / choose / hooks）。.ab 也被停止确认（.cfm）用。"""

APPR_CSS = r""".appr{margin:8px __COL__ 8px;border:1px solid var(--line);border-radius:16px;background:var(--card);box-shadow:0 4px 18px rgba(0,0,0,.07);overflow:hidden auto}
.appr .ah{display:flex;align-items:center;gap:8px;padding:13px 16px 6px}.appr .ah b{font-size:15px;font-weight:600}.appr .ah .ic{width:18px;height:18px;color:var(--wait)}
.appr .ad{padding:0 16px 8px;color:var(--mute);font-size:13px;overflow-wrap:anywhere}
.aq{margin:0 14px 10px;padding:10px 12px;border-radius:10px;background:var(--code);border:1px solid var(--line);font:12.5px/1.55 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere;max-height:30vh;overflow-y:auto;overscroll-behavior:contain}
.abs{display:flex;flex-direction:column;gap:6px;padding:0 14px 14px}
.ab{display:flex;align-items:center;justify-content:center;gap:10px;width:100%;min-height:44px;margin:0;padding:9px 14px;border:1px solid var(--line);border-radius:10px;background:none;color:var(--fg);font-size:14px;line-height:1.4;text-align:center;overflow-wrap:anywhere;transition:background .12s,border-color .12s}
.ab:hover:not(:disabled){background:var(--code);border-color:var(--mute)}
.ab[data-n]{justify-content:flex-start;text-align:left}
.ab[data-n]::before{content:attr(data-n);flex:none;width:20px;height:20px;border-radius:6px;background:var(--code);color:var(--mute);font:600 12px var(--mono);line-height:20px;text-align:center}
.ab .od{display:block;margin-top:2px;font-size:12px;line-height:1.4;color:var(--mute)}.ab.pri .od{color:inherit;opacity:.8}
.ab.on{border-color:var(--acc);box-shadow:inset 0 0 0 1px var(--acc);font-weight:600}
.ab.pri{background:var(--acc);color:var(--acc-fg);border-color:var(--acc);font-weight:600}.ab.pri:hover:not(:disabled){background:var(--acc);opacity:.92}.ab.pri[data-n]::before{background:rgba(255,255,255,.18);color:var(--acc-fg)}
.ab.ghost{border-color:transparent;color:var(--mute)}.ab.sec{color:var(--mute)}.ab:disabled{opacity:.45}
.own{display:flex;align-items:flex-end;gap:6px;padding:2px 2px 2px 14px;border:1px solid var(--line);border-radius:12px;background:var(--bg)}
.own:focus-within,.own.on{border-color:var(--acc)}.own.on{box-shadow:inset 0 0 0 1px var(--acc)}
.own textarea{flex:1;min-width:0;scroll-margin:16px;height:40px;max-height:132px;margin:0;padding:9px 0;border:0;outline:0;resize:none;background:none;color:var(--fg);font:inherit;font-size:16px;line-height:22px}
.own textarea::placeholder{color:var(--mute);opacity:1}
.abs:has(>.own.on .ab)>.ab.pri{background:transparent;border-color:var(--line);color:var(--fg)}  /* 自己写了，实心主按钮只留「发送」 */
.abs:has(>.own.on .ab)>.ab.pri[data-n]::before{background:var(--code);color:var(--mute)}
.own .ab{flex:none;width:auto;min-height:40px;padding:0 16px;border-radius:10px;white-space:nowrap}
@media (min-width:900px){.own textarea{font-size:14.5px}}
body.kb:has(.own textarea:focus) .say{display:none}  /* 手机键盘弹起时地方小，先把下面的回复框让出来 */"""

APPR_JS = r"""
function apKeep(a,n){var k=P+"|"+(a.id||a.q);if(apOwn.k!==k)apOwn={k:k,i:0,st:[],tx:[]};while(apOwn.st.length<n){apOwn.st.push([]);apOwn.tx.push("")}return apOwn}
if(typeof visualViewport!=="undefined"&&visualViewport)visualViewport.addEventListener("resize",function(){setTimeout(function(){var x=document.activeElement;if(x&&x.closest&&x.closest(".own"))x.scrollIntoView({block:"nearest"})},60)});  // 手机键盘弹起、收起后，正在写的那格要露在外面
function ownBox(v,ph,input,enter){var w=el("div","own"+(v.trim()?" on":"")),x=el("textarea","");x.rows=1;x.maxLength=1000;x.value=v;x.placeholder=ph;x.setAttribute("aria-label",ph);
function fit(){x.style.height="";if(x.scrollHeight>40)x.style.height=Math.min(x.scrollHeight,132)+"px"}
x.oninput=function(){w.className="own"+(x.value.trim()?" on":"");fit();input(x.value)};
x.onkeydown=function(e){if(e.key==="Enter"&&!e.shiftKey&&!e.altKey&&!e.isComposing&&e.keyCode!==229&&!matchMedia("(pointer:coarse)").matches){e.preventDefault();enter()}};
if(v)setTimeout(fit,0);w.appendChild(x);w.set=function(s){x.value=s;w.className="own"+(s.trim()?" on":"");fit()};return w}
function wiz(a){var qs=a.qs||[{q:a.q,multi:true,opts:a.opts,free:a.free}],K=apKeep(a,qs.length),st=K.st,tx=K.tx,box=el("div","wz");if(K.i>=qs.length)K.i=0;ap.appendChild(box);
function draw(){box.textContent="";var i=K.i,Q=qs[i],last=i===qs.length-1,bts=[],own=null;
if(qs.length>1)box.appendChild(el("div","ad","第 "+(i+1)+" / "+qs.length+" 题"+(Q.multi?"（可多选）":"（单选）")));else box.appendChild(el("div","ad","可多选"));
box.appendChild(el("div","aq",Q.q));var bs=el("div","abs"),go=el("button","ab pri","");go.type="button";
function sync(){var n=st.reduce(function(s,x){return s+x.length},0)+tx.filter(function(x){return x.trim()}).length;
bts.forEach(function(b){var on=st[i].indexOf(b.o.n)>=0;b.b.className="ab"+(on?" on":"");b.s.textContent=(on?"✔ ":"")+b.o.t;if(b.o.d)b.s.appendChild(el("small","od",b.o.d))});
go.textContent=last?"提交（已选 "+n+"）":"下一题";go.disabled=!st[i].length&&!tx[i].trim()}
Q.opts.forEach(function(o){var b=el("button","ab",""),s=el("span","");b.type="button";b.appendChild(s);bts.push({b:b,s:s,o:o});
b.onclick=function(){var k=st[i].indexOf(o.n);if(!Q.multi){st[i]=[o.n];if(own&&tx[i]){tx[i]="";own.set("")}}else if(k>=0)st[i].splice(k,1);else st[i].push(o.n);sync()};bs.appendChild(b)});
go.onclick=function(){if(go.disabled)return;if(!last){K.i++;draw();return}var q=qs[0].q.slice(0,200);
pick(tx.some(function(x){return x.trim()})?{answers:st,texts:tx,q:q}:qs.length>1?{answers:st,q:q}:{multi:st[0],q:q})};
if(Q.free){own=ownBox(tx[i],Q.multi?"还有别的，自己写…":"都不合适，自己写…",function(v){tx[i]=v;if(!Q.multi&&v.trim())st[i]=[];sync()},function(){go.onclick()});bs.appendChild(own)}
bs.appendChild(go);if(i>0){var bk=el("button","ab ghost","上一题");bk.type="button";bk.onclick=function(){K.i--;draw()};bs.appendChild(bk)}box.appendChild(bs);sync()}draw()}
function ownOne(a){var K=apKeep(a,1),go=el("button","ab pri","发送");go.type="button";
go.onclick=function(){if(!go.disabled)pick({answers:[[]],texts:[K.tx[0]],q:a.q.slice(0,200)})};go.disabled=!K.tx[0].trim();
var w=ownBox(K.tx[0],"都不合适，自己写…",function(v){K.tx[0]=v;go.disabled=!v.trim()},function(){go.onclick()});w.appendChild(go);return w}
function el(t,k,x){var e=document.createElement(t);e.className=k;if(x!=null)e.textContent=x;return e}
function appr(a){if(!ap)return;var k=a?JSON.stringify(a):"";if(k===ap.dataset.k)return;var fresh=!ap.dataset.k&&k;ap.dataset.k=k;ap.textContent="";apMark(!!a);if(!a)return;
if(fresh&&navigator.vibrate)try{navigator.vibrate(40)}catch(e){}
var h=el("div","ah");h.innerHTML='<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z"/></svg>';
h.appendChild(el("b","",a.cmd?(a.tool==="Bash"?"要运行这条命令吗？":"要允许这个操作吗？（"+a.tool+"）"):a.review?"选择题待提交":"等你确认"));ap.appendChild(h);
if(!a.opts.length){if(a.q)ap.appendChild(el("div","aq",a.q));ap.appendChild(el("div","ad",a.msg||"会话在等确认，到 Mac 上处理"));return}
if(a.multi||(a.qs&&a.qs.some(function(x){return x.multi}))){if(a.cur){ap.appendChild(el("div","ad","这组题已答了一部分，到 Mac 上处理"));return}wiz(a);return}
if(a.cmd&&a.ask)ap.appendChild(el("div","ad",a.ask));
var q=el("div","aq",a.cmd||a.q);ap.appendChild(q);if(!a.cmd)q.scrollTop=q.scrollHeight;
var bs=el("div","abs");a.opts.forEach(function(o,i){if(o.type&&a.free){bs.appendChild(ownOne(a));return}var b=el("button","ab"+(i===0?" pri":o.no?" ghost":""),a.review?(o.n===1?"提交":"取消"):o.t);b.type="button";if(o.n!=null)b.setAttribute("data-n",String(o.n));if(o.d){b.textContent="";var sp=el("span","",o.t);sp.appendChild(el("small","od",o.d));b.appendChild(sp)}
b.onclick=function(){if(o.type){note.textContent="这个选项要打字，请到终端里写";return}choose(o.n)};bs.appendChild(b)});ap.appendChild(bs)}"""
