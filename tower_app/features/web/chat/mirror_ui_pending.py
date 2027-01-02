"""会话页待发列表：「在等你」批准 / 选字引用 / 点右栏任务先加入列表，主输入框上方一行一条，点发送时和输入框文字合成一条消息一次发出。
并进 mirror_sessions_ui.JS 的闭包（共用 c/P/f/t/mounts/hooks，和 awbtn 的 awLatest/awStates/awRefresh、chat 的 ready 联动）。
按会话存 localStorage（tn-pend-<pane>）；「在等你」清单更新后，同一句还在的条目跟到新编号，不在了的标「已失效」，保留、不随发送、由用户自己删，以后也不复活。"""
from tower_app.features.web.chat.mirror_ui_pendpop import POP_CSS, POP_JS

LIST_CSS = """.pdlist[hidden]{display:none}
.pdlist{--pdh:34px;display:flex;flex-direction:column;gap:4px;margin:4px __COL__ 0;max-height:min(calc(4*(var(--pdh) + 4px)),32dvh);overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}
.pdi{flex:none;display:flex;align-items:center;min-height:var(--pdh);border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--mute)}
.pdm{flex:1;min-width:0;display:flex;align-items:center;gap:8px;min-height:var(--pdh);padding:0 4px 0 10px;border:0;background:none;color:inherit;text-align:left;font-size:13px}
.pdic{flex:none;display:inline-flex;align-items:center;gap:4px;max-width:12em;color:var(--faint);white-space:nowrap}
.pdsv{flex:none;display:inline-flex}.pdsv svg{width:14px;height:14px;display:block}.pdsl{min-width:0;overflow:hidden;text-overflow:ellipsis}
.pdt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pdtag{flex:none;padding:0 7px;border:1px solid var(--line);border-radius:999px;background:var(--sunk);color:var(--mute);font-size:11px;line-height:1.7}
.pdx{flex:none;width:34px;height:var(--pdh);border:0;background:none;color:var(--faint);font-size:18px;line-height:1}
.pdi.stale{opacity:.55}.pdi.stale .pdt{text-decoration:line-through}
.awbtn-controls button.awbtn-undo::before{content:"\\00a0\\00a0✕ ";color:var(--faint)}
@media(pointer:coarse){.pdlist{--pdh:40px}.pdx{width:44px}}"""

