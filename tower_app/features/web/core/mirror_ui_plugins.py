"""设置弹层里的「插件」一栏：搜索、筛选、开关，点一行就地展开看详情。内容（mirror_plugins_list）打开设置时现取，不塞进每个页面。
别处要直达这一栏：地址带 #plugins，或先点设置再点这一类；/plugins 会转到前者。"""
from tower_app.features.web.core import mirror_icons, mirror_ui_ask, mirror_ui_switch

_SHOW = (("all", "全部"), ("on", "已开"), ("off", "已关"), ("own", "自己装的"), ("bad", "出错"))
PANEL = (f'<div id="plgSet"><div class="plg-top"><label class="plg-find">{mirror_icons.svg("search")}<input type="search" id="plgFind" placeholder="搜索插件" aria-label="搜索插件" autocomplete="off"></label>'
         '<div class="plg-seg" role="group" aria-label="筛选">'
         + "".join(f'<button type="button" data-show="{key}" aria-pressed="{"true" if key == "all" else "false"}"{" hidden" if key in ("own", "bad") else ""}>{name}<i></i></button>' for key, name in _SHOW)
         + '</div></div><div id="plgList"></div><p class="plg-none" hidden></p>'
         '<p class="plg-foot">关掉后，它的页面、数字和后台任务都停下，数据留着。插件和 Tower 权限一样大，只装信得过的。</p><div id="plgMsg" role="status"></div></div>')

CSS = mirror_ui_ask.CSS + mirror_ui_switch.CSS + """.stg-main>section[data-cat=plugins]{max-width:none}.stg-main:has(>section[data-cat=plugins]:not([hidden])){padding-top:0}#plgSet [hidden]{display:none!important}#plgSet svg{flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.plg-top{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:12px;margin:0 -26px;padding:16px 26px 12px;background:var(--bg)}
.plg-find{position:relative;flex:1;min-width:0}.plg-find svg{position:absolute;left:11px;top:50%;translate:0 -50%;width:16px;height:16px;color:var(--mute);pointer-events:none}
.plg-find input{width:100%;height:36px;padding:0 10px 0 34px;border:1px solid var(--line);border-radius:var(--r);background:var(--card);color:var(--fg);font:14px var(--sans)}.plg-find input:focus{outline:2px solid var(--acc);outline-offset:-1px}
.plg-seg{flex:none;display:flex;max-width:100%;padding:3px;border-radius:var(--r);background:var(--sunk);overflow-x:auto;scrollbar-width:none}
.plg-seg button{flex:none;height:30px;padding:0 11px;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);font:500 13px var(--sans);cursor:pointer}.plg-seg i{margin-left:4px;font-style:normal;font-weight:400;opacity:.7}.plg-seg button:hover{color:var(--fg)}.plg-seg [aria-pressed=true]{background:var(--bg);color:var(--fg);box-shadow:var(--sh)}
.plg-g h5{margin:18px 0 8px;color:var(--mute);font-size:13px;font-weight:600}.plg-g:first-child h5{margin-top:6px}#plgSet ul{margin:0;padding:0;list-style:none}.plg-g>ul{border:1px solid var(--line);border-radius:var(--r);background:var(--card);overflow:hidden}
.plg{scroll-margin:72px 0}.plg+.plg{border-top:1px solid var(--line)}.plg-h{display:flex;align-items:center;gap:14px;padding-right:14px}.plg-h:hover{background:var(--sunk)}
.plg-o{flex:1;min-width:0;display:flex;align-items:center;gap:14px;padding:11px 0 11px 14px;border:0;background:none;color:var(--fg);font:14px/1.5 var(--sans);text-align:left;cursor:pointer}.plg-o:focus-visible{outline:2px solid var(--done);outline-offset:-2px;border-radius:var(--r)}
.plg-ic{width:20px;height:20px;color:var(--mute)}.plg-o>span{flex:1;min-width:0}#plgSet .plg-more{width:16px;height:16px;color:var(--faint);transition:transform .15s}.plg-o[aria-expanded=true] .plg-more{transform:rotate(180deg)}.plg-o b{display:block;font-weight:600}.plg-o small{display:block;color:var(--mute);font-size:13px}.plg.off .plg-o{opacity:.55}#plgSet .plg-bad{color:var(--old)}
.plg-d{padding:2px 14px 14px 48px;font-size:13px;line-height:1.6}.plg-d p{margin:0}.plg-d h6{margin:12px 0 4px;font-size:13px;font-weight:600}#plgSet .plg-d li{position:relative;padding-left:14px;color:var(--mute);overflow-wrap:anywhere}.plg-d li::before{content:"";position:absolute;left:2px;top:.7em;width:4px;height:4px;border-radius:50%;background:var(--faint)}
.plg-acts{display:flex;flex-wrap:wrap;gap:8px}.plg-b,#plgMsg button,.plg-none button{display:inline-flex;align-items:center;height:32px;padding:0 13px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:500 13px var(--sans);text-decoration:none;cursor:pointer}.plg-b:hover,#plgMsg button:hover{background:var(--sel)}.plg.off .plg-go{display:none}
.plg-d .plg-from{margin-top:12px;color:var(--faint);font-size:12px;overflow-wrap:anywhere}.plg-foot{margin:16px 0 0;color:var(--mute);font-size:12px;line-height:1.6}.plg-none{margin:0;padding:48px 0;color:var(--mute);font-size:14px;text-align:center}
#plgMsg{position:sticky;bottom:0;display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:12px;padding:8px 8px 8px 14px;border:1px solid var(--line);border-radius:var(--r);background:var(--card);box-shadow:var(--sh);font-size:13px}#plgMsg:empty{display:none}#plgMsg[data-bad]{color:var(--old)}
@media(max-width:899px){.plg-top{margin:0 -18px;padding:14px 18px 10px}.plg-find input{height:42px;font-size:16px}.plg-seg button{height:40px;padding:0 14px}.plg-b,#plgMsg button,.plg-none button{height:40px}}
@media(max-width:599px){.plg-top{flex-direction:column;align-items:stretch;gap:10px}.plg-seg{align-self:flex-start}}"""

