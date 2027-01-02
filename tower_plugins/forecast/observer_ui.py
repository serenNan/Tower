"""主人页面上的只读进度条，独立于待拍和对话刷新。"""

def anchor(member):
    import hashlib
    return hashlib.sha256(str((member['id'], member.get('sid'), member.get('agent'))).encode()).hexdigest()[:20]


HTML = """<style>
.obs-ring{position:relative;display:grid;place-items:center;flex:none;width:32px;aspect-ratio:1;color:var(--fg);font:650 10px/1 var(--sans);font-variant-numeric:tabular-nums;letter-spacing:-.04em}
.obs-ring::before{content:'';position:absolute;inset:0;border-radius:50%;background:conic-gradient(var(--acc) var(--obs-fill),color-mix(in srgb,var(--fg) 14%,transparent) 0);mask:radial-gradient(closest-side,transparent calc(100% - 2.5px),black calc(100% - 2px))}
@property --obs-fill{syntax:'<percentage>';inherits:true;initial-value:0%}
@media(prefers-reduced-motion:no-preference){.obs-ring{transition:--obs-fill .35s ease-out}}
#sidelist a[data-pid][data-obs-bar] .row-bottom::after,#sidelist a[data-pid][data-obs-bar] .tx:not(:has(.row-bottom)) .nm::after{
  content:'';display:inline-block;width:9px;height:9px;margin-left:5px;vertical-align:-1px;border-radius:50%;
  background:conic-gradient(var(--obs-color,var(--run)) var(--obs-bar),color-mix(in srgb,var(--fg) 16%,transparent) 0);
  mask:radial-gradient(closest-side,transparent calc(100% - 2px),black calc(100% - 1.5px))}
#sidelist a[data-pid][data-obs-bar] .row-bottom::after{flex:none;margin-left:0;order:1}
#sidelist a[data-pid][data-obs-slow]{--obs-color:var(--you)}
.obs-ring[data-slow]::before{background:conic-gradient(var(--you) var(--obs-fill),color-mix(in srgb,var(--fg) 14%,transparent) 0)}
.obs-tip{position:fixed;z-index:70;max-width:260px;padding:5px 9px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:12px/1.4 var(--sans);pointer-events:none;box-shadow:0 4px 16px rgba(0,0,0,.25)}
</style><script>(function(){
function hasProgress(row){
  if(row?.percent===100)return ['等你点选','待你指示'].includes(row.state);
  return ['推进中','后台运行'].includes(row?.state)&&Number.isInteger(row.percent)&&row.percent>=0&&row.percent<100;
}
function hint(row){
  if(row.percent===100)return row.state==='等你点选'?'现在需要你点选':'现在需要你决定或补充信息';
  if(row.slow)return '本轮已比平常久，可能卡住了，建议看一眼';
  if(!row.eta)return '本轮离需要你介入有多近 · 暂时无法估时';
  return '本轮预计'+row.eta+(row.eta.endsWith('内')?'':'后')+'需要你介入';
}
let timer,busy=false,bySession=new Map(),epoch=0,failures=0;
let pollId=0,lastSuccess=0,formAnchor,changedAt=-1;
const sent=new Map(),byPid=new Map();
function syncSidebar(){
  const side=document.querySelector('#sidelist');if(!side)return;
  for(const link of side.querySelectorAll('a[data-pid]')){
    const row=byPid.get(link.dataset.pid),dot=link.querySelector(':scope > .dot:not(.kid)');
    if(!dot)continue;
    if(!hasProgress(row)||row.percent===100){
      if(!('obsFill' in dot.dataset))continue;
      for(const [name,key] of [['title','obsTitle'],['aria-label','obsLabel']]){
        if(key in dot.dataset)dot.setAttribute(name,dot.dataset[key]);else dot.removeAttribute(name);
        delete dot.dataset[key];
      }
      delete dot.dataset.obsFill;delete link.dataset.obsBar;delete link.dataset.obsSlow;link.style.removeProperty('--obs-bar');
      setTip(link);
      continue;
    }
    const fill=row.percent+'%',label=hint(row)+'，'+fill;
    if(!('obsFill' in dot.dataset)){
      if(dot.getAttribute('title')!==null)dot.dataset.obsTitle=dot.getAttribute('title');
      if(dot.getAttribute('aria-label')!==null)dot.dataset.obsLabel=dot.getAttribute('aria-label');
    }else if(dot.title===label&&ringHost(link)?.dataset.obsTip===label&&('obsSlow' in link.dataset)===!!row.slow)continue;
    dot.dataset.obsFill=fill;
    link.dataset.obsBar='';link.style.setProperty('--obs-bar',fill);
    if(row.slow)link.dataset.obsSlow='';else delete link.dataset.obsSlow;
    setTip(link,label);
    dot.title=label;dot.setAttribute('aria-label',[dot.dataset.obsLabel,label].filter(Boolean).join('，'));
  }
}
function ringHost(link){return link.querySelector('.row-bottom')||link.querySelector('.nm')}
function setTip(link,label){  // 副行会随静音标记增减，圆环换位置时旧位置的提示一起清掉
  const host=ringHost(link);
  for(const old of [link.querySelector('.nm'),link.querySelector('.row-bottom')])if(old&&(old!==host||!label))delete old.dataset.obsTip;
  if(host&&label)host.dataset.obsTip=label;
}
let tip,tipHost;
const canHover=globalThis.matchMedia?.('(hover:hover)')?.matches!==false;
function hideTip(){if(tip)tip.hidden=true;tipHost=null}
function placeTip(host){
  if(!tip){tip=document.createElement('div');tip.className='obs-tip';tip.setAttribute('role','tooltip');document.body.append(tip)}
  tip.textContent=host.dataset.obsTip;tip.style.left='0';tip.style.top='0';tip.hidden=false;tipHost=host;
  const rect=host.getBoundingClientRect(),width=tip.offsetWidth,height=tip.offsetHeight;
  tip.style.left=Math.max(8,Math.min(host.matches('.row-bottom')?rect.right-width:rect.left,innerWidth-width-8))+'px';
  tip.style.top=(rect.bottom+height+10>innerHeight?rect.top-height-6:rect.bottom+6)+'px';
}
function refreshTip(){
  if(!tipHost)return;
  if(!tipHost.isConnected||!tipHost.dataset.obsTip)return hideTip();
  if(tip.textContent!==tipHost.dataset.obsTip)placeTip(tipHost);
}
if(canHover){
  document.addEventListener('mouseover',event=>{
    const host=event.target.matches?.('#sidelist [data-obs-tip]')&&event.target;  // 停在火苗、静音等图标上时只出图标自己的提示
    if(!host)return hideTip();
    if(host!==tipHost||tip.hidden)placeTip(host);
  });
  document.addEventListener('mouseout',event=>{if(!event.relatedTarget)hideTip()});
  for(const name of ['scroll','pointerdown','contextmenu','keydown'])document.addEventListener(name,hideTip,true);
}
function syncViews(){syncComposer();syncSidebar();refreshTip()}
function composerRow(anchor,pid){
  if(!anchor)return;
  if(formAnchor!==undefined&&anchor!==formAnchor)changedAt=pollId;
  formAnchor=anchor;
  return bySession.get(anchor)||(lastSuccess>changedAt?byPid.get(pid):undefined);
}
function syncComposer(){
  const form=document.querySelector('#main #say[data-observer]');
  const row=composerRow(form?.dataset.observer,document.querySelector('#main')?.dataset.pid);
  const old=document.querySelector('#main .obs-estimate');
  const act=document.querySelector('#main #act');
  if(!form||(!hasProgress(row)&&!row?.assessment)||(act&&row?.percent===100)){old?.remove();return}
  const box=old||document.createElement('div'),node=box.querySelector('.obs-ring')||document.createElement('i');
  box.className='obs-estimate';
  if(act){
    if(box.parentNode!==act)act.appendChild(box);
  }else{
    const send=form.querySelector('button[type=submit]');
    if(box.parentNode!==form||box.nextElementSibling!==send)form.insertBefore(box,send);
  }
  if(!hasProgress(row)&&row.assessment!=='空心环'){box.textContent=row.assessment;return}
  if(!node.parentNode)box.replaceChildren(node);
  const known=hasProgress(row),text=known?row.percent+'%':'',label=known?hint(row):'本轮暂时无法判断何时需要你介入';
  node.className='obs-ring';node.title=label;node.setAttribute('aria-label',known?label+'，'+text:label);node.setAttribute('role','img');
  node.style.setProperty('--obs-fill',text||'0%');
  node.toggleAttribute?.('data-slow',!!(known&&row.slow));
  if(node.textContent!==text)node.textContent=text;
}
document.addEventListener('DOMContentLoaded',()=>{
  const side=document.querySelector('#sidelist');
  if(side){
    new MutationObserver(()=>{syncSidebar();refreshTip()}).observe(side,{childList:true});
    syncSidebar();
  }
  const main=document.getElementById('main');if(!main)return;
  new MutationObserver(records=>{
    for(const record of records){
      if(record.target.id!=='chat'||!main.contains(record.target))continue;
      if(!Array.from(record.addedNodes).some(node=>node.matches?.('.b.me.pend[data-send-id]')))continue;
      const anchor=main.querySelector('#say[data-observer]')?.dataset.observer;
      if(!anchor)continue;
      const row=composerRow(anchor,main.dataset.pid);
      const id=row?.id||main.dataset.pid,key=id||anchor;
      const old=row||sent.get(key)?.old;
      sent.set(key,{old,epoch:++epoch,at:Date.now()});
      bySession.delete(old?.anchor||anchor);byPid.delete(id);syncViews();
    }
    if(records.some(record=>record.target===main||record.attributeName==='data-observer'))syncComposer();
  }).observe(main,{childList:true,subtree:true,attributeFilter:['data-observer']});syncComposer();
});
function render(rows,started,requestId){
  if(!Array.isArray(rows)||rows.some(row=>!row||typeof row!=='object'||Array.isArray(row)||
      typeof row.anchor!=='string'||!row.anchor||(row.eta!=null&&typeof row.eta!=='string')))throw Error();
  bySession.clear();byPid.clear();
  for(const row of rows){
    const key=sent.has(row.anchor)?row.anchor:row.id;
    const pending=sent.get(key);
    if(pending){
      if(started<pending.epoch)continue;
      const old=pending.old;
      if(Date.now()-pending.at<10000){
        if(old?.turn&&row.turn===old.turn)continue;
        if(!row.turn&&(row.state===old?.state||['评估中','空心环'].includes(row.assessment)))continue;
      }
      sent.delete(key);
    }
    bySession.set(row.anchor,row);
    if(row.id)byPid.set(row.id,row);
  }
  lastSuccess=requestId;
  syncViews();
}
async function poll(){
  if(document.hidden||busy)return;
  busy=true;
  const requestId=++pollId,started=epoch,controller=new AbortController(),limit=setTimeout(()=>controller.abort(),8000);
  try{
    const response=await fetch('/observer/m',{cache:'no-store',signal:controller.signal});
    if(!response.ok)throw Error();
    render(await response.json(),started,requestId);
    failures=0;
  }catch{if(++failures>=3){bySession.clear();byPid.clear();syncViews()}}
  finally{clearTimeout(limit);busy=false;if(!document.hidden)timer=setTimeout(poll,2500)}
}
document.addEventListener('visibilitychange',()=>{clearTimeout(timer);poll()});
poll();
})()</script>"""
