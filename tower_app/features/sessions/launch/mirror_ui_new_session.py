"""看板新建会话入口：选择工具和项目，提交后显示结果。"""

from tower_app.features.web.core import mirror_icons as icons, mirror_plugins as plugins


def side_button():
    """列表页签右边的「+」：插件有东西要加就先出菜单，没有就直接开新建会话。"""
    more = plugins.joined("chat.new_items")
    opens = 'id="ns-open" aria-controls="ns-modal"'
    if not more:
        return (f'<div class="ns-side"><button type="button" class="ns-plus" {opens} aria-haspopup="dialog" aria-label="新建会话" title="新建会话">'
                f'{icons.svg("plus")}</button></div>')
    return (f'<div class="ns-side"><button type="button" class="ns-plus" id="ns-plus" aria-haspopup="menu" aria-expanded="false" aria-controls="ns-menu" aria-label="新建" title="新建">'
            f'{icons.svg("plus")}</button><div class="ns-menu" id="ns-menu" role="menu" hidden>'
            f'<button type="button" role="menuitem" {opens}>{icons.svg("message-square")}新建会话</button>{more}</div></div>')


CSS = """.ns-side{position:relative;z-index:5;height:0}.ns-plus{position:absolute;top:8px;right:0;display:grid;place-items:center;width:32px;height:32px;padding:0;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);cursor:pointer}
.ns-plus:hover,.ns-plus[aria-expanded=true]{background:var(--sel);color:var(--fg)}.ns-side button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.ns-side svg{flex:none;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
.ns-menu{position:absolute;top:47px;right:0;width:184px;padding:5px;border:1px solid var(--line);border-radius:12px;background:var(--card);box-shadow:0 12px 34px rgba(0,0,0,.22)}.ns-menu[hidden]{display:none}
.ns-menu button{display:flex;align-items:center;gap:9px;width:100%;height:34px;padding:0 10px;border:0;border-radius:var(--r-sm);background:none;color:var(--fg);font:500 13.5px var(--sans);text-align:left;cursor:pointer}.ns-menu button:hover{background:var(--sel)}
@media (max-width:899px),(pointer:coarse){.ns-plus{top:6px;width:44px;height:44px;border-radius:var(--r)}.ns-menu{top:58px}.ns-menu button{height:44px}}
.ns-overlay{position:fixed;inset:0;z-index:110;display:flex;align-items:center;justify-content:center;background:#0007;padding:16px}.ns-overlay[hidden]{display:none}
.ns-dialog{width:380px;max-width:100%;max-height:calc(100dvh - 32px);overflow:auto;box-sizing:border-box;border:1px solid var(--line);border-radius:14px;background:var(--card);padding:18px;color:var(--fg);box-shadow:0 10px 30px #0007}
.ns-dialog h2{margin:0 0 16px;font-size:18px}.ns-dialog label{display:block;margin-top:12px;font-size:13px;color:var(--mute)}
.ns-dialog input,.ns-dialog select,.ns-dialog textarea{display:block;box-sizing:border-box;width:100%;min-height:42px;margin-top:6px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--sunk);color:var(--fg);font:inherit;font-size:16px}.ns-dialog textarea{resize:vertical;min-height:90px}
.ns-dialog label.ns-wt{display:flex;align-items:center;gap:8px;margin-top:12px;font-size:13px;color:var(--fg);cursor:pointer;user-select:none}.ns-dialog label.ns-wt input{width:16px;height:16px;min-height:0;margin:0;padding:0;flex:none;accent-color:var(--acc)}
.ns-dialog label.ns-wt.off{opacity:.5;cursor:not-allowed}.ns-wt-box[hidden]{display:none}
.ns-dialog small{color:var(--mute)}.ns-info{min-height:20px;margin:6px 0 0;font-size:13px;color:var(--mute)}.ns-error{color:var(--old);font-size:13px;line-height:1.5;margin:12px 0;overflow-wrap:anywhere}.ns-error[data-ok="1"]{color:var(--run)}.ns-error:empty{display:none}
.ns-existing{display:block;font-size:13px;color:var(--acc)}.ns-existing[hidden]{display:none}.ns-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:18px}.ns-actions button{min-height:42px;padding:0 18px;border:1px solid var(--line);border-radius:8px;background:none;color:var(--fg);font:inherit;cursor:pointer}.ns-actions button[type=submit]{background:var(--acc);color:var(--acc-fg);border-color:transparent}.ns-dialog :disabled{opacity:.5;cursor:wait}
@media(max-width:480px){.ns-dialog{padding:16px}}"""

