"""guest_files_ui.py — 访客页的文件点击：交付件直接下载，讲解页在页内看、旁边给下载。
原生页点文件是「在主人电脑上用 App 打开」（POST /open），访客没这个权限、点了没反应；这里抢在原生脚本前接住点击，只在访客页注入，主人页不变。
下载前先 HEAD 问一声：文件改过或不给下时用提示条说明，不把整页换成一行 not found。微信里常拦下载，先说清怎么用浏览器打开。"""

ICON = ('<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 15V3"/><path d="m7 10 5 5 5-5"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/></svg>')

CSS = """
.session-file:has(.sf-file) .sf-share{display:grid!important;flex:0 0 44px}.session-file .sf-share:hover{color:var(--fg)}
.fcard .fc-rev{display:none}.sf-off{display:block;margin:4px 0;color:var(--mute);overflow-wrap:anywhere}
.sf-dl{flex:none;display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 10px;border:0;border-radius:8px;background:var(--sunk);color:var(--fg);font:inherit;font-size:13px;cursor:pointer}
.sf-dl:hover{background:var(--sel)}.sf-dl svg{width:15px;height:15px}
.sf-doc{position:fixed;inset:0;z-index:2147481000;display:flex;flex-direction:column;background:var(--bg);color:var(--fg);padding:env(safe-area-inset-top,0) 0 env(safe-area-inset-bottom,0)}
.sf-doc header{flex:none;display:flex;align-items:center;gap:8px;padding:6px 10px 6px 16px;border-bottom:1px solid var(--line)}
.sf-doc b{flex:1;min-width:0;font-size:15px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sf-doc header button{height:40px;padding:0 14px;font-size:14px}.sf-doc iframe{flex:1;min-height:0;width:100%;border:0;background:var(--bg)}
@media (pointer:coarse){.br-box.sf-wx .br-acts button{min-height:44px}}
"""