JS = r"""<script>(function(){if(window.__tnPlugins)return;window.__tnPlugins=1;
__ASK__
var token='',turn=Promise.resolve(),off=[],trouble={},show='all',seen='';
function $(id){return document.getElementById(id)}
function rows(){return Array.from(document.querySelectorAll('#plgList .plg'))}
function tab(cat){return document.querySelector('#stg .stg-tab[data-cat="'+cat+'"]')}
function button(text,run){var b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=run;return b}
function say(text,bad,more){var m=$('plgMsg');if(!m)return;m.textContent=text;m.toggleAttribute('data-bad',!!bad);if(more)m.appendChild(more)}
function again(){history.replaceState(history.state,'',location.pathname+location.search+'#plugins');location.reload()}
function is(row,what){var id=row.dataset.id,broken='broken' in row.dataset;return what==='all'||what==='bad'&&(broken||!!trouble[id])||what==='own'&&row.dataset.own==='1'||!broken&&(what==='on'&&off.indexOf(id)<0||what==='off'&&off.indexOf(id)>-1)}
function sift(){if(!$('plgList').dataset.got)return;var words=$('plgFind').value.trim().toLowerCase().split(/\s+/),all=rows(),any=false,none=document.querySelector('.plg-none');
all.forEach(function(row){row.hidden=!is(row,show)||!words.every(function(w){return row.dataset.words.indexOf(w)>-1});if(!row.hidden)any=true});
document.querySelectorAll('.plg-g').forEach(function(g){g.hidden=!g.querySelector('.plg:not([hidden])')});none.hidden=any;none.textContent=all.length?'没有符合的插件':'还没有装插件'}
function choose(what){show=what;document.querySelectorAll('.plg-seg button').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.show===what)});sift()}
function open(row,yes){row.querySelector('.plg-o').setAttribute('aria-expanded',yes);row.querySelector('.plg-d').hidden=!yes}
function paint(){var all=rows();all.forEach(function(row){if('broken' in row.dataset)return;var id=row.dataset.id,no=off.indexOf(id)>-1,why=trouble[id],bad=row.querySelector('.plg-d>.plg-bad'),note=row.querySelector('small');
row.classList.toggle('off',no);row.querySelector('.tn-sw').checked=!no;bad.hidden=!why;bad.textContent=why?'最近一次出错：'+why:'';
if(row.said===undefined)row.said=note.textContent;note.textContent=why?'最近出过错':row.said;note.classList.toggle('plg-bad',!!why)});
document.querySelectorAll('.plg-seg button').forEach(function(b){var key=b.dataset.show,n=all.filter(function(r){return is(r,key)}).length;b.lastChild.textContent=n;if(key==='own'||key==='bad'){b.hidden=!n;if(!n&&show===key)choose('all')}});sift()}
function take(data){if(data.token)token=data.token;off=data.off;trouble=data.trouble;var list=$('plgList');if(!list)return;
if(data.html!==undefined&&(data.html!==seen||!list.firstChild)){seen=data.html;list.innerHTML=seen}list.dataset.got=1;if($('plgMsg').hasAttribute('data-bad'))say('');paint()}
function ask(change){turn=turn.then(async function(){if(!$('plgList'))return;
try{if(change)say('正在保存…');var options={credentials:'same-origin',cache:'no-store'},url='/plugins/m';
if(change){url='/plugins';Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Board-Token':token},body:JSON.stringify(change)})}
var response=await fetch(url,options);
if(response.status===409){var also=(await response.json()).also.join('、');
var go=await towerAsk({title:'这几个也会一起关掉',detail:also,note:'它们离不开这个插件。数据都留着，以后打开就能接着用。'},[{label:'取消'},{label:'一起关掉',value:'yes',tone:'main'}]);
if(!go){paint();say('');return}
options.body=JSON.stringify({id:change.id,on:false,all:true});response=await fetch(url,options)}
if(!response.ok)throw Error();take(await response.json());if(change)say('已保存，刷新后导航和设置跟着变',false,button('刷新',again))
}catch(e){if(change){paint();say('没保存上，请再点一次',true)}else if(!$('plgList').dataset.got){var none=document.querySelector('.plg-none');none.textContent='读不到插件列表 ';none.appendChild(button('重试',function(){ask()}));none.hidden=false}else say('读不到最新的开关状态',true)}})}
document.addEventListener('change',function(e){var row=e.target.matches&&e.target.matches('#plgSet .tn-sw')&&e.target.closest('.plg');if(row)ask({id:row.dataset.id,on:e.target.checked})});
document.addEventListener('input',function(e){if(e.target.id==='plgFind')sift()});
window.addEventListener('keydown',function(e){if(e.key!=='Escape'||e.isComposing||e.keyCode===229||e.target.id!=='plgFind')return;  // 先清空，再按一下才关设置；赶在别处接管 Esc 之前
e.preventDefault();e.stopImmediatePropagation();if(e.target.value){e.target.value='';sift()}else document.querySelector('#stg .stg-c').click()},true);
document.addEventListener('click',function(e){var t=e.target;if(!t.closest)return;
if(t.closest('#tnSet'))return ask();
if(t.closest('#stg .stg-tab[data-cat="plugins"]')){$('plgFind').value='';choose('all');if(!$('plgList').firstChild)ask();return}
if(!t.closest('#plgSet'))return;var hit=t.closest('.plg-o,[data-show],[data-go],[data-set],a.plg-b');if(!hit)return;
if(hit.matches('.plg-o'))open(hit.closest('.plg'),hit.getAttribute('aria-expanded')!=='true');
else if(hit.dataset.show)choose(hit.dataset.show);
else if(hit.dataset.go){var row=rows().find(function(r){return r.dataset.id===hit.dataset.go});if(row){$('plgFind').value='';choose('all');open(row,true);row.scrollIntoView({block:'center'});row.querySelector('.plg-o').focus({preventScroll:true})}}
else if(hit.dataset.set){var to=tab(hit.dataset.set);if(to)to.click();else say('刷新后才能设置',false,button('刷新',again))}
else if(!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey){var nav=Array.from(document.querySelectorAll('.tn a[href]')).find(function(a){return a.getAttribute('href')===hit.getAttribute('href')});if(nav){e.preventDefault();document.querySelector('#stg .stg-c').click();nav.click()}}});
window.tnPlugins=function(){var b=$('tnSet');if(!b)return;b.click();var t=tab('plugins');if(t)t.click()};
function came(){if(location.hash!=='#plugins')return;setTimeout(function(){history.replaceState(history.state,'',location.pathname+location.search);window.tnPlugins()},0)}  // 等别处按 # 变化收起设置的那段先跑完
addEventListener('hashchange',came);document.readyState==='loading'?document.addEventListener('DOMContentLoaded',came):came()
})()</script>""".replace("__ASK__", mirror_ui_ask.JS)
