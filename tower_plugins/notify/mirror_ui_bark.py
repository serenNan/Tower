"""顶栏铃铛：按会话独立控制手机与电脑通知。"""
import html
from tower_plugins.notify import mirror_ui_bark_switch as settings
from tower_plugins.notify import mirror_ui_notify_inbox as inbox

BELL = ('<svg class="rm-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 21h4"/></svg>')
BELL_OFF = BELL.replace('</svg>', '<path d="M4 3.5l16 17"/></svg>')
OFF, LINE_OFF = '电脑桌面通知已关', '组长已关电脑桌面通知，整条线不提醒'
COVERED = '设置里已关 ›'  # 「设置 → 通知」关了手机：会话自己的开关留着，只是不起作用，点这里去打开

CSS = """.bark-btn{border:1px solid transparent!important;border-radius:8px!important;width:34px;padding:0;justify-content:center;flex:none}
.bark-btn .rm-ico{width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;vertical-align:0}
.bark-btn:not(.on){opacity:.55}.bark-btn.on{color:var(--remind,#d98016);border-color:color-mix(in srgb,var(--remind,#d98016) 45%,transparent)!important}
.notify-menu{position:fixed;z-index:1000;background:var(--card,Canvas);color:inherit;border:1px solid var(--line,#8885);border-radius:12px;padding:5px;box-shadow:0 8px 24px #0003}
.notify-menu label{display:flex;justify-content:space-between;align-items:center;gap:24px;padding:0 12px;min-height:44px;font-size:14px;cursor:pointer;border-radius:8px}
.notify-menu label:hover{background:#8882}.notify-menu input{width:18px;height:18px;accent-color:var(--acc);cursor:pointer}
.notify-menu label button{border:0;background:none;padding:10px 0;font:inherit;font-size:12px;color:var(--mute);cursor:pointer}.notify-menu button+input{display:none}
.notify-menu small{display:block;padding:4px 12px;color:var(--remind,#d98016)}"""

