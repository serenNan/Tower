"""会话输入框的全文/行首尾移动；CARET_JS 接在输入面板之后，不接管其已有键位。"""

CARET_JS = r"""
// ---- PageUp/Down 到全文首尾，Home/End 到逻辑行首尾；Shift 保持锚点 ----
function caRange(v,s,e,d,k,shift){var back=d==="backward",p=back?s:e,a=back?e:s,n;
if(k==="PageUp")n=0;else if(k==="PageDown")n=v.length;
else if(k==="Home")n=p?v.lastIndexOf("\n",p-1)+1:0;
else{n=v.indexOf("\n",p);if(n<0)n=v.length}
if(!shift)return[n,n,"none"];
return[Math.min(a,n),Math.max(a,n),n<a?"backward":"forward"]}
function caReveal(x,p){var cs=getComputedStyle(x),box=document.createElement("div"),mark=document.createElement("span");
box.style.cssText="position:fixed;left:-10000px;top:0;visibility:hidden;white-space:pre-wrap;overflow-wrap:break-word;box-sizing:border-box;border:0;";
["fontFamily","fontSize","fontWeight","fontStyle","fontVariant","lineHeight","letterSpacing","wordSpacing",
"textIndent","textTransform","textAlign","direction","tabSize","wordBreak","paddingTop","paddingBottom","paddingLeft","paddingRight"].forEach(function(k){box.style[k]=cs[k]});
box.style.width=x.clientWidth+"px";box.textContent=x.value.slice(0,p);
mark.textContent=x.value.slice(p)||"\u200b";box.appendChild(mark);document.body.appendChild(box);
try{var y=mark.offsetTop,h=parseFloat(cs.lineHeight)||parseFloat(cs.fontSize)*1.2;
if(y<x.scrollTop)x.scrollTop=y;else if(y+h>x.scrollTop+x.clientHeight)x.scrollTop=y+h-x.clientHeight}
finally{box.remove()}}
mounts.push(function(){if(!t)return;var x=t;
// slash 面板只接管 ↑↓/Tab/Enter；这四个键即使面板打开也移动草稿光标。
x.addEventListener("keydown",function(e){if(e.defaultPrevented||e.isComposing||e.keyCode===229||e.metaKey||e.ctrlKey||e.altKey||x.disabled||x.readOnly)return;
var k=e.key;if(k!=="PageUp"&&k!=="PageDown"&&k!=="Home"&&k!=="End")return;
var r=caRange(x.value,x.selectionStart,x.selectionEnd,x.selectionDirection,k,e.shiftKey);
e.preventDefault();x.setSelectionRange(r[0],r[1],r[2]);caReveal(x,r[2]==="backward"?r[0]:r[1])})});
"""
