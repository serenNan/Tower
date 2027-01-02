"""会话页与全局导航共用的桌面通知列表。"""

CSS = """
.wl-w.wlw-rec.none:has(.ni-bell),.wlg:has(.ni-bell){display:flex;align-items:center}
.wlg.none:has(.ni-bell)>.wl-btn{display:none}
.wlw-rec #wrec{min-width:0;overflow:hidden}
.ni-bell{position:relative;display:inline-flex;align-items:center;justify-content:center;flex:none;width:38px;height:32px;margin-left:8px;padding:0;border-radius:24px;border:1px solid var(--line);background:var(--bg);color:var(--fg);cursor:pointer}
.ni-bell:has(b:not(:empty)),.ni-bell:hover{border-color:var(--remind,#d98016)}
.ni-bell svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linejoin:round;stroke-linecap:round}
.ni-bell b{position:absolute;right:-5px;top:-5px;border-radius:12px;min-width:16px;padding:0 3px;box-sizing:border-box;background:var(--old,#db453d);color:white;font:600 11px/16px var(--sans,sans-serif)}
.ni-bell b:empty,#ni-panel[hidden]{display:none}
#ni-panel{box-sizing:border-box;position:fixed;z-index:2147482001;width:min(360px,calc(100vw - 16px));background:var(--card);border:1px solid var(--line);border-radius:12px;color:var(--fg);overflow:auto;overscroll-behavior:contain;box-shadow:0 10px 30px #0004;font-size:13px}
#ni-panel .ni-head{display:flex;align-items:center;gap:10px;padding:10px 14px;position:sticky;top:0;background:var(--card);z-index:1}
#ni-panel .ni-head span{margin-right:auto;color:var(--faint);font-size:12px}
#ni-panel button{color:var(--mute);font:inherit;cursor:pointer;background:none;border:0;padding:0}
#ni-panel button:hover{color:var(--fg)}
/* 触屏：看着不变，手指点得到的范围放到 40px；清空和设置各占中间空隙的一半 */
@media(pointer:coarse){.ni-bell:after{content:"";position:absolute;inset:-6px -3px}#ni-panel .ni-head button{position:relative}#ni-panel .ni-head button:after{content:"";position:absolute;inset:-10px -5px -10px -12px}#ni-panel .ni-head .ni-set:after{inset:-10px -14px -10px -5px}}
#ni-panel .ni-row{display:flex;align-items:center;gap:7px;padding:10px 14px;border-top:1px solid var(--line);color:var(--fg);text-decoration:none;flex-wrap:wrap}
#ni-panel .ni-row:hover,#ni-panel .ni-row:focus-visible{background:var(--sel)}
#ni-panel .ni-row b,#ni-panel .ni-row span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
#ni-panel .ni-row b{max-width:calc(100% - 145px)}
#ni-panel .ni-row span{flex-basis:100%;font-size:12px;opacity:.86}
#ni-panel .ni-row span[hidden]{display:none}
#ni-panel .ni-row em{font:600 11px/1.5 var(--sans,sans-serif);color:var(--remind,#d98016);background:color-mix(in srgb,currentColor 15%,transparent);border-radius:4px;padding:0 5px}
#ni-panel .ni-row em.warn{color:var(--old)}
#ni-panel time{margin-left:auto;color:var(--faint);font-size:11px}
#ni-panel .ni-empty{text-align:center;padding:20px;color:var(--mute)}
"""

