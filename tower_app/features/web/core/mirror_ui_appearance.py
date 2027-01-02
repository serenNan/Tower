"""全站外观控制：沿用各页原有配色，只切换颜色模式媒体条件。"""

MODES = (('system', '跟随系统'), ('light', '浅色'), ('dark', '深色'))
PANEL = ('<h4>外观</h4><div class="stg-lv stg-appearance" role="group" aria-label="外观">'
         + ''.join(f'<button type="button" data-appearance="{value}" aria-pressed="false">{label}</button>'
                   for value, label in MODES) + '</div>')

# 分段按钮样式：设置弹层（外观、字体大小）和访客页的主题弹层共用
PANEL_CSS = '''.stg-lv{display:grid;grid-template-columns:repeat(5,1fr);gap:6px}.stg-lv button{display:flex;flex-direction:column;align-items:center;gap:2px;padding:9px 0;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:600 14px var(--sans);cursor:pointer}
.stg-lv small{font-size:11px;font-weight:400;color:var(--mute)}.stg-lv button[aria-pressed=true]{background:var(--fg);color:var(--bg);border-color:var(--fg)}.stg-lv button[aria-pressed=true] small{color:inherit}
.stg-appearance{grid-template-columns:repeat(3,1fr);margin-bottom:16px}
'''

JS = r'''(function(){
if(window.tnAppearance)return;
var key='tn-appearance',mode='system',original=new WeakMap();
var system=matchMedia('(prefers-color-scheme: dark)');
var scheme=/\(\s*prefers-color-scheme\s*:\s*(dark|light)\s*\)/gi;
function valid(value){return ['system','light','dark'].indexOf(value)>=0?value:'system'}
try{mode=valid(localStorage.getItem(key))}catch(e){}
function rewrite(text){
 if(mode==='system')return text;
 // 单条件沿用 all/not all；复合规则只替换颜色条件，保留屏宽、打印等其它约束。
 var single=/^\s*\(\s*prefers-color-scheme\s*:\s*(dark|light)\s*\)\s*$/i.exec(text);
 if(single)return single[1].toLowerCase()===mode?'all':'not all';
 return text.replace(scheme,function(_,value){return value.toLowerCase()===mode?'(min-width: 0px)':'(width < 0px)'})
}
function media(owner){
 var text=original.get(owner);
 if(text===undefined){text=owner.media.mediaText;if(/prefers-color-scheme\s*:/i.test(text))original.set(owner,text)}
 if(original.has(owner)){var next=rewrite(text);if(owner.media.mediaText!==next)owner.media.mediaText=next}
}
function rules(list){
 Array.prototype.forEach.call(list,function(rule){
  if(rule.type===4)media(rule);
  if(rule.cssRules)rules(rule.cssRules);
  if(rule.styleSheet)sheet(rule.styleSheet);
 })
}
function sheet(value){try{media(value);rules(value.cssRules)}catch(e){/* 跨域样式表不允许读规则。 */}}
function mark(){document.querySelectorAll('[data-appearance]').forEach(function(button){
 button.setAttribute('aria-pressed',button.dataset.appearance===mode?'true':'false')
})}
function apply(){
 document.documentElement.dataset.theme=mode==='system'?(system.matches?'dark':'light'):mode;
 document.documentElement.style.colorScheme=mode==='system'?'light dark':mode;
 Array.prototype.forEach.call(document.styleSheets,sheet);mark()
}
function set(value){mode=valid(value);try{localStorage.setItem(key,mode)}catch(e){}apply()}
window.tnAppearance={set:set,apply:apply};
document.addEventListener('click',function(event){
 var button=event.target.closest&&event.target.closest('#stg [data-appearance]');
 if(button)set(button.dataset.appearance);
 else if(event.target.closest&&event.target.closest('#tnSet'))mark()
});
function styleNode(node){return node.nodeType===1&&node.matches('style,link[rel~="stylesheet"]')}
var styles=new MutationObserver(function(records){
 if(records.some(function(record){return Array.prototype.some.call(record.addedNodes,styleNode)}))apply()
});
// 批注/决策样式追加到 head；导航离线条和嵌入会话样式也会直放 body。
styles.observe(document.head,{childList:true});
function watchBody(){if(document.body)styles.observe(document.body,{childList:true});apply()}
if(document.body)watchBody();
document.addEventListener('load',function(event){if(event.target.matches&&event.target.matches('link[rel~="stylesheet"]'))apply()},true);
document.addEventListener('DOMContentLoaded',watchBody,{once:true});
window.addEventListener('storage',function(event){if(event.key===key||event.key===null){mode=valid(event.newValue);apply()}});
system.addEventListener('change',function(){if(mode==='system')apply()});
apply();
})()'''

HEAD = '<script id="mirror-appearance">' + JS + '</script>'