JS = r"""<script id="bark-runtime">(function(){
if(window.__towerBark)return;window.__towerBark=true;
var tok='__CSRF__',menu=null,anchor=null;
var channels=[{url:'/bark-panes',label:'手机 Bark',key:'panes'},{url:'/desktop-panes',label:'电脑桌面',key:'muted'}],desktop=channels[1];
var rootOf=pane=>document.querySelector('.side a[data-pid="'+CSS.escape(pane)+'"]')?.dataset.notifyRoot;
var lineOff=(channel,pane)=>channel===desktop&&!!channel.list?.includes(rootOf(pane));  // 组长关了，成员自己的开关不起作用
var isOn=(channel,pane)=>!!channel.list&&channel.list.includes(pane)!==(channel===desktop)&&!lineOff(channel,pane)&&!channel.off;
function pid(){var m=document.getElementById('main');return m&&m.dataset.pid||''}
function close(){if(menu){menu.remove();menu=null;anchor.setAttribute('aria-expanded','false');anchor=null}}
function marks(){  // 桌面默认开，只标关掉的
 if(!desktop.list)return;
 document.querySelectorAll('.side .pr>a[data-pid]').forEach(row=>{
  const pane=row.dataset.pid,title=lineOff(desktop,pane)?'__LINE_OFF__':isOn(desktop,pane)?'':'__OFF__';
  let mark=row.querySelector('.notify-mark'),bottom=row.querySelector('.row-bottom');
  if(!title){if(mark){mark.remove();if(!bottom.children.length&&!row.querySelector('.row-no'))bottom.remove()}return}
  if(!bottom){bottom=document.createElement('span');bottom.className='sm row-bottom';row.querySelector('.tx').append(bottom)}
  if(!mark){mark=document.createElement('i');mark.className='ct ut notify-mark';mark.setAttribute('role','img');
   mark.innerHTML='__BELL_OFF__';bottom.insertBefore(mark,bottom.querySelector('.urgent,.later'))}
  mark.title=title;mark.setAttribute('aria-label',mark.title);
 });
}
window.towerNotifySwitches=function(box,pane){
 box.querySelectorAll('[role=menuitemcheckbox]').forEach((button,index)=>{
  const channel=channels[index];channel.quick=button;button.dataset.pane=pane;
  button.onclick=()=>{if(channel.off)towerBarkSettings();else if(button.getAttribute('aria-disabled')!=='true')request(channel,channel.error?null:{pane,on:!isOn(channel,pane)})};
  request(channel);
 });paint();
};
function paint(){
 if(menu&&(!anchor.isConnected||menu.dataset.pane!==pid()))close();
 document.querySelectorAll('.bark-btn').forEach(function(button){button.classList.toggle('on',channels.some(channel=>isOn(channel,pid())))});
 channels.forEach(channel=>{
  const button=channel.quick;if(!button||!button.isConnected)return;
  const pane=button.dataset.pane,off=lineOff(channel,pane);
  button.setAttribute('aria-disabled',String(off||!channel.list&&!channel.error));  // 不用 disabled：会丢焦点，光标跳回输入框，Esc 就关不掉菜单
  button.title=off?'__LINE_OFF__':'';button.dataset.error=String(!!channel.error);button.dataset.covered=String(!!channel.off);
  button.setAttribute('aria-checked',String(isOn(channel,pane)));
 });
 if(!menu)return;
 channels.forEach(function(channel){channel.input.checked=isOn(channel,pid());channel.input.disabled=channel.busy||!channel.list||!!channel.off||lineOff(channel,pid());
  if(!channel.off)channel.go.remove();else if(!channel.go.isConnected)channel.input.before(channel.go)});  // 只在被盖住时放进来：点整行文字等于点行里第一个控件
 var message=channels.some(function(channel){return channel.error})?'操作失败，请重新打开重试':'';
 var note=menu.querySelector('small');if(note.textContent!==message)note.textContent=message;
}
async function request(channel,change){
 if(channel.busy)return;
 channel.busy=true;channel.error=false;paint();
 try{
  var options={credentials:'same-origin',cache:'no-store'};
  if(change)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Board-Token':tok},body:JSON.stringify(change)});
  var response=await fetch(channel.url,options);if(!response.ok)throw Error();
  var data=await response.json();if(!Array.isArray(data[channel.key]))throw Error();channel.list=data[channel.key];channel.off=data.off;
 }catch(error){channel.error=true}finally{channel.busy=false;paint();marks()}
}
function show(button){
 anchor=button;button.setAttribute('aria-expanded','true');
 menu=document.createElement('div');menu.className='notify-menu';menu.dataset.pane=pid();
 menu.setAttribute('role','group');menu.setAttribute('aria-label','通知');
 channels.forEach(function(channel){
  var row=document.createElement('label'),input=document.createElement('input');
  input.type='checkbox';input.setAttribute('role','switch');channel.input=input;
  input.onchange=function(){if(menu&&menu.dataset.pane===pid())request(channel,{pane:pid(),on:input.checked})};
  var go=channel.go=document.createElement('button');go.type='button';go.textContent='__COVERED__';go.onclick=towerBarkSettings;
  row.append(channel.label,input);menu.append(row);
 });
 menu.append(document.createElement('small'));document.body.append(menu);
 var source=button.offsetWidth?button:document.querySelector('.head .menu summary')||button;
 var rect=source.getBoundingClientRect();menu.style.top=Math.max(8,rect.bottom+5)+'px';
 menu.style.left=Math.max(8,Math.min(innerWidth-8,rect.right||innerWidth)-menu.offsetWidth)+'px';
 channels.forEach(function(channel){request(channel)});paint();
}
document.addEventListener('click',function(event){
 if(menu&&menu.contains(event.target))return;
 var button=event.target.closest&&event.target.closest('.bark-btn'),repeat=button&&button===anchor;
 close();if(button&&!repeat&&pid())show(button);
});
document.addEventListener('keydown',function(event){if(event.key==='Escape')close()});
window.addEventListener('resize',close);
document.addEventListener('tower-bark',function(){request(channels[0])});  // 设置里刚改过
function sync(){
 if(document.querySelector('.bark-btn'))channels.forEach(function(channel){if(!channel.list&&!channel.error)request(channel)});
 paint();
}
new MutationObserver(sync).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['data-pid']});sync();
})()</script>"""


def button():
    return ('<button type="button" class="pill ico bark-btn" aria-label="通知" aria-expanded="false" title="通知">' + BELL + '</button>')


def inject(page, csrf=""):
    """HTML 回包统一接入，保持 str/bytes 类型；无按钮的页面脚本空转（不发请求）。"""
    is_bytes = isinstance(page, bytes)
    try:
        text = page.decode("utf-8") if is_bytes else page
    except UnicodeDecodeError:
        return page
    if 'id="bark-runtime"' in text or "</body>" not in text:
        return page
    run = (JS + inbox.JS + settings.JS).replace("__CSRF__", html.escape(csrf, quote=True)).replace('__BELL_OFF__', BELL_OFF)
    run = run.replace('__LINE_OFF__', LINE_OFF).replace('__OFF__', OFF).replace('__BELL__', BELL).replace('__COVERED__', COVERED)
    i = text.rfind("</body>")  # 页内 JS 字符串里也有 </body>，只认最后一个
    text = text[:i] + run + text[i:]
    text = text.replace("</head>", "<style>" + CSS + inbox.CSS + "</style></head>", 1)
    return text.encode("utf-8") if is_bytes else text