HTML = """<div class="ns-overlay" id="ns-modal" hidden><section class="ns-dialog" role="dialog" aria-modal="true" aria-labelledby="ns-title">
<h2 id="ns-title">新建会话</h2><form id="ns-form">
<label for="ns-runtime">使用工具<select id="ns-runtime"></select></label>
<p class="ns-info" id="ns-info"></p><label for="ns-location">项目位置<select id="ns-location" required></select></label>
<label class="ns-wt" id="ns-wt-wrap" for="ns-wt"><input type="checkbox" id="ns-wt"><span>新建独立工作树</span><small id="ns-wt-tip"></small></label>
<label class="ns-wt-box" id="ns-wt-box" for="ns-branch" hidden>分支名 <small>可选，留空自动生成</small><input id="ns-branch" maxlength="60" placeholder="例如 fix-login 或留空" autocomplete="off"></label>
<label for="ns-name">会话名称 <small>可选</small><input id="ns-name" maxlength="80" placeholder="留空使用默认名称" autocomplete="off"></label>
<label for="ns-prompt">首条消息 <small id="ns-first" hidden>必填</small><textarea id="ns-prompt" rows="3" maxlength="4000" placeholder="希望这个会话做什么？"></textarea></label>
<div class="ns-error" id="ns-error" role="status" aria-live="polite"></div><a class="ns-existing" id="ns-existing" hidden>打开会话</a>
<div class="ns-actions"><button type="button" id="ns-cancel">取消</button><button type="submit" id="ns-submit" disabled>创建</button></div>
</form></section></div>"""