LIST_JS = r"""
// ---- 待发列表：条目 {id,kind:"aw"|"quote"|"task",text,reply,[bid,n,head,live]}，按会话存 localStorage ----
var pdMem={},pdBox=null;  // 小条上的字样与图标都从这里取：图标和引用一样走 Lucide 原样路径（不靠 emoji，各端字形一致）
// 图标全是 Lucide（ISC）原样路径：awaiting=hourglass，task=list-todo，chat=message-square，doc=book-open
var PD_SV='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">',
PD_ICON={
aw:PD_SV+'<path d="M5 22h14"/><path d="M5 2h14"/><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"/><path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"/></svg>',
task:PD_SV+'<path d="M13 5h8"/><path d="M13 12h8"/><path d="M13 19h8"/><path d="m3 17 2 2 4-4"/><rect x="3" y="4" width="6" height="6" rx="1"/></svg>',
chat:PD_SV+'<path d="M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z"/></svg>',
doc:PD_SV+'<path d="M12 5v16"/><path d="M20.001 19A2 2 0 0022 17V5a2 2 0 00-1.999-2L16 3.002A5 5 0 0012 5a5 5 0 00-4-2H4a2 2 0 00-2 2v12a2 2 0 001.999 2H8a5 5 0 014 2 5 5 0 014-2z"/></svg>'},
PD_DOC=/^\[讲解页《([^\n]*?)》\]\n/;
function pdSrc(x){var m=PD_DOC.exec(x.text),k=x.src==="doc"||x.src==="chat"?x.src:(m?"doc":"chat");return{k:k,doc:k==="doc"?(typeof x.doc==="string"&&x.doc?x.doc:(m?m[1]:"")):"",text:k==="doc"&&m?x.text.slice(m[0].length):x.text}}  // 旧数据没有 src：正文带「[讲解页《…》]」前缀的算讲解页，其余算会话
function pdOk(x){return !!x&&typeof x.id==="string"&&(x.kind==="aw"||x.kind==="quote"||x.kind==="task")&&typeof x.text==="string"&&typeof x.reply==="string"}
function pdKey(){var topic=typeof scTopic==="function"&&scTopic();return "tn-pend-"+P+(topic?":topic:"+topic.identity+":"+topic.key:"")}
function pdItems(){var key=pdKey();if(!pdMem[key]){var a=[];try{a=JSON.parse(localStorage.getItem(key)||"[]")}catch(e){}pdMem[key]=Array.isArray(a)?a.filter(pdOk):[]}return pdMem[key]}
function pdSave(){var key=pdKey(),a=pdMem[key];try{a.length?localStorage.setItem(key,JSON.stringify(a)):localStorage.removeItem(key)}catch(e){}}
function pdStale(x){var b=x.kind==="aw"&&awLatest();return !!b&&b.dataset.id!==x.bid}  // 最新一条回复已不是出题那条
// 清单更新了：同一句还在的跟过去；新清单里没有的、或新那条已经另外选过的，留在原处算已失效，live 清掉不再跟——以后再出现同样一句可能是另一件事。
// 题头写着「上一份清单」的，是用户看着它不在了还要回的，一直有效。页面上找不到出题那条回复就先不动：切回会话时先画的是缓存的旧页，拿它判会判错
function pdFollow(){var xs=pdItems(),taken={},moved=false,out=xs.slice(),i,x,y;if(typeof awNow!=="function")return;var on=awBubbles().map(function(b){return b.dataset.id});
xs.forEach(function(x){if(x.kind==="aw"&&!pdStale(x))taken[x.n]=1});
for(i=xs.length-1;i>=0;i--){x=xs[i];if(x.kind!=="aw"||!x.live||!pdStale(x)||on.indexOf(x.bid)<0)continue;y=awNow(x);moved=true;
if(taken[y.n]||!AW_OLD.test(x.head)&&(y.gone||awDropped(x))){out[i]=Object.assign({},x,{live:0});continue}
taken[y.n]=1;out[i]=Object.assign({},x,{bid:y.bid,n:y.n,head:y.head,text:y.text})}
if(moved)pdSet(out)}
function pdSendable(){return pdItems().filter(function(x){return !pdStale(x)})}
function pdPick(){return pdSendable()}
function pdCount(){return pdSendable().length}
function pdFind(bid,n){return pdItems().find(function(x){return x.kind==="aw"&&x.bid===bid&&x.n===String(n)})||null}
function pdQuoteBlock(s){return s.replace(/\r\n?/g,"\n").split("\n").map(function(l){return "> "+l}).join("\n")}
// 合成：每块首行带来源前缀〔等你〕/〔引用〕/〔任务〕；在等你的条目每条一行放最前，其次引用/任务（带批复），主输入框文字放最后；块之间空一行
function pdBlock(x){return x.kind==="task"?"〔任务〕"+x.text:"〔引用〕\n"+pdQuoteBlock(x.text)}
function pdCompose(xs,main){var aw=[],out=[];main=(main||"").trim();
xs.forEach(function(x){if(x.kind==="aw")aw.push("〔等你〕"+x.head+x.reply);else out.push(pdBlock(x)+(x.reply?"\n\n"+x.reply:""))});
if(aw.length)out.unshift(aw.join("\n"));if(main)out.push(main);return out.join("\n\n")}
function pdSet(a){pdItems();pdMem[pdKey()]=a;pdSave();pdRender();awRefresh();ready()}
function pdId(){return "pd"+Date.now().toString(36)+Math.random().toString(36).slice(2,7)}
function pdAddAw(bid,n,head,text,reply){pdSet(pdItems().filter(function(x){return !(x.kind==="aw"&&x.bid===bid&&x.n===String(n))}).concat([{id:pdId(),kind:"aw",bid:bid,n:String(n),head:head,text:text,reply:reply,live:1}]))}
function pdAddQuote(text,reply,from){var o={id:pdId(),kind:"quote",text:text,reply:reply,src:from&&from.src==="doc"?"doc":"chat"};if(o.src==="doc")o.doc=String(from.doc||"");pdSet(pdItems().concat([o]))}
function pdAddTask(text){text=(text||"").replace(/\s+/g," ").trim();if(!text||pdItems().some(function(x){return x.kind==="task"&&x.text===text}))return;pdSet(pdItems().concat([{id:pdId(),kind:"task",text:text,reply:""}]))}  // 同一任务不重复加
function pdUpdate(id,reply){pdSet(pdItems().map(function(x){return x.id===id?Object.assign({},x,{reply:reply}):x}))}
function pdRemove(id){pdSet(pdItems().filter(function(x){return x.id!==id}))}
function pdSent(xs){var ids=xs.map(function(x){return x.id});  // 已随消息发出：删掉，「在等你」那行改显「已发」
xs.forEach(function(x){if(x.kind==="aw")awStates[JSON.stringify([P,x.bid,x.n])]={pending:false,message:x.head+x.reply}});
pdSet(pdItems().filter(function(x){return ids.indexOf(x.id)<0}))}
function pdEl(tag,cls,text){var x=document.createElement(tag);x.className=cls;if(text)x.textContent=text;return x}
function pdEdit(id,anchor){var x=pdItems().find(function(y){return y.id===id});if(!x)return;
pdOpen({quote:x.kind==="quote"?pdSrc(x).text:x.text,value:x.reply,must:x.kind==="aw",anchor:anchor.getBoundingClientRect(),onOk:function(v){pdUpdate(id,v)}})}
function pdIcon(x){var s=x.kind==="quote"?pdSrc(x):null,e=pdEl("span","pdic"),i=pdEl("span","pdsv"),lb=x.kind==="task"?"任务":x.kind==="aw"?"等你":s.k==="doc"?"讲解页"+(s.doc?"·"+s.doc:""):"会话";
i.innerHTML=PD_ICON[s?s.k:x.kind]||"";e.appendChild(i);e.appendChild(pdEl("span","pdsl",lb));return e}
function pdRow(x){var st=pdStale(x),r=pdEl("div","pdi"+(st?" stale":"")),m=pdEl("button","pdm"),d=pdEl("button","pdx","×"),sc=x.kind==="quote"?pdSrc(x):null,body=sc?sc.text:x.text;
m.type=d.type="button";m.title=(x.reply?"批复："+x.reply+"\n":"")+(sc?"来源："+(sc.k==="doc"?"讲解页"+(sc.doc?"《"+sc.doc+"》":""):"会话")+"\n":"")+(x.kind==="task"?"任务：":"引用：")+body+(st?"\n这条在等你的卡片已更新，不会随本次发送，可删除":"");
var tk=x.kind==="task",tx=body.replace(/\s+/g," ").trim().slice(0,300);m.appendChild(pdIcon(x));m.appendChild(pdEl("span","pdt",tk?tx:"“"+tx+"”"));
if(st||x.reply)m.appendChild(pdEl("span","pdtag",st?"已失效":"有回复"));
m.addEventListener("click",function(){pdEdit(x.id,m)});d.setAttribute("aria-label","删除这条");d.addEventListener("click",function(){pdRemove(x.id)});
r.appendChild(m);r.appendChild(d);return r}
function pdRender(){var b=pdBox;if(!b||!b.isConnected)return;var xs=pdItems(),sig=JSON.stringify(xs.map(function(x){return[x.id,x.text,x.reply,pdStale(x)]}));
if(sig===b._sig)return;b._sig=sig;var was=gap()<=80;b.textContent="";b.hidden=!xs.length;xs.forEach(function(x){b.appendChild(pdRow(x))});if(was)down(false)}
// 外部（左侧讲解页阅读区）往待发列表加批注：同一条路，发送时和输入框文字合成一条消息；src 是讲解页标题，写进引用首行让会话知道出处
window.tnComposer={can:function(){return !!(t&&t.isConnected&&!t.disabled&&!t.readOnly)},
insert:function(text){text=(text||"").replace(/\r\n?/g,"\n").trim();if(!text||!window.tnComposer.can())return false;
var v=t.value,a=typeof t.selectionStart==="number"?t.selectionStart:v.length,b=typeof t.selectionEnd==="number"?t.selectionEnd:a,pre=v.slice(0,a),s=(pre&&!/\s$/.test(pre)?"\n":"")+text+" ";
t.value=pre+s+v.slice(b);try{t.setSelectionRange((pre+s).length,(pre+s).length)}catch(e){}t.dispatchEvent(new Event("input",{bubbles:true}));t.focus();return true},
addQuote:function(text,note,src){text=(text||"").replace(/\r\n?/g,"\n").trim();if(!text||!window.tnComposer.can())return false;pdAddQuote((src?"[讲解页《"+src+"》]\n":"")+text,(note||"").trim(),{src:"doc",doc:src||""});return true}};
mounts.push(function(){if(!f)return;
if(!pdBox||!pdBox.isConnected||pdBox.parentNode!==f.parentNode){pdBox=pdEl("div","pdlist");pdBox.hidden=true;f.parentNode.insertBefore(pdBox,f)}
pdBox._sig="";pdFollow();pdRender();ready()});
hooks.push(function(){pdFollow();pdRender()});
"""

PEND_CSS = LIST_CSS + "\n" + POP_CSS
PEND_JS = POP_JS + LIST_JS
