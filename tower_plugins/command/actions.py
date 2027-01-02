"""指挥页的脚本。内容全在服务端，页面只管画和转达；选项怎么拆沿用会话里「在等你」那一套（awOpts / awLabel / awRecIndex）。"""
import json

from tower_app.features.web.chat.mirror_ui_awbtn import AWBTN_JS
from tower_app.features.web.chat.mirror_ui_awrec import REC_JS
from tower_app.features.web.core import mirror_icons as icons, mirror_ui_ask

OPTS = REC_JS + AWBTN_JS[AWBTN_JS.index("var AWYN="):AWBTN_JS.index("function awHead(")]
ICONS = json.dumps({n: icons.svg(n) for n in ("x", "chevron-down")})

JS = mirror_ui_ask.JS + OPTS + "const IC=" + ICONS + ";\n" + r"""
const $=id=>document.getElementById('cc-'+id), thread=$('thread'), input=$('input');
const KEEP='tower-command', HOLD=3000, MANY=6;
const TONE={wait:'等你',run:'在跑',done:'刚做完',idle:'空闲'};
const STEP={open:'',queued:'排队中',sending:'正在发',sent:'已送到',failed:'没发成',unknown:'没确认',dropped:'没派'};
const STEP_TONE={queued:'wait',sending:'run',sent:'done',failed:'bad',unknown:'bad'};
let state={rows:[],msgs:[],queue:[],online:true}, scope='all', focus=null, loaded=false;
const drafts={}, gone={}, open={}, full={}, picks={}, held={}, drawn=new Map(), more={};
try{const s=JSON.parse(localStorage.getItem(KEEP)||'{}');if(['all','work','personal'].includes(s.scope))scope=s.scope;input.value=s.draft||''}catch{}
const keep=()=>{try{localStorage.setItem(KEEP,JSON.stringify({scope,draft:input.value}))}catch{}};
const rid=()=>'cc-'+Array.from(crypto.getRandomValues(new Uint8Array(12)),b=>b.toString(16).padStart(2,'0')).join('');
const rowOf=key=>state.rows.find(r=>r.key===key);

function el(tag,cls,...kids){const n=document.createElement(tag);if(cls)n.className=cls;for(const k of kids)if(k!=null&&k!==false)n.append(k);return n}
function icon(n,name){n.insertAdjacentHTML('beforeend',IC[name]);return n}
function btn(label,run,cls='',why=''){const b=el('button','cc-b'+(cls?' '+cls:''),label);b.type='button';b.onclick=run;if(why){b.title=why;b.setAttribute('aria-label',why)}return b}
const tag=(text,tone)=>el('span','cc-tag '+(tone||''),text);
const clock=at=>{const d=new Date(at*1000),same=d.toDateString()===new Date().toDateString(),t=String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');return same?t:(d.getMonth()+1)+'月'+d.getDate()+'日 '+t};
function oops(text){const e=$('error');e.textContent=text||'';e.hidden=!text}

async function post(act,data,leaving){
 oops('');
 try{
  const r=await fetch('/command/'+act,{method:'POST',headers:{'Content-Type':'application/json','X-Board-Token':document.body.dataset.csrf},body:JSON.stringify(data),keepalive:!!leaving,signal:AbortSignal.timeout(45000)});
  const raw=await r.text();let d={};try{d=JSON.parse(raw)}catch{}
  if(r.ok)return true;
  oops(d.error||(r.status===403?'页面凭证过期了，刷新一下再试':'没办成，稍后再试'));
 }catch{oops('网络断了，没确认办成没有，先看看下面的记录')}
 finally{refresh()}
 return false;
}

// ---- 拍板：一条会话只问一件，点了就送；问了几件，选好一起送。都留 3 秒可撤回 ----
function reading(ask,q){
 if(ask.blocked)return{q:q.text,opts:q.opts.map(o=>({t:o.t,d:o.d,pick:o.n,rec:/[（(](?:建议|推荐|Recommended)[）)]/i.test(o.t)}))};
 const raw=awStrip(q.text),o=awOpts(raw),os=o.opts.map(awUnmark),lettered=os.length>2||os.some(x=>awBare(x)||/^[A-D][.、）):：\s]/.test(x));
 const labs=os.map((x,i)=>awLabel(x,i,lettered)),rec=labs.length?awRecIndex(raw,o.opts,labs):-1,stem=awStem(o.stem||raw);
 return{q:(o.stem||raw).replace(/^你拍\s*/,''),head:'第'+q.n+'条'+(stem?'「'+stem+'」':'')+'：',opts:labs.map((l,i)=>({t:(l.k?l.k+'. ':'')+l.text,say:l.say,rec:i===rec}))};
}
function chosen(row,q){
 const id=row.key+row.ask.turn+q.key,r=reading(row.ask,q),o=r.opts[picks[id]];
 return o&&{show:o.t,body:o.pick?{key:q.key,pick:o.pick}:{key:q.key,head:r.head,say:o.say}};
}
function decide(row){
 const list=row.ask.asks.map(q=>chosen(row,q)).filter(Boolean),k=row.key+row.ask.turn;
 if(!list.length||held[k])return;
 const job=held[k]={show:list.map(a=>a.show).join('；'),going:false};
 job.run=async leaving=>{clearTimeout(job.timer);if(job.going)return;job.going=true;draw();
  const ok=await post('answer',{id:rid(),key:row.key,turn:row.ask.turn,show:job.show,answers:list.map(a=>a.body)},leaving===true);
  if(!ok){row.ask.asks.forEach(q=>delete picks[k+q.key])}
  setTimeout(()=>{delete held[k];draw()},ok?4000:0)};
 job.timer=setTimeout(job.run,HOLD);draw();
}
function asks(row){
 const box=el('div'),k=row.key+row.ask.turn,job=held[k],one=row.ask.asks.length===1;
 if(job){
  box.append(el('div','cc-row',el('span','cc-gap',job.going?'正在送出：'+job.show:'3 秒后送出：'+job.show),
   job.going?null:btn('撤回',()=>{clearTimeout(job.timer);row.ask.asks.forEach(q=>delete picks[k+q.key]);delete held[k];draw()})));
  return box;
 }
 for(const q of row.ask.asks){
  const r=reading(row.ask,q),id=k+q.key,ops=el('div','cc-row'),x=el('div','cc-q',el('p','',r.q),...q.notes.map(n=>el('p','cc-note',n)),...r.opts.filter(o=>o.d).map(o=>el('p','cc-note',o.t+'：'+o.d)));
  r.opts.forEach((o,i)=>{const b=btn(o.t,()=>{if(one){picks[id]=i;decide(row)}else{if(picks[id]===i)delete picks[id];else picks[id]=i;draw()}},one&&o.rec?'cc-main':'');if(!one)b.setAttribute('aria-pressed',picks[id]===i);ops.append(b)});
  if(q.visit)ops.append(link(row,'去原会话答','cc-main'));
  if(ops.childNodes.length)x.append(ops);box.append(x);
 }
 if(!one){const n=row.ask.asks.filter(q=>chosen(row,q)).length,b=btn(n?'送出 '+n+' 条':'送出',()=>decide(row),'cc-main');b.disabled=!n;
  box.append(el('div','cc-row end',el('span','cc-gap',n&&n<row.ask.asks.length?'还有 '+(row.ask.asks.length-n)+' 条没选，可以先送':n?'':'选好后一起送'),b))}
 return box;
}

// ---- 会话卡、回报卡 ----
const link=(row,text,cls='')=>{const a=el('a','cc-b'+(cls?' '+cls:''),text);a.href='/s/'+encodeURIComponent(row.id);return a};
function chase(row){focus=row&&row.key;const f=$('focus');f.hidden=!row;f.firstChild.textContent=row?'正在追问：'+row.name:'';input.placeholder=row?'问它，或者交代它做事':'直接说要办的事，不用选会话';if(row)input.focus()}
async function expand(id,query){
 if(open[id]){delete open[id];return draw()}
 open[id]=true;delete full[id];draw();
 try{const r=await fetch('/command/detail?'+query,{cache:'no-store',signal:AbortSignal.timeout(15000)});full[id]=r.ok?await r.json():{error:(await r.json()).error}}catch{full[id]={error:'没读出来，收起再点一次'}}
 draw();
}
function detail(id){
 const d=full[id],box=el('div','cc-full');
 if(!d){box.append(el('span','cc-dim','正在读…'));return box}
 if(d.error){box.append(el('span','cc-dim',d.error));return box}
 const steps=Object.entries(d.plan).filter(([,v])=>v.length);
 if(steps.length){const dl=el('dl');for(const [name,items] of steps)dl.append(el('dt','',name),el('dd','',items.join('；')));box.append(dl)}
 const t=el('div','cc-text');t.innerHTML=d.html||'还没有回复';box.append(t);return box;
}
function foot(id,query,row){
 const kids=[btn(open[id]?'收起':'详情',()=>expand(id,query))];
 if(row)kids.push(btn('追问',()=>chase(row)),link(row,'打开会话'));
 return el('div','cc-ops',...kids);
}
// 次要操作和选项同一行、靠右；要一起送的，主按钮留在最右
function place(c,box,ops){
 const row=box&&[...box.querySelectorAll('.cc-row')].pop();if(!row)return c.append(...(box?[box]:[]),el('div','cc-row',ops));
 const main=row.classList.contains('end')&&row.lastChild;main?row.insertBefore(ops,main):row.append(ops);c.append(box);
}
function card(mid,key){
 const row=rowOf(key);if(!row)return el('div','cc-card',el('span','cc-dim','这个会话已经关掉了'));
 const id=mid+':'+key,c=el('article','cc-card',el('div','cc-hd',el('b','',row.name),tag(TONE[row.tone],row.tone),el('time','',row.ago)));
 if(row.brief)c.append(el('p','cc-brief'+(row.ask?'':' strong'),row.brief));
 for(const t of row.todo)c.append(el('p','cc-brief strong',t));
 place(c,row.ask&&asks(row),foot(id,'key='+encodeURIComponent(key),row));if(open[id])c.append(detail(id));return c;
}
function report(m){
 const row=rowOf(m.key),last=!state.msgs.some(x=>x.role==='report'&&x.key===m.key&&x.id>m.id),label={reply:['回话了','done'],ask:['停下来问你','wait'],quiet:['没动静','bad'],gone:['已关掉','bad']}[m.kind];
 const c=el('article','cc-card',el('div','cc-hd',el('b','',m.name),tag(label[0],label[1]),el('time','',clock(m.at))),el('p','cc-brief strong',m.text||'说完了'));
 place(c,last&&row&&row.ask&&asks(row),foot('m'+m.id,m.kind==='reply'?'msg='+m.id:'key='+encodeURIComponent(m.key),row));if(open['m'+m.id])c.append(detail('m'+m.id));return c;
}

// ---- 派发清单 ----
function grow(t){t.style.height='auto';t.style.height=t.scrollHeight+2+'px'}
function plan(m){
 const c=el('article','cc-card'),live=m.state==='open';
 for(const i of m.plan){
  const row=rowOf(i.key),off=live?gone[i.id]:i.state==='dropped',hd=el('div','cc-hd',el('b','',i.name)),x=el('div','cc-item'+(off?' off':''),hd);
  if(live){
   hd.append(tag(off?'不派这条':!row?'已经关掉了':row.busy?'在忙，这轮结束后发':'确认后马上发',off||!row?'':row.busy?'wait':'run'));
   if(m.plan.length>1)hd.append(off?btn('恢复',()=>{delete gone[i.id];draw()}):icon(btn('',()=>{gone[i.id]=true;draw()},'cc-ic','不派这条：'+i.name),'x'));
   if(!off){const t=el('textarea');t.rows=1;t.maxLength=4000;t.value=drafts[i.id]??i.text;t.setAttribute('aria-label','发给'+i.name+'的话');t.oninput=()=>{drafts[i.id]=t.value;grow(t)};x.append(t);requestAnimationFrame(()=>grow(t))}
  }else{hd.append(tag(STEP[i.state],STEP_TONE[i.state]));x.append(el('p','cc-brief',i.text))}
  c.append(x);
 }
 if(live){
  const left=m.plan.filter(i=>!gone[i.id]),go=btn(left.length>1?'确认派 '+left.length+' 条':'确认派发',()=>{go.disabled=true;post('plan',{msg:m.id,go:true,items:Object.fromEntries(left.map(i=>[i.id,drafts[i.id]??i.text]))}).then(ok=>{if(!ok)go.disabled=false})},'cc-main');
  go.disabled=!left.length;c.append(el('div','cc-row end',btn('不派了',()=>post('plan',{msg:m.id,go:false,items:{}})),go));
 }else if(m.state==='dropped')c.append(el('p','cc-brief','没有派出去'));
 return c;
}
function message(m){
 if(m.role==='me')return el('div','cc-me',m.to?el('span','cc-to','回「'+m.to+'」'):null,el('div','',m.text));
 if(m.role==='report')return report(m);
 const box=el('div','cc-bot');
 if(m.state==='thinking'){const d=el('span','cc-dots',el('i'),el('i'),el('i'));d.setAttribute('role','status');d.setAttribute('aria-label','正在想');box.append(d);return box}
 if(m.text)box.append(el('div','cc-say'+(m.state==='failed'?' cc-dim':''),m.text));
 if(m.state==='failed')box.append(el('div','cc-row',btn('再试一次',()=>post('say',{id:rid(),text:'',focus:'',scope,retry:m.id}))));
 const cards=m.cards||[],list=el('div','cc-cards'),some=more[m.id]||cards.length<=MANY+1?cards:cards.slice(0,MANY);
 if((m.plan||[]).length)list.append(plan(m));
 some.forEach(k=>list.append(card(m.id,k)));
 if(list.childNodes.length)box.append(list);
 if(some.length<cards.length)box.append(el('div','cc-more',btn('还有 '+(cards.length-some.length)+' 个',()=>{more[m.id]=true;draw()})));
 return box;
}

// 一条消息只在跟它有关的东西变了时才重画，正在改字的那条不动
function related(m){
 const keys=[...(m.cards||[]),...(m.key?[m.key]:[]),...(m.plan||[]).map(i=>i.key)],ids=[...(m.cards||[]).map(k=>m.id+':'+k),'m'+m.id];
 const last=m.role==='report'&&!state.msgs.some(x=>x.role==='report'&&x.key===m.key&&x.id>m.id);
 return JSON.stringify([m,last,more[m.id],(m.plan||[]).map(i=>gone[i.id]),ids.map(i=>[open[i],full[i]&&1]),keys.map(k=>{const r=rowOf(k);return r&&(m.plan&&m.state!=='open'&&!m.cards.includes(k)?1:[r,r.ask&&[r.ask.asks.map(q=>picks[k+r.ask.turn+q.key]),held[k+r.ask.turn]&&[held[k+r.ask.turn].going]]])})]);
}
function draw(){
 const near=thread.scrollHeight-thread.scrollTop-thread.clientHeight<90,had=drawn.size,lastId=Math.max(0,...drawn.keys());
 const live=new Set(state.msgs.map(m=>m.id));
 for(const [id,d] of drawn)if(!live.has(id)){d.node.remove();drawn.delete(id)}
 thread.querySelector('.cc-empty')?.remove();
 let prev=null,mine=false;
 for(const m of state.msgs){
  const key=related(m),old=drawn.get(m.id);let node=old&&old.node;
  if(!old||old.key!==key&&!(node.contains(document.activeElement)&&document.activeElement.tagName==='TEXTAREA'&&m.state==='open')){
   const top=node&&node.querySelector('.cc-text')?.scrollTop,at=node&&node.contains(document.activeElement)?[...node.querySelectorAll('button,a')].indexOf(document.activeElement):-1;
   const made=message(m);made.dataset.id=m.id;if(node)node.replaceWith(made);node=made;drawn.set(m.id,{key,node});
   if(top&&node.querySelector('.cc-text'))node.querySelector('.cc-text').scrollTop=top;
   if(at>=0)node.querySelectorAll('button,a')[at]?.focus({preventScroll:true});
   if(!old&&m.id>lastId&&m.role==='me')mine=true;
  }
  if(prev?prev.nextSibling!==node:thread.firstChild!==node)prev?prev.after(node):thread.prepend(node);
  prev=node;
 }
 if(loaded&&!state.msgs.length)thread.append(el('div','cc-empty',el('b','','要办什么，直接说'),'一句话可以派好几件事，我拆好给你过目，你确认了才发。'));
 if(near||mine||!had){const end=()=>thread.scrollTop=thread.scrollHeight;end();requestAnimationFrame(()=>requestAnimationFrame(end))}  // 要改的话框下一帧才撑开
 const rows=state.rows.filter(r=>scope==='all'||r.hub===scope),waits=rows.filter(r=>r.tone==='wait').length,runs=rows.filter(r=>r.tone==='run').length;
 $('meta').textContent=!loaded?'':!state.online?'会话名单暂时读不到':waits+' 个等你 · '+runs+' 个在跑';
 document.querySelectorAll('#cc-scope button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.scope===scope));
 $('clear').hidden=!state.msgs.length;drawQueue();
}
let qKey='';
function drawQueue(){
 const box=$('queue'),key=JSON.stringify([state.queue,state.queue.map(i=>{const r=rowOf(i.key);return r&&[r.busy,r.tone]})]);if(key===qKey)return;qKey=key;
 const was=box.querySelector('details')?.open,bad=state.queue.filter(i=>i.state==='failed'||i.state==='unknown').length;box.hidden=!state.queue.length;box.textContent='';if(!state.queue.length)return;
 const sum=icon(el('summary','',el('b','',(bad?'没发成 '+bad+' · ':'')+'排队 '+(state.queue.length-bad)),el('span','',[...new Set(state.queue.map(i=>i.name))].join('、'))),'chevron-down'),list=el('div','cc-ql'),d=el('details','',sum,list);d.open=!!was;
 state.queue.forEach((i,n)=>{
  const row=rowOf(i.key),ahead=state.queue.slice(0,n).some(x=>x.key===i.key),act=(a)=>()=>post('queue',{id:i.id,act:a});
  const why=i.state==='failed'||i.state==='unknown'?STEP[i.state]:(i.state==='sending'?'正在发':!row?'会话暂时看不到':ahead&&!i.now?'等前一条':row.busy&&!i.now?'这轮结束后发':i.now?'马上发':'等它腾出手');
  const ops=el('div','cc-row end');
  if(i.state==='queued'&&!i.now)ops.append(btn('立即插队',act('jump')));
  if(i.state==='failed')ops.append(btn('再发一次',act('retry')));
  if(i.state!=='sending')ops.append(btn(i.state==='unknown'?'知道了':'撤回',act('drop')));
  list.append(el('div','',el('div','cc-hd',el('b','',i.name),tag(why,STEP_TONE[i.state])),el('p','',i.text),i.why?el('p','cc-why',i.why):null,ops));
 });
 box.append(d);
}

let busy=false,again=false,timer=0;
async function refresh(){
 if(busy){again=true;return}busy=true;clearTimeout(timer);
 try{
  const r=await fetch('/command/m',{cache:'no-store',signal:AbortSignal.timeout(15000)}),d=await r.json().catch(()=>({}));
  if(!r.ok)throw Error(d.error||'看板没回应，稍后自动重连');
  if(!loaded||$('error').dataset.net)oops('');delete $('error').dataset.net;state=d;if(!loaded&&window.tnSoft)window.tnSoft(thread,.25);loaded=true;
 }catch(e){oops(/[一-龥]/.test(e.message)?e.message:'连不上看板，稍后自动重连');$('error').dataset.net=1}
 busy=false;draw();
 if(again){again=false;return refresh()}
 if(!document.hidden)timer=setTimeout(refresh,state.msgs.some(m=>m.state==='thinking')?700:state.queue.length?2500:5000);
}
let sending=false;
async function say(){
 const text=input.value.trim();if(!text||sending)return;
 sending=true;$('form').querySelector('button').disabled=true;
 const ok=await post('say',{id:rid(),text,focus:focus||'',scope,retry:0});
 sending=false;$('form').querySelector('button').disabled=false;
 if(ok){if(input.value.trim()===text)input.value='';fit();keep();chase(null)}
}
function fit(){input.style.height='auto';input.style.height=input.scrollHeight+'px'}
$('form').onsubmit=e=>{e.preventDefault();say()};
input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();say()}};
input.oninput=()=>{fit();keep()};
$('focus').querySelector('button').onclick=()=>chase(null);
document.querySelectorAll('#cmd [data-show]').forEach(b=>b.onclick=()=>post('show',{kind:b.dataset.show,scope}));
$('scope').onclick=e=>{const b=e.target.closest('button');if(b){scope=b.dataset.scope;keep();draw()}};
$('clear').onclick=async()=>{if(await towerAsk({title:'清空聊天？',detail:'排队的指令照常发，已派的照常等回报。'},[{label:'取消'},{label:'清空',value:true,tone:'main'}]))post('clear',{})};
addEventListener('pagehide',()=>{for(const j of Object.values(held))j.run(true)});  // 三秒没到就走了：当作不撤回，照送
addEventListener('pageshow',e=>{if(e.persisted){for(const k in held)delete held[k];refresh()}});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
fit();draw();refresh();
"""
