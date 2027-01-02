"""公共复制：App 等原生写入回执，浏览器用 Clipboard API / 选区回退。"""

JS = r"""
(function(){if(window.tnCopy)return;var pending=Object.create(null),seq=0;
window.tnCopyResult=function(id,ok){var p=pending[id];if(!p)return;delete pending[id];clearTimeout(p.timer);
if(ok===true)p.resolve();else p.reject(Error("复制失败"))};
function legacy(txt){return new Promise(function(resolve,reject){
var ta=document.createElement("textarea"),active=document.activeElement,s=window.getSelection(),ranges=[];
if(s)for(var i=0;i<s.rangeCount;i++)ranges.push(s.getRangeAt(i).cloneRange());
try{ta.value=txt;ta.style.cssText="position:fixed;top:0;left:0;opacity:0";document.body.appendChild(ta);
ta.focus();ta.select();ta.setSelectionRange(0,txt.length);
if(document.execCommand("copy"))resolve();else reject(Error("请手动复制"))}
catch(e){reject(e)}finally{ta.remove();if(active&&active.focus)active.focus({preventScroll:true});
if(s){s.removeAllRanges();ranges.forEach(function(r){s.addRange(r)})}}})}
window.tnCopy=function(txt){
var tower=window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.tower;
if(/TowerApp\//.test(navigator.userAgent)&&tower)return new Promise(function(resolve,reject){
var id="c"+Date.now()+"-"+(++seq),p={resolve:resolve,reject:reject};pending[id]=p;
p.timer=setTimeout(function(){window.tnCopyResult(id,false)},3000);
try{tower.postMessage({type:"copy",text:txt,id:id})}catch(e){window.tnCopyResult(id,false)}});
try{if(window.isSecureContext&&navigator.clipboard&&typeof navigator.clipboard.writeText==="function")
return navigator.clipboard.writeText(txt).catch(function(){return legacy(txt)})}catch(e){}
return legacy(txt)};
})();
"""
