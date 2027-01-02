"""自动换新版之前，页面自己说一声现在行不行：没有草稿可还原的几页，字没发、弹窗开着就先不换。

电脑上这几页嵌在会话页的格子里，刷新由最外层统一做，它挨个来问每一层的 __towerHold；语音忙着时也接在这一问上。
打过的字存成了（请求内容里有它、回的也是成了）、或改回了原样，就不再拦；搜索框不算，不然过滤着的页面永远换不了。"""
from tower_app.features.web.core.mirror_plugins import RELOAD_PAGES

PATHS = tuple(RELOAD_PAGES)

JS = r"""(function(){
var typed=new Set(),was=new WeakMap(),send=window.fetch;      // was：动手改之前写着什么
function text(f){return typeof f.defaultValue==='string'&&!/^(checkbox|radio|range|search)$/.test(f.type)}
document.addEventListener('focusin',function(e){var f=e.target;if(text(f)&&!typed.has(f))was.set(f,f.value)},true);
document.addEventListener('input',function(e){if(text(e.target))typed.add(e.target)},true);
function lines(f){return f.value.split('\n').map(function(s){return s.trim()}).filter(Boolean)}
window.fetch=function(url,options){
 var body=options&&options.body,words='';
 if(typeof body==='string')words=/"action":"try"/.test(body)?'':body;      // 试判只是试，没存
 else if(body instanceof URLSearchParams||body instanceof FormData)body.forEach(function(v){words+=JSON.stringify(String(v))});
 var sent=!words?[]:Array.from(typed).filter(function(f){return lines(f).every(function(s){return words.indexOf(JSON.stringify(s).slice(1,-1))>=0})}).map(function(f){return [f,f.value]});
 return send.apply(this,arguments).then(function(r){
  if(r.ok&&sent.length)r.clone().json().catch(function(){return {}}).then(function(data){if(data&&data.ok===false)return;
   sent.forEach(function(one){if(one[0].value===one[1]){typed.delete(one[0]);was.set(one[0],one[1])}})});
  return r});
};
window.__towerHold=function(){
 typed.forEach(function(f){if(!f.isConnected||!f.value.trim()||f.value===(was.has(f)?was.get(f):f.defaultValue))typed.delete(f)});
 return Array.from(typed).some(function(f){return !f.closest('#stg[hidden],.sheet[hidden],dialog:not([open])')})||
  Array.from(document.querySelectorAll('dialog[open],[role=dialog],[role=alertdialog]')).some(function(d){return d.checkVisibility({visibilityProperty:true})});
};
})()"""


def script(path):
    return f'<script id="mirror-hold">{JS}</script>' if path in PATHS else ''
