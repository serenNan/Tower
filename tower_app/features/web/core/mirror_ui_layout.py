"""mirror_ui_layout.py — 设置里的「布局」：自动（按屏幕宽度，默认）/ 平板布局 / 电脑布局，按设备存 localStorage，不进服务端。
做法：全站断点只有 (min|max)-width 和 orientation 两类，非自动时 head 脚本把 @media 里这两类条件按「虚拟屏」改写成恒真/恒假
（电脑 = 1280 宽横屏，平板 = 820 宽竖屏；手法同 mirror_ui_appearance 改写配色条件），再包一层 matchMedia 让 JS 里的宽度判断一致；
电脑布局另把 viewport 的 width 设成 1280，iPad 整页按桌面宽度缩放渲染。切换后刷新一次生效。手机（短边 <600）不适用，选项隐藏、存的值忽略。
自动模式脚本啥都不挂（不观察、不改写）。"""

MODES = (("auto", "自动"), ("tablet", "平板布局"), ("desktop", "电脑布局"))
PANEL = ('<div class="stg-layout-box" id="stgLayoutBox"><h4>布局</h4><div class="stg-lv stg-layout" role="group" aria-label="布局">'
         + "".join(f'<button type="button" data-layout="{v}" aria-pressed="false">{n}</button>' for v, n in MODES)
         + "</div><small>只影响这台设备，切换后会自动刷新一次。</small></div>")
CSS = (".stg-lv.stg-layout{grid-template-columns:repeat(3,1fr);margin-bottom:6px}"
       ".stg-layout-box small{display:block;margin:0 0 16px;font-size:12px;color:var(--mute)}")

JS = r'''(function(){
if(window.tnLayout)return;
var key='tn-layout',pref='auto',mode,orig=new WeakMap(),NO='(min-width:100000px)',YES='(min-width:0px)';
var W={desktop:1280,tablet:820},LAND={desktop:'landscape',tablet:'portrait'};
function valid(v){return v==='tablet'||v==='desktop'?v:'auto'}
function phone(){try{return Math.min(screen.width,screen.height)<600}catch(e){return false}}
try{pref=valid(localStorage.getItem(key))}catch(e){}
mode=phone()?'auto':pref;
function rewrite(q,m){
 if(!m||m==='auto')return q;
 return String(q).replace(/\(\s*(min|max)-width\s*:\s*(\d+(?:\.\d+)?)px\s*\)/gi,function(_,k,n){
  return (k.toLowerCase()==='min'?+n<=W[m]:+n>=W[m])?YES:NO
 }).replace(/\(\s*orientation\s*:\s*(portrait|landscape)\s*\)/gi,function(_,o){return o.toLowerCase()===LAND[m]?YES:NO})
}
window.tnLayout={rewrite:rewrite,mode:mode,apply:mode==='auto'?null:apply};
function mark(){
 var box=document.getElementById('stgLayoutBox');if(box)box.hidden=phone();
 document.querySelectorAll('#stg [data-layout]').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.layout===pref?'true':'false')})
}
document.addEventListener('click',function(e){
 var t=e.target,b=t.closest&&t.closest('#stg [data-layout]');
 if(b){var v=valid(b.dataset.layout);if(v!==pref){try{localStorage.setItem(key,v)}catch(x){}location.reload()}}
 else if(t.closest&&t.closest('#tnSet'))mark()
});
if(mode==='auto')return;
var mm=window.matchMedia;window.matchMedia=function(q){return mm.call(window,rewrite(q,mode))};
function media(owner){
 var text=orig.get(owner);
 if(text===undefined){text=owner.media.mediaText;if(/(?:width|orientation)\s*:/i.test(text))orig.set(owner,text)}
 if(orig.has(owner)){var next=rewrite(text,mode);if(owner.media.mediaText!==next)owner.media.mediaText=next}
}
function rules(list){Array.prototype.forEach.call(list,function(r){if(r.type===4)media(r);if(r.cssRules)rules(r.cssRules);if(r.styleSheet)sheet(r.styleSheet)})}
function sheet(s){try{media(s);rules(s.cssRules)}catch(e){/* 跨域样式表读不了规则 */}}
function apply(){
 var m=document.querySelector&&document.querySelector('meta[name=viewport]');
 if(m&&mode==='desktop'&&m.content!=='width=1280,user-scalable=no,viewport-fit=cover')m.content='width=1280,user-scalable=no,viewport-fit=cover';
 Array.prototype.forEach.call(document.styleSheets,sheet)
}
function node(n){return n.nodeType===1&&n.matches('style,link[rel~="stylesheet"],meta[name=viewport]')}
var obs=new MutationObserver(function(rs){if(rs.some(function(r){return Array.prototype.some.call(r.addedNodes,node)}))apply()});
if(document.head)obs.observe(document.head,{childList:true});
document.addEventListener('DOMContentLoaded',function(){if(document.body)obs.observe(document.body,{childList:true});apply()},{once:true});
document.addEventListener('load',function(e){if(e.target.matches&&e.target.matches('link[rel~="stylesheet"]'))apply()},true);
apply()
})()'''

HEAD = '<script id="mirror-layout">' + JS + '</script>'