JS = r"""<script>(function(){
var plus=document.getElementById('ns-plus'),menu=document.getElementById('ns-menu');
if(plus&&menu){var drop=function(on){menu.hidden=!on;plus.setAttribute('aria-expanded',String(on));if(on)menu.querySelector('button').focus()};
plus.addEventListener('click',function(){drop(menu.hidden)});menu.addEventListener('click',function(e){if(e.target.closest('button')){drop(false);plus.focus()}});
document.addEventListener('pointerdown',function(e){if(!menu.hidden&&!e.target.closest('.ns-side'))drop(false)},true);
window.addEventListener('keydown',function(e){if(menu.hidden)return;var all=[].slice.call(menu.querySelectorAll('button')),i=all.indexOf(document.activeElement);
if(e.key==='Escape')drop(false),plus.focus();else if(e.key==='ArrowDown'||e.key==='ArrowUp')all[(i+(e.key==='ArrowDown'?1:-1)+all.length)%all.length].focus();else return;
e.preventDefault();e.stopImmediatePropagation()},true)}
function el(id){return document.getElementById('ns-'+id)}
var button=el('open'),modal=el('modal'),form=el('form'),tool=el('runtime'),place=el('location'),wt=el('wt'),wtWrap=el('wt-wrap'),wtBox=el('wt-box'),wtTip=el('wt-tip'),branch=el('branch'),name=el('name'),prompt=el('prompt'),error=el('error'),save=el('submit'),existing=el('existing');
if(!button||!modal)return;
var locations=[],loading=false,busy=false;
var tools={};
function params(){var item=locations[Number(place.value)];if(!item)return null;var out={runtime:tool.value,workspace:item.workspace,cwd:item.cwd,name:name.value.trim(),prompt:prompt.value.trim()};
if(wt&&wt.checked&&!wt.disabled){out.worktree=true;if(branch&&branch.value.trim())out.branch=branch.value.trim()}return out}
function update(){var kind=tools[tool.value]||{};el('info').textContent=kind.note||'';prompt.required=!!kind.first;el('first').hidden=!kind.first;
var item=locations[Number(place.value)],canWt=!!(item&&item.is_git!==false);
if(wt){wt.disabled=busy||!canWt;if(!canWt)wt.checked=false;if(wtWrap)wtWrap.classList.toggle('off',!canWt);if(wtTip)wtTip.textContent=item&&!canWt?'（非 Git 仓库）':'';if(wtBox)wtBox.hidden=!wt.checked}
save.disabled=busy||loading||!locations.length||!tool.value||(prompt.required&&!prompt.value.trim());
[tool,place,branch,name,prompt].forEach(function(e){if(e)e.disabled=busy});save.textContent=busy?'正在创建…':'创建'}
function close(){modal.hidden=true;button.focus()}
function read(response){return response.json().then(function(data){if(!response.ok)throw data;return data})}
function fail(x){error.setAttribute('data-ok','0');error.textContent=x&&x.error||x&&x.message||'网络不通，请重试';if(x&&x.pane)error.textContent+='；已保留会话 '+x.pane+'，请到 Mac 核对。'}
button.addEventListener('click',function(){modal.hidden=false;if(busy||loading)return;loading=true;locations=[];error.setAttribute('data-ok','0');error.textContent='';existing.hidden=true;if(wt)wt.checked=false;if(branch)branch.value='';update();
fetch('/sessions/new/options',{credentials:'same-origin'}).then(read).then(function(data){
if(!Array.isArray(data.locations)||!Array.isArray(data.tools))throw Error('读不到可用项目位置');
var was=tool.value;tools={};tool.replaceChildren();data.tools.forEach(function(one){tools[one.key]=one;var option=document.createElement('option');option.value=one.key;option.textContent=one.name;tool.appendChild(option)});if(tools[was])tool.value=was;
locations=data.locations;place.replaceChildren();locations.forEach(function(item,i){var option=document.createElement('option');option.value=String(i);option.textContent=item.label;place.appendChild(option)});
if(!data.tools.length)error.textContent='这台电脑还没装能用的 AI 工具，到「设置 → AI 工具」看怎么装';
else if(!locations.length)error.textContent='没有可用的项目位置，请先在 Mac 上打开项目会话';
if(!modal.hidden)tool.focus();
}).catch(fail).finally(function(){loading=false;update()})});
tool.addEventListener('change',update);place.addEventListener('change',update);if(wt)wt.addEventListener('change',update);if(branch)branch.addEventListener('input',update);name.addEventListener('input',update);prompt.addEventListener('input',update);
el('cancel').addEventListener('click',close);
modal.addEventListener('click',function(e){if(e.target===modal)close()});
// 光标在输入框里时，全局快捷键会把 Esc 当成「只失焦」吃掉；这里先接住，按一次就关（填的内容还留着）。选字时的 Esc 归输入法
var prevEsc=window.tnEsc;window.tnEsc=function(e){if(modal.hidden)return prevEsc?prevEsc(e):false;if(!e.isComposing&&e.keyCode!==229){e.preventDefault();close()}return true};
document.addEventListener('keydown',function(e){if(modal.hidden)return;if(e.key==='Escape'&&!e.isComposing&&e.keyCode!==229){e.preventDefault();close()}
if(e.key==='Tab'){var fields=[tool,place,wt,wtBox&&!wtBox.hidden?branch:null,name,prompt,el('cancel'),save].filter(function(x){return x&&!x.disabled}),first=fields[0],last=fields[fields.length-1];
if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}}});
form.addEventListener('submit',function(e){e.preventDefault();if(busy||loading||!locations.length)return;var data=params();error.setAttribute('data-ok','0');
if((tools[tool.value]||{}).first&&!data.prompt){error.textContent='请输入首条消息，这个工具要有它才能建立会话';return}if(data.prompt.length>4000){error.textContent='首条消息不能超过 4000 字';return}
busy=true;error.textContent='';existing.hidden=true;update();
fetch('/sessions/new',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':document.body.dataset.csrf||''},body:JSON.stringify(data)}).then(read).then(function(result){
error.setAttribute('data-ok','1');error.textContent=result.message||'已启动，稍后会在看板出现';
if(typeof result.url==='string'&&result.url.startsWith('/s/')){existing.href=result.url;existing.hidden=false}})
.catch(fail).finally(function(){busy=false;update()})});
})();</script>"""
