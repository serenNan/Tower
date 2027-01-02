"""mirror_annot.py — 阅读视图（/docs/r）的讲解页批注：前端脚本 JS 和样式 CSS（给 mirror_docs_ui 用）。
在同源 iframe 里选字 -> 浮动「批注」按钮 -> 写意见 -> 存服务端（POST /annot，见 mirror_annot_api）。原文用 <mark> 标在 iframe 的 DOM 里
（只改运行时 DOM，不写原 html 文件）；每次重画都先清掉再按原文文字重新定位，所以讲解页改版后能自己找回，找不到的标「原文已变」照样留着。
三种状态：草稿黄色高亮；已交给橙色描边带「等改」；已完成只在正文留个绿点，高亮撤掉。
底部栏「批注 N 条 · 交给会话」（只算草稿）+「已交给 M」「已完成 K」；预览里逐条改/删/定位，确认后经 /s/<pane>/send 一条消息发出，再把这些草稿标成已交给。
入口 window.Annot.attach({fr, key, pane, sess, cli})，由 mirror_docs_js 在 iframe load 后调。纯函数（定位、消息格式）见 mirror_annot_pure。"""
from tower_plugins.docs.mirror_annot_pure import JS as PURE

MAIN = r"""
(function(){
var A={key:"",name:"",pane:"",sess:"",cli:"",items:[],fr:null,cur:null,view:null},enc=encodeURIComponent,MAXT=600,MAXMSG=12000,tm=0;
function $(i){return document.getElementById(i)}
function E(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function tok(){return document.body.dataset.csrf||""}
function doc(){try{return A.fr&&A.fr.contentDocument}catch(e){return null}}
function api(b){b.doc=A.key;return fetch("/annot",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok()},body:JSON.stringify(b)}).then(function(r){return r.text().then(function(t){if(!r.ok)throw new Error(t||"失败");A.items=JSON.parse(t).items;paint();bar()})})}
function toast(s){var t=$("an-toast");if(!t){t=document.createElement("div");t.id="an-toast";t.className="an-toast";document.body.appendChild(t)}t.textContent=s;t.hidden=false;clearTimeout(tm);tm=setTimeout(function(){t.hidden=true},2600)}
function isD(x){return x.kind==="decide"}
function by(k){return A.items.filter(function(x){return x.state===k})}
var DCSS='mark.an-mk{background:rgba(250,204,21,.5);color:inherit;border-radius:2px;padding:0;cursor:pointer}mark.an-mk.st-sent{background:none;outline:0;text-decoration:underline 2px #f97316;text-underline-offset:3px}button mark.an-mk,a[role=button] mark.an-mk,[role=button] mark.an-mk,summary mark.an-mk{background:none!important;outline:0!important;text-decoration:none!important}'+
'.an-n{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;margin:0 2px;padding:0 5px;border-radius:9px;background:#b45309;color:#fff;font:700 11px/1 -apple-system,sans-serif;vertical-align:text-top;cursor:pointer;white-space:nowrap}'+
'.an-n.st-sent{background:#ea580c}.an-dot{display:inline-block;position:relative;width:10px;height:10px;margin:0 3px;border-radius:50%;background:#16a34a;vertical-align:middle;cursor:pointer}.an-dot::after{content:"";position:absolute;inset:-10px}';
function textNodes(d){var w=d.createTreeWalker(d.body,NodeFilter.SHOW_TEXT,null),a=[],n,p;while(n=w.nextNode()){p=n.parentNode.nodeName;if(p!=="SCRIPT"&&p!=="STYLE"&&p!=="NOSCRIPT"&&p!=="TEXTAREA"&&!n.parentNode.closest(".dc-card,.dv-ui,del.dv"))a.push(n)}return a}
function clear(d){[].slice.call(d.querySelectorAll("mark.an-mk")).forEach(function(m){var p=m.parentNode;while(m.firstChild)p.insertBefore(m.firstChild,m);p.removeChild(m)});
[].slice.call(d.querySelectorAll(".an-n,.an-dot")).forEach(function(x){x.parentNode.removeChild(x)});d.body.normalize()}
function badge(d,it){var b=d.createElement("span");b.className="an-n st-"+it.state;b.dataset.aid=it.id;b.textContent=it.state==="sent"?it.id+" · 等改":it.id;return b}
function wrap(d,r,it){var s=r.startContainer,e=r.endContainer;if(s.nodeType!==3||e.nodeType!==3)return;
if(r.endOffset<e.length)e.splitText(r.endOffset);if(r.startOffset>0){s=s.splitText(r.startOffset);r.setStart(s,0)}
var w=d.createTreeWalker(r.commonAncestorContainer.nodeType===3?r.commonAncestorContainer.parentNode:r.commonAncestorContainer,NodeFilter.SHOW_TEXT,null),ns=[],n,first=true;
while(n=w.nextNode())if(r.intersectsNode(n)&&/\S/.test(n.data)&&n.parentNode.nodeName!=="SCRIPT"&&n.parentNode.nodeName!=="STYLE"&&!n.parentNode.closest("del.dv"))ns.push(n);
ns.forEach(function(t){var m=d.createElement("mark");m.className="an-mk st-"+it.state;m.dataset.aid=it.id;m.title=it.note;t.parentNode.insertBefore(m,t);m.appendChild(t);if(first){m.parentNode.insertBefore(badge(d,it),m);first=false}})}
function paint(){var d=doc();if(!d||!d.body)return;if(!d.getElementById("an-css")){var st=d.createElement("style");st.id="an-css";st.textContent=DCSS;d.head.appendChild(st)}
clear(d);var ns=textNodes(d),ix=anIndex(ns.map(function(n){return n.data})),jobs=[];
A.items.forEach(function(it){if(it.kind==="decide")return;var f=anFind(ix,it.text,it.pos||0);it.lost=!f;if(!f)return;var r=d.createRange();r.setStart(ns[f.si],f.so);r.setEnd(ns[f.ei],f.eo);jobs.push({it:it,r:r})});
if(window.Decide)Decide.paint();
jobs.forEach(function(j){try{if(j.it.state==="done"){var s=d.createElement("span");s.className="an-dot";s.dataset.aid=j.it.id;s.title="已完成："+j.it.note;j.r.collapse(true);j.r.insertNode(s)}else wrap(d,j.r,j.it)}catch(e){}})}
function posOf(d,r){var c=r.startContainer;if(c.nodeType!==3)return 0;var ns=textNodes(d),k=ns.indexOf(c);if(k<0)return 0;var ix=anIndex(ns.map(function(n){return n.data}));
for(var i=0;i<ix.map.length;i++){if(ix.map[i][0]>k||(ix.map[i][0]===k&&ix.map[i][1]>=r.startOffset))return i}return 0}
function fab(){var b=$("an-fab");if(!b){b=document.createElement("button");b.id="an-fab";b.type="button";b.className="an-fab";b.textContent="批注";b.hidden=true;b.dataset.an="fab";
b.addEventListener("mousedown",function(e){e.preventDefault()});b.addEventListener("touchstart",function(e){e.preventDefault();b.click()},{passive:false});document.body.appendChild(b)}return b}
function fabUpd(){var b=fab(),d=doc(),s=d&&d.getSelection&&d.getSelection();if(!s||s.isCollapsed||!s.rangeCount||!anStrip(s.toString())||!A.fr||!A.fr.isConnected){b.hidden=true;return}
var r=s.getRangeAt(0),rc=r.getBoundingClientRect(),fr=A.fr.getBoundingClientRect();A.cur={text:s.toString().replace(/\s+/g," ").trim().slice(0,MAXT).trim(),pos:posOf(d,r)};
b.hidden=false;var x=Math.min(Math.max(fr.left+rc.left+rc.width/2-36,8),innerWidth-92),y=Math.min(fr.top+rc.bottom+26,innerHeight-170);b.style.left=x+"px";b.style.top=Math.max(y,8)+"px"}
var ft=0;function fabSoon(){clearTimeout(ft);ft=setTimeout(fabUpd,120)}
function fabHide(){clearTimeout(ft);var b=$("an-fab");if(b)b.hidden=true}  // 失焦/点别处：iframe 里的选区还亮着，钮得立刻收（A.cur 留着，已点开的编辑面板不受影响）
document.addEventListener("pointerdown",function(e){if(!(e.target.closest&&e.target.closest("#an-fab")))fabHide()},true);window.addEventListener("blur",fabHide);
function bar(){var b=$("anbar");if(!b)return;var dx=by("draft"),dr=dx.length,nd=dx.filter(isD).length,se=by("sent").length,dn=by("done").length;b.hidden=false;
b.innerHTML=(dr?'<button type="button" class="an-main" data-an="view" data-k="preview">拍板 '+nd+" · 批注 "+(dr-nd)+" · 交给会话</button>":'<span class="an-hint">✎ 长按选中文字，点浮出的「批注」</span>')+(se?'<button type="button" data-an="view" data-k="sent">已交给 '+se+"</button>":"")+(dn?'<button type="button" data-an="view" data-k="done">已完成 '+dn+"</button>":"")}
function find(id){return A.items.find(function(x){return x.id===+id})}
var LB={draft:"草稿",sent:"已交给 · 等改",done:"已完成 ✓"};
function row(it,acts){return'<li class="an-r st-'+it.state+'"><div class="an-q"><b class="an-id">'+it.id+"</b><span>"+E(anClip(it.text,80))+"</span>"+(it.lost?'<i class="an-lost">原文已变</i>':"")+"</div><p>"+E(it.note)+"</p><div class=\"an-ra\"><small>"+LB[it.state]+"</small>"+acts+"</div></li>"}
function drow(it,acts){var a=[it.pick,it.note&&(it.pick?"补充：":"")+it.note].filter(Boolean).join("；");return'<li class="an-r st-'+it.state+'"><div class="an-q"><b class="an-id">'+it.id+"</b><span>❓ "+E(anClip(it.text,80))+"</span></div><p>"+E(a)+'</p><div class="an-ra"><small>'+LB[it.state]+"</small>"+acts+"</div></li>"}
function btn(a,id,t,c){return'<button type="button" class="'+(c||"")+'" data-an="'+a+'" data-id="'+id+'">'+t+"</button>"}
function listView(k){var xs=by(k==="preview"?"draft":k).sort(function(a,b){return isD(b)-isD(a)}),t={preview:"待交给会话的拍板和批注",sent:"已交给，等会话改",done:"已完成"}[k],h="<h4>"+t+"</h4><ul>";
xs.forEach(function(it){h+=(isD(it)?drow:row)(it,(it.lost?"":btn("go",it.id,isD(it)&&k==="preview"?"编辑":"定位"))+(k==="preview"?(isD(it)?"":btn("edit",it.id,"编辑"))+btn("del",it.id,"删除","dng"):k==="sent"?btn("fin",it.id,"标已完成"):btn("reo",it.id,"重新打开")))});
h+="</ul>";if(k==="preview"){h+='<div class="an-btns">'+(A.pane?"":'<small class="an-hint">这份讲解页没有对应的会话，只能先存着</small>')+'<button type="button" data-an="x">关闭</button><button type="button" class="pri" data-an="send"'+(A.pane&&xs.length?"":" disabled")+">确认并发送 "+xs.length+" 条</button></div>"}
else h+='<div class="an-btns"><button type="button" data-an="x">关闭</button></div>';return h}
function editView(v){var it=v.it,q=it?it.text:A.cur.text,ro=it&&it.state!=="draft";
var h="<h4>"+(it?"批注 "+it.id+" · "+LB[it.state]:"写批注")+'</h4><blockquote class="an-bq">'+E(anClip(q,200))+(it&&it.lost?'<i class="an-lost">原文已变</i>':"")+'</blockquote><textarea id="an-ta" rows="4" maxlength="2000" placeholder="这里要怎么改…"'+(ro?" readonly":"")+">"+E(it?it.note:"")+'</textarea><div class="an-btns">';
if(it&&it.state==="draft")h+=btn("del",it.id,"删除","dng");if(it&&it.state!=="done")h+=btn("fin",it.id,"标已完成");if(it&&it.state==="done")h+=btn("reo",it.id,"重新打开");
return h+'<span class="sp"></span><button type="button" data-an="back">'+(ro?"关闭":"取消")+"</button>"+(ro?"":'<button type="button" class="pri" data-an="save">保存</button>')+"</div>"}
function doneView(){var c=A.view.n;return'<h4>已交给 '+E(A.sess)+"</h4><p class=\"an-ok\">共 "+c+' 条批注发出去了，会话改完会自己标「已完成」。</p><div class="an-btns"><button type="button" data-an="x">留在这里</button>'+(A.pane?'<a class="pri" href="/s/'+enc(A.pane)+'">看对话</a>':"")+"</div>"}
function ov(){var o=$("an-ov");if(!A.view){if(o)o.remove();return}
if(!o){o=document.createElement("div");o.id="an-ov";document.body.appendChild(o)}var v=A.view;
o.innerHTML='<div class="an-scrim" data-an="x"></div><div class="an-sheet">'+(v.k==="edit"?editView(v):v.k==="sent-ok"?doneView():listView(v.k))+'<div class="an-err" id="an-err" hidden></div></div>';
var ta=$("an-ta");if(ta&&!ta.readOnly&&!ta.value)setTimeout(function(){ta.focus()},50)}
function err(s){var e=$("an-err");if(e){e.textContent=s;e.hidden=false}}
function open(v){A.view=v;ov()}
function close(){A.view=null;ov()}
function back(){var b=A.view&&A.view.back;if(b&&by("draft").length)open({k:b});else close()}
function goto(id){var it=find(id);if(it&&isD(it)){close();if(window.Decide&&!Decide.focus(it))toast("页面上已找不到这个拍板位");return}var d=doc(),e=d&&d.querySelector('[data-aid="'+id+'"]');close();if(e)e.scrollIntoView({block:"center",behavior:"smooth"})}
function send(){var xs=by("draft"),m=dcMsg(A.key.split("/").pop(),xs,A.cli),b=document.querySelector('#an-ov [data-an="send"]');if(m.length>MAXMSG)return err("一次发不下，先在预览里删掉几条，分两次发");
b.disabled=true;b.textContent="发送中…";
fetch("/s/"+enc(A.pane)+"/send",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok()},body:JSON.stringify({text:m})}).then(function(r){return r.text().then(function(t){if(!r.ok)throw new Error(t||"发送失败");
return api({op:"send",ids:xs.map(function(x){return x.id})}).catch(function(){toast("已发出，但状态没更新，刷新看看");load()})})}).then(function(){open({k:"sent-ok",n:xs.length})}).catch(function(e){b.disabled=false;b.textContent="确认并发送 "+xs.length+" 条";err("没发出去："+(e.message||"网络不通")+"（批注还在）")})}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-an]");if(!b)return;var a=b.dataset.an,id=b.dataset.id;
if(a==="fab"){if(!A.cur||!A.cur.text)return;var d=doc();try{d.getSelection().removeAllRanges()}catch(x){}b.hidden=true;open({k:"edit",it:null})}
else if(a==="view")open({k:b.dataset.k});else if(a==="x")close();else if(a==="back")back();else if(a==="go")goto(id);else if(a==="send")send();
else if(a==="edit")open({k:"edit",it:find(id),back:"preview"});
else if(a==="save"){var n=$("an-ta").value.trim(),it=A.view.it;if(!n)return err("先写点意见");
(it?api({op:"edit",id:it.id,note:n}):api({op:"add",text:A.cur.text,note:n,pos:A.cur.pos})).then(function(){it?back():close()}).catch(function(x){err(x.message)})}
else if(a==="del"||a==="fin"||a==="reo"){var ed=A.view&&A.view.k==="edit",k=ed?A.view.back:A.view&&A.view.k;
api(a==="fin"?{op:"done",ids:[+id]}:{op:a==="del"?"del":"reopen",id:+id}).then(function(){if(!k||!by(k==="preview"?"draft":k).length)close();else open({k:k})}).catch(function(x){err(x.message)})}});
function hook(d){["mouseup","touchend","keyup","selectionchange"].forEach(function(n){d.addEventListener(n,fabSoon)});
d.defaultView.addEventListener("scroll",fabSoon);d.defaultView.addEventListener("blur",fabHide);
d.addEventListener("click",function(e){var t=e.target.closest&&e.target.closest("[data-aid]");if(!t)return;var s=d.getSelection();if(s&&!s.isCollapsed)return;e.preventDefault();var it=find(t.dataset.aid);if(it)open({k:"edit",it:it})})}
function load(){fetch("/annot?doc="+enc(A.key),{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(d){A.items=d.items||[];A.loaded=true;paint();bar()}).catch(function(){bar()})}
window.Annot={add:function(text,note,box){var d=doc(),n=d&&box&&textNodes(d).find(function(x){return box.contains(x)&&/\S/.test(x.data)});return api({op:"add",text:text,note:note,pos:n?posOf(d,{startContainer:n,startOffset:0}):0})},attach:function(o){var d;try{d=o.fr.contentDocument}catch(e){return}if(!d||!d.body)return;if(d.getElementById("dv-old")){A.fr=null;A.items=[];fab().hidden=true;var ob=$("anbar");if(ob)ob.hidden=true;close();return}  // 翻看旧版：不给批注拍板，免得记到现在这版头上
A.fr=o.fr;A.key=o.key;A.pane=o.pane||"";A.sess=o.sess||"";A.cli=o.cli||"";A.name=o.key.split("/").pop();A.items=[];A.loaded=false;A.cur=null;fab().hidden=true;hook(d);bar();if(window.Decide)Decide.attach({A:A,api:api,doc:doc,E:E,toast:toast,aw:o.aw||""});load()}};
})();
"""