JS = r"""<script>(function(){
if(self!==top||new URLSearchParams(location.search).get('embed')==='1'||location.pathname.startsWith('/share/'))return;
const bell=document.createElement('button'),panel=document.createElement('div');
bell.className='ni-bell';bell.type='button';bell.innerHTML='__BELL__<b></b>';bell.title='通知列表';
bell.setAttribute('aria-label','通知列表');bell.setAttribute('aria-expanded','false');
panel.id='ni-panel';panel.hidden=true;panel.setAttribute('role','dialog');panel.setAttribute('aria-label','通知列表');
panel.innerHTML='<div class="ni-head"><strong>通知</strong><span></span><button type="button" data-op="clear">清空</button><button type="button" class="ni-set">设置</button></div><div class="ni-list"></div>';
const list=panel.lastElementChild,labels={approval:'等你确认',等用户:'等你拍板',完成:'做完了',卡住:'卡住了'};
let sequence=0,loading=false,rendered='',writing=0;
const sessionHost=document.getElementsByClassName('wlw-rec'),pageHost=document.getElementsByClassName('wlg'),fullHost=document.getElementsByClassName('fp-bell');  // 活集合，反复取不重扫全页
const hostOf=()=>fullHost[0]||sessionHost[0]||pageHost[0];
function place(){
 const host=hostOf();
 if(!host)return false;
 if(bell.parentNode!==host)host.append(bell);
 if(!panel.isConnected)document.body.append(panel);
 if(!panel.hidden){
  const rect=bell.getBoundingClientRect(),top=rect.bottom+9;
  panel.style.top=top+'px';panel.style.maxHeight=Math.min(innerHeight*.66,innerHeight-top-8)+'px';
  panel.style.left=Math.max(8,Math.min(innerWidth-8,rect.right)-panel.offsetWidth)+'px';
 }
 return true;
}
function show(on){panel.hidden=!on;bell.setAttribute('aria-expanded',String(on));if(on)place()}
function age(ts){const minutes=Math.floor((Date.now()/1000-ts)/60);
 return minutes<1?'刚刚':minutes<60?minutes+' 分钟':minutes<1440?Math.floor(minutes/60)+' 小时':Math.floor(minutes/1440)+' 天'}
function row(item){
 const link=document.createElement('a');link.className='ni-row';
 link.href='/s/'+encodeURIComponent(item.pane);link.dataset.id=item.id;
 link.innerHTML='<b></b><em></em><time></time><span></span>';
 link.querySelector('b').textContent=item.name;
 const kind=link.querySelector('em');kind.textContent=labels[item.kind]||item.kind;
 if(item.kind==='approval'||item.kind==='卡住')kind.className='warn';
 link.querySelector('time').textContent=age(item.ts);const label=kind.textContent,detail=link.lastElementChild;
 detail.textContent=item.body.startsWith(label)?item.body.slice(label.length).replace(/^[：，\s]+/,''):item.body;  // 标签已写类型，正文不重复
 detail.hidden=!detail.textContent;
 return link;
}
function paint(data){
 const count=data.unread+' 条';bell.lastElementChild.textContent=data.unread||'';
 bell.setAttribute('aria-label','通知列表，'+count);panel.querySelector('.ni-head span').textContent=count;
 const signature=JSON.stringify(data.items.map(item=>[item.id,age(item.ts)]));
 if(signature===rendered)return;rendered=signature;
 const focus=list.contains(document.activeElement)?document.activeElement.dataset.id:null,scroll=panel.scrollTop;
 list.replaceChildren(...data.items.map(row));
 if(!data.items.length)list.innerHTML='<div class="ni-empty">暂无通知</div>';
 if(focus)Array.from(list.children).find(link=>link.dataset.id===focus)?.focus({preventScroll:true});
 panel.scrollTop=scroll;
}
async function change(body){
 const ticket=++sequence;writing++;
 try{
  const response=await fetch('/notify-inbox',{method:'POST',headers:{'Content-Type':'application/json','X-Board-Token':'__CSRF__'},body:JSON.stringify(body)});
  if(!response.ok)throw Error();const data=await response.json();if(ticket===sequence)paint(data);
  return true;
 }catch(error){panel.querySelector('.ni-head span').textContent='失败，重试';return false}finally{writing--}
}
const viewing=()=>document.body.classList.contains('spm')?undefined:document.querySelector('#main')?.dataset.pid;  // 手机上被右侧展开的会话盖住就不算在看
function focused(){return document.visibilityState==='visible'&&document.hasFocus()}
async function poll(){
 if(document.visibilityState!=='visible'||loading||writing||!place())return;
 loading=true;const ticket=sequence;
 try{
  const response=await fetch('/notify-inbox',{cache:'no-store'});if(!response.ok)throw Error();
  const data=await response.json();if(ticket!==sequence)return;
  const here=data.items.find(item=>item.pane===viewing());
  const watching=here&&focused();  // 正看着这个会话就算看过；焦点在内嵌浏览器或别的 App 时先留着，回到页面再移除
  if(watching){data.items=data.items.filter(item=>item!==here);data.unread--}
  paint(data);  // 新通知只更新铃铛上的数字，列表等用户点铃铛才打开
  if(watching)await change({op:'dismiss',id:here.id});
 }catch(error){bell.title='通知暂时不可用';return}finally{loading=false}
 bell.title='通知列表';
}
bell.onclick=()=>show(panel.hidden);
panel.addEventListener('click',async event=>{
 if(event.target.closest('.ni-set')){window.towerBarkSettings();return}
 const action=event.target.closest('[data-op]');if(action){await change({op:action.dataset.op});return}
 const link=event.target.closest('.ni-row');if(!link)return;event.preventDefault();
 await change({op:'dismiss',id:link.dataset.id});show(false);  // 移除失败也照样跳转
if(window.towerReminderNavigate)window.towerReminderNavigate(link.pathname);else location.href=link.href;
});
document.addEventListener('click',event=>{if(!bell.contains(event.target)&&!panel.contains(event.target))show(false)},true);
document.addEventListener('keydown',event=>{if(event.key==='Escape')show(false)});
window.addEventListener('resize',place);document.addEventListener('tower-painted',place);window.addEventListener('focus',poll);document.addEventListener('visibilitychange',poll);
let opened=viewing();
function follow(){  // 换页换会话会重画顶栏：铃铛立刻跟过去，刚打开的会话立刻清掉它的通知，都不等下次轮询
 const host=hostOf(),pane=viewing();if(host&&bell.parentNode!==host)place();
 if(pane!==opened){opened=pane;poll()}
}
function start(){new MutationObserver(follow).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['data-pid']});poll();setInterval(poll,5000)}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})()</script>"""
