"""设置弹层里的「通知」分类：手机 Bark 的总开关和按来源的分开关（GET/POST /bark-switch，存在服务端，各设备看到的是同一份）。
PANEL、CSS 由 mirror_settings 拼进弹层；JS 跟铃铛脚本一起由 mirror_ui_bark.inject 接入（那里有令牌）。
window.towerBarkSettings() 直接打开到这一类：通知列表的「设置」、铃铛菜单里被盖住的开关都用它。"""
import html

from tower_plugins.notify import bark_switch


def _row(kind, name, when):
    return (f'<label>{html.escape(name)} <small>{html.escape(when)}</small>'
            f'<input type="checkbox" role="switch" data-bark="{kind}" checked disabled></label>')


PANEL = ('<div class="nts" id="ntSet"><h4>手机通知（Bark）</h4><span id="ntMsg" role="status"></span>'
         + _row(bark_switch.ALL, '推送到手机', '关掉后下面这些都不再推到手机，电脑桌面通知照常')
         + '<div class="nts-list" role="group" aria-label="哪些要推到手机">'
         + ''.join(_row(kind, *bark_switch.KINDS[kind]) for kind in bark_switch.SHOWN)
         + '</div></div>')

CSS = """.nts label{display:grid;grid-template-columns:1fr auto;align-items:center;gap:2px 12px;padding:10px 14px;font-size:14px;font-weight:600;cursor:pointer}
.nts>label{margin-bottom:12px}.nts>label,.nts-list{border:1px solid var(--line);border-radius:10px;background:var(--card)}
.nts-list label+label{border-top:1px solid var(--line)}
.nts small{grid-row:2;font-size:12px;font-weight:400;line-height:1.5;color:var(--mute)}
.nts input{grid-area:1/2/3/3;width:18px;height:18px;margin:0;accent-color:var(--acc);cursor:pointer}
.nts-list[data-off] label{opacity:.45}.nts :disabled,.nts label:has(:disabled){cursor:default}
.nts h4{display:inline-block}#ntMsg{margin-left:10px;font-size:13px;color:var(--mute)}#ntMsg[data-bad]{color:var(--old)}"""

JS = r"""<script>(function(){if(window.towerBarkSettings)return;
let saved=null,waiting=0,turn=Promise.resolve();  // saved 是服务端最后一次回的「关掉了哪些」
const all=()=>[...document.querySelectorAll('#ntSet [data-bark]')];
function paint(off){
 const master=!!off&&off.includes('all'),list=document.querySelector('.nts-list');if(!list)return;
 list.toggleAttribute('data-off',master);
 for(const box of all()){box.checked=!off||!off.includes(box.dataset.bark);box.disabled=!off||master&&box.dataset.bark!=='all'}
}
function say(text,bad){const note=document.getElementById('ntMsg');if(note){note.textContent=text;note.toggleAttribute('data-bad',!!bad)}}
function ask(change){  // 一个一个来：连着点几下，先点的先存，存完再按服务端的显示
 waiting++;
 turn=turn.then(async()=>{
  try{
   const options={credentials:'same-origin',cache:'no-store'};
   if(change)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Board-Token':'__CSRF__'},body:JSON.stringify(change)});
   const response=await fetch('/bark-switch',options);if(!response.ok)throw Error();
   saved=(await response.json()).off;say(change?'已保存':'');
   if(change)for(const page of [document,...[...document.querySelectorAll('iframe')].map(frame=>frame.contentDocument)])page?.dispatchEvent(new Event('tower-bark'));
  }catch(error){say(change?'没保存上，请再点一次':'读不到，请关掉设置重新打开',true)}
  if(!--waiting)paint(saved);
 });
}
window.towerBarkSettings=()=>{
 const gear=document.getElementById('tnSet'),tab=document.querySelector('#stg .stg-tab[data-cat="notify"]');
 if(!gear){if(parent!==window)parent.towerBarkSettings?.();return}  // 嵌在看板、管家等页面里的会话自己没有设置，叫外面的页面打开
 gear.click();tab?.click();tab?.focus()};  // 焦点也过来，不然从内嵌会话打开的按 Esc 关不掉
document.addEventListener('change',event=>{
 const box=event.target;if(!box.matches?.('#ntSet [data-bark]'))return;
 ask({kind:box.dataset.bark,on:box.checked});paint(all().filter(one=>!one.checked).map(one=>one.dataset.bark));
});
document.addEventListener('click',event=>{
 if(event.target.closest?.('#stg .stg-tab[data-cat="notify"]')||event.target.closest?.('#tnSet')&&document.querySelector('#stg .stg-tab[data-cat="notify"][aria-selected="true"]'))ask();
});
})()</script>"""