JS = r"""
(function(){
var DL=__ICON__,WX=/MicroMessenger/i.test(navigator.userAgent),wxOk=false,DENY='这个文件没有开放下载，需要的话请联系管理员';
var B='/share/'+location.pathname.split('/')[2],toast=window.__shToast;
function mk(t,c,x){var e=document.createElement(t);if(c)e.className=c;if(x)e.textContent=x;return e}
function wide(){return !!(window.matchMedia&&matchMedia('(min-width:1200px) and (orientation:landscape)').matches)}  // 再窄就盖一层整屏看，左右并排会把对话挤成一条
function own(u){return !u||u==='#'?'':u.indexOf(B+'/')===0?u:/^\/(?:f|session-file)\//.test(u)?B+u:''}
function check(u,ok,no){fetch(u,{method:'HEAD'}).then(function(r){if(r.ok)ok();else if(no&&r.status===404)no();else toast(r.status===404?'文件已更新或不再提供，请刷新页面再试':'没打开（'+r.status+'），请稍后再试')},function(){toast('网络不通，请稍后再试')})}
function save(u){var a=mk('a');a.href=u;a.download='';a.style.display='none';document.body.appendChild(a);a.click();a.remove()}
function wxTip(go){var o=mk('div','br-ov'),b=mk('div','br-box sf-wx'),acts=mk('div','br-acts'),no=mk('button','','取消'),yes=mk('button','pri','继续下载');
  b.setAttribute('role','dialog');b.setAttribute('aria-modal','true');b.append(mk('h3','','微信里可能下载不了'),mk('div','','点右上角「…」，选「在浏览器打开」，再点一次这个文件就能下载。'),acts);acts.append(no,yes);o.appendChild(b);
  function end(){o.remove();document.removeEventListener('keydown',key,true)}function key(e){if(e.key==='Escape'){e.stopPropagation();end()}}
  no.type=yes.type='button';no.onclick=end;yes.onclick=function(){wxOk=true;end();go()};o.onclick=function(e){if(e.target===o)end()};
  document.addEventListener('keydown',key,true);document.body.appendChild(o);yes.focus()}
function dl(u){u=own(u);if(!u)return toast(DENY);check(u,function(){if(WX&&!wxOk)wxTip(function(){save(u)});else save(u)})}
function dlBtn(url){var b=mk('button','sf-dl');b.type='button';b.innerHTML=DL;b.appendChild(mk('span','','下载'));b.onclick=function(){dl(url())};return b}
function sheet(url,title){var s=mk('div','sf-doc'),h=mk('header'),x=mk('button','sf-dl','关闭'),f=mk('iframe');x.type='button';s.setAttribute('role','dialog');s.setAttribute('aria-label',title);
  function end(){s.remove();document.removeEventListener('keydown',key,true)}function key(e){if(e.key==='Escape'&&!document.querySelector('.br-ov')){e.stopPropagation();end()}}
  x.onclick=end;f.title=title;f.src=url+'?embed=1';h.append(mk('b','',title),dlBtn(function(){return url+'?dl=1'}),x);s.append(h,f);document.addEventListener('keydown',key,true);document.body.appendChild(s);x.focus()}
function doc(key,url,title,raw){url=own(url||'/f/'+key.split('/').map(encodeURIComponent).join('/'));if(!url)return toast(DENY);
  check(url+'?embed=1',function(){if(wide()&&window.tnDocPane){var x=document.querySelector('#shchat:not([hidden]) .shc-x');if(x)x.click();window.tnDocPane.open(key,url,title)}else sheet(url,title)},raw&&function(){dl(raw)})}  // raw：卡片自带的下载地址，太早的卡片页内打不开时退回直接下载
function docKey(a){var m=/[?&]doc=([^&]+)/.exec(a.getAttribute('href')||'');try{return a.dataset.docKey||(m?decodeURIComponent(m[1]):'')}catch(e){return ''}}
function name(a){var b=a.querySelector('b')||a.querySelector('span:not(.sf-icon)');return ((b||a).textContent||'').replace(/^讲解页\s*·\s*/,'').trim()}
function arts(){return window.tnArts?window.tnArts.list():[]}
function home(p){return String(p||'').replace(/^\/Users\/[^/]+\//,'~/')}
function stop(e){e.preventDefault();e.stopImmediatePropagation()}
document.addEventListener('click',function(e){var t=e.target;if(!t||!t.closest||e.button)return;
  var card=t.closest('.session-file'),f=card&&t.closest('.sf-file,.sf-share'),k,x;
  if(f){stop(e);k=f.classList.contains('sf-file')?docKey(f):'';x=card.querySelector('.sf-share');x=x&&x.getAttribute('href');return k?doc(k,'',name(f),x):dl(x)}
  if(f=t.closest('.fcard')){stop(e);var p=home(f.dataset.path);x=arts().filter(function(a){return a.kind==='file'&&a.url&&home(a.path)===p})[0];return dl(x&&x.url)}
  if((f=t.closest('a.doclink'))&&(k=docKey(f))){stop(e);return doc(k,f.dataset.docUrl,f.dataset.docTitle||name(f))}
  if(f=t.closest('[data-aopen]')){x=arts().filter(function(a){return a.id===f.dataset.aopen})[0];if(!x||x.kind!=='file'&&x.kind!=='doc')return;stop(e);
    document.body.classList.remove('matopen');if(x.kind==='doc')doc(x.id.slice(2),x.url,x.title);else dl(x.url)}
},true);
// 右键不弹「用某某 App 打开」（那是主人电脑上的），留给浏览器自己的菜单
document.addEventListener('contextmenu',function(e){if(e.target.closest&&e.target.closest('.session-file,.fcard,[data-aopen]'))e.stopImmediatePropagation()},true);
// 左侧阅读区是原生件，展开后往标题栏补一个下载
document.addEventListener('DOMContentLoaded',function(){new MutationObserver(function(){var h=document.querySelector('.docpane .dph'),f=h&&h.parentNode.querySelector('iframe');
  if(h&&f&&!h.querySelector('.sf-dl'))h.insertBefore(dlBtn(function(){return (f.getAttribute('src')||'').split('?')[0]+'?dl=1'}),h.lastElementChild)}).observe(document.body,{attributes:true,attributeFilter:['class']})});
})();
""".replace("__ICON__", repr(ICON))


def label(markup):
    """卡片右边那格原是「分享原文件」（手机上转发用），访客页换成下载图标和说法。"""
    if 'class="sf-share"' not in markup:
        return markup
    from tower_app.features.web.chat import session_files
    return markup.replace(session_files.SHARE_ICON, ICON).replace("分享原文件", "下载")
