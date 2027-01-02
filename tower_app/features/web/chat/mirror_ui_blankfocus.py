"""会话回复框常驻聚焦；沿用 document 委托，保留正文选区与其他编辑控件。"""

BF_JS = r"""
if(!window.__tnBlankFocus){window.__tnBlankFocus=1;
var bfComposing=false,bfDown=null;
function bfSelected(){var s=window.getSelection();return s&&!s.isCollapsed}
function bfEditable(x){return x&&(/^(INPUT|TEXTAREA|SELECT|IFRAME)$/.test(x.tagName)||x.isContentEditable||
x.closest&&x.closest('dialog,[role=dialog],[contenteditable]:not([contenteditable=false])'))}
function bfTarget(){var m=document.getElementById('main'),x=m&&m.querySelector('#txt');
// busy 而没有 seen：眼前还是上一条会话。秒显旧内容时两个都有，已经是目标会话了，可以打字
if(!m||m.classList.contains('busy')&&!m.classList.contains('seen')||m.dataset.view&&m.dataset.view!=='chat'||!x||!x.isConnected||x.disabled||x.readOnly)return null;
return x}
// 收起的 <details> 里的弹层（机器状态）仍有布局框，getClientRects 判不出来，单独排除。
function bfShown(d,q){return Array.prototype.some.call(d.querySelectorAll(q),function(n){
return !n.hidden&&!n.closest('details:not([open])')&&n.getClientRects().length})}
function bfBlocked(x,target){var a=document.activeElement;
if(document.hidden||bfComposing||bfEditable(a)&&a!==x||bfEditable(target)&&target!==x)return true;
return bfShown(document,'dialog,[role=dialog],.cfm,.rwp,.qd,.lb,.lt-menu[role=menu],tower-voice>[role=menu]')}
function bfFocus(x,keyboard){if(!x||x!==bfTarget()||bfBlocked(x)||!keyboard&&(matchMedia('(pointer: coarse)').matches||bfSelected()||
document.hasFocus&&!document.hasFocus()))return false;
if(document.activeElement!==x){var s=x.selectionStart,e=x.selectionEnd,d=x.selectionDirection;
x.focus({preventScroll:true});x.setSelectionRange(s,e,d)}return true}
function bfLater(){var x=bfTarget(),p=P,u=location.href;
setTimeout(function(){if(p===P&&u===location.href&&x===bfTarget())bfFocus(x,false)},0)}
/* 切到一条会话（或首屏打开）：光标直接就位。选区是上一页留下的，不算数；休眠、不能发的会话不聚焦 */
var bfAsk=0,bfSeen=null;
function bfReady(x){return !(x.form&&x.form.dataset.canSend==='0')&&!document.getElementById('main').querySelector('[data-sl-state=sleeping]')}
/* 嵌在别的页里：焦点在外层，自己的 hasFocus 是假的。外层开口要过（tnInputFocus）、
   且一层层往外都没在别处打字、没开弹窗，才算数；5 秒没用上就作废，不会过后突然抢 */
function bfAsked(){return Date.now()-bfAsk<5000}
function bfHere(){if(!document.hasFocus||document.hasFocus())return true;if(window.parent===window||!bfAsked())return false;
try{for(var w=window,d;w.parent!==w;w=w.parent){d=w.parent.document;var a=d.activeElement;
if(bfEditable(a)&&a!==w.frameElement||bfShown(d,'dialog,[role=dialog]'))return false}return d.hasFocus()}catch(e){return false}}
function bfArrive(){var p=P,u=location.href;setTimeout(function(){var x=bfTarget();
if(p!==P||u!==location.href||!x||!bfReady(x)||matchMedia('(pointer: coarse)').matches||bfBlocked(x)||bfShown(document,'.cs-bar')||!bfHere())return;
bfAsk=0;if(document.activeElement===x)return;x.focus({preventScroll:true})},0)}
window.tnInputFocus=function(){bfAsk=Date.now();bfArrive()};
function bfInsert(x,v,back){var s=x.selectionStart,e=x.selectionEnd;
if(back&&s===e&&s){s--;if(s&&/[\uDC00-\uDFFF]/.test(x.value.charAt(s))&&/[\uD800-\uDBFF]/.test(x.value.charAt(s-1)))s--}
x.setRangeText(v,s,e,'end');x.dispatchEvent(new Event('input',{bubbles:true}))}
document.addEventListener("pointerdown",function(e){bfDown=null;
if(e.button===0&&e.isPrimary!==false&&e.pointerType!=="touch")bfDown={x:bfTarget(),p:P,u:location.href}
},true);
document.addEventListener("pointercancel",function(){bfDown=null},true);
document.addEventListener("click",function(e){var d=bfDown;bfDown=null;
if(e.button!==0||e.pointerType==="touch"||bfEditable(e.target))return;
if(d&&(d.x!==bfTarget()||d.p!==P||d.u!==location.href))return;
// 不取消默认动作；按钮、链接、工具卡先执行，再检查选区和新焦点。
bfLater()
},true);
document.addEventListener('keydown',function(e){var x=bfTarget(),k=e.key;
if(!x||e.defaultPrevented||document.activeElement===x||bfBlocked(x,e.target)||e.isComposing)return;
var a=document.activeElement;
if(!bfSelected()&&a&&a.closest&&a.closest('button,a,summary,[role=button]'))return;
// IME 预备键只预先恢复焦点；已开始组字时绝不改焦点或合成字符。
if(e.keyCode===229||k==='Process'||k==='Dead'){bfFocus(x,true);return}
if((e.metaKey||e.ctrlKey)&&!e.altKey&&k&&k.toLowerCase()==='v'){bfFocus(x,true);return}
if(e.metaKey||e.ctrlKey||e.altKey)return;
var printable=k&&Array.from(k).length===1;
if(!printable&&k!=='Backspace'&&k!=='Enter'||!bfFocus(x,true))return;
e.preventDefault();
if(k==='Enter'&&e.shiftKey)bfInsert(x,'\n',false);
else if(k==='Enter')x.dispatchEvent(new KeyboardEvent('keydown',{key:k,code:'Enter',bubbles:true,cancelable:true}));
else bfInsert(x,printable?k:'',k==='Backspace')
},true);
document.addEventListener('paste',function(e){var x=bfTarget();
if(e.defaultPrevented||!x||e.target===x||bfBlocked(x,e.target)||!e.clipboardData||!bfFocus(x,true))return;
// 合成 paste 让附件处理器先接手；文本默认动作无法合成，单独补入一次。
e.preventDefault();var forwarded=new ClipboardEvent('paste',{clipboardData:e.clipboardData,bubbles:true,cancelable:true});
if(x.dispatchEvent(forwarded))bfInsert(x,e.clipboardData.getData('text/plain'),false)
},true);
document.addEventListener('compositionstart',function(e){var x=bfTarget();
if(x&&e.target!==x&&!bfBlocked(x,e.target))bfFocus(x,true);bfComposing=true
},true);
document.addEventListener('compositionend',function(){bfComposing=false},true);
window.addEventListener('focus',bfLater);
document.addEventListener('visibilitychange',function(){if(!document.hidden)bfLater()});
}
mounts.push(function(){if(t)t.setSelectionRange(t.value.length,t.value.length);if(P!==bfSeen||bfAsked()){bfSeen=P;bfArrive()}else if(t&&bfReady(t))bfLater()});
"""