JS = "<script>" + PURE + MAIN + "</script>"

CSS = """.anbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 10px;border-top:1px solid var(--line);background:var(--bg)}
.anbar button,.an-btns button,.an-btns a,.an-ra button{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 16px;border-radius:999px;border:1px solid var(--line);background:var(--card);font-size:14px;font-weight:600;color:var(--fg);text-decoration:none;white-space:nowrap}
.an-ra button{min-height:36px;padding:0 12px;font-size:13px}.anbar .an-main,.an-btns .pri{flex:1;border:0;background:var(--you);color:var(--you-fg,#fff);font-weight:800}.an-btns .pri:disabled{opacity:.4}.an-btns .dng,.an-ra .dng{color:var(--old)}
.an-hint{flex:1;align-self:center;color:var(--faint);font-size:13px}
.an-fab{position:fixed;z-index:40;min-width:72px;min-height:44px;padding:0 18px;border:0;border-radius:999px;background:var(--you);color:var(--you-fg,#fff);font:700 15px var(--sans);box-shadow:0 4px 16px rgba(0,0,0,.3)}
.an-scrim{position:fixed;inset:0;z-index:60;background:rgba(0,0,0,.38)}
.an-sheet{position:fixed;left:0;right:0;bottom:0;z-index:61;max-height:82vh;overflow:auto;background:var(--bg);color:var(--fg);border-radius:18px 18px 0 0;padding:14px 16px calc(14px + env(safe-area-inset-bottom))}
.an-sheet h4{margin:0 0 10px;font-size:16px}.an-sheet ul{margin:0;padding:0;list-style:none}
.an-bq{margin:0 0 10px;padding:8px 12px;border-left:3px solid #eab308;background:var(--sunk);border-radius:6px;font-size:13.5px;color:var(--mute);overflow-wrap:anywhere}
#an-ta{display:block;width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--fg);font:16px/1.5 var(--sans);resize:vertical;outline:0}
.an-btns{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:12px}.an-btns .sp{flex:1}.an-btns .an-hint{flex-basis:100%;color:var(--faint)}
.an-r{padding:10px 0;border-top:1px solid var(--line)}.an-r:first-child{border-top:0}.an-q{display:flex;align-items:baseline;gap:8px;font-size:13.5px;color:var(--mute)}.an-q span{min-width:0;overflow-wrap:anywhere}
.an-id{flex:none;display:inline-flex;align-items:center;justify-content:center;min-width:20px;height:20px;padding:0 5px;border-radius:10px;background:#b45309;color:#fff;font-size:11px}
.st-sent .an-id{background:#ea580c}.st-done .an-id{background:#16a34a}.an-r p{margin:4px 0 6px 28px;font-size:14.5px;overflow-wrap:anywhere;white-space:pre-wrap}
.an-ra{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-left:28px}.an-ra small{flex:1;color:var(--faint);min-width:80px}.st-sent .an-ra small{color:#ea580c}.st-done .an-ra small{color:#16a34a}
.an-lost{flex:none;font-style:normal;font-size:11px;font-weight:700;padding:1px 6px;border-radius:5px;background:var(--waitbg);color:var(--wait)}.an-ok{margin:0;color:var(--mute)}.an-err{margin-top:10px;color:var(--old);font-size:13.5px}
.an-toast{position:fixed;left:50%;bottom:calc(90px + env(safe-area-inset-bottom));transform:translateX(-50%);z-index:70;max-width:86vw;padding:10px 16px;border-radius:12px;background:#000c;color:#fff;font-size:14px}
@media (min-width:900px){.an-sheet{left:50%;right:auto;bottom:auto;top:50%;transform:translate(-50%,-50%);width:min(560px,92vw);border-radius:18px;padding-bottom:16px}}"""
