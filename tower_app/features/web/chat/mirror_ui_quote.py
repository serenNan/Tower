"""会话页选字引用：选中文字旁出「引用」钮，点它浮出小输入框（mirror_ui_pendpop），确认后加入待发列表（mirror_ui_pending）。共享 c/P/t 与 mounts/hooks。"""

QUOTE_CSS = """.tnquote{position:fixed;z-index:80;min-height:44px;padding:0 14px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--fg);box-shadow:var(--sh);font:600 14px/1 var(--sans);white-space:nowrap;user-select:none;-webkit-user-select:none;touch-action:manipulation}
.tnquote[hidden]{display:none}"""

QUOTE_JS = r"""
var qtBtn=null,qtTimer=0,qtPane="",qtSkip=null,qtRect=null,qtScrollHide="";
function qtStamp(){var s=window.getSelection();if(!s||s.rangeCount!==1||s.isCollapsed)return null;
var r=s.getRangeAt(0);return [r.startContainer,r.startOffset,r.endContainer,r.endOffset,s.toString()]}
function qtSame(a,b){return a&&b&&a.every(function(v,i){return v===b[i]})}
function qtHide(){clearTimeout(qtTimer);qtTimer=0;qtPane="";qtScrollHide="";if(qtBtn)qtBtn.hidden=true}
function qtDismiss(){qtSkip=qtStamp();qtHide()}
function qtVis(){var v=window.visualViewport,left=v?v.offsetLeft:0,top=v?v.offsetTop:0,w=v?v.width:window.innerWidth,h=v?v.height:window.innerHeight;
if(c&&typeof c.getBoundingClientRect==="function"){var cr=c.getBoundingClientRect();var l=Math.max(left,cr.left),t=Math.max(top,cr.top),r=Math.min(left+w,cr.right),b=Math.min(top+h,cr.bottom);if(r<=l||b<=t)return null;left=l;top=t;w=r-l;h=b-t}
return {left:left,top:top,w:w,h:h}}
function qtRelocate(){if(!qtPick())return;if(qtBtn&&!qtBtn.hidden)qtShow();else if(qtScrollHide&&qtScrollHide===P)qtShow()}
function qtInside(n){var e=n&&(n.nodeType===1?n:n.parentElement);return e&&(e.closest(".b.ai .in")||e.closest(".b.me:not(.guest,.pend,.rwcut) .in"))}
function qtEditor(){return t&&t.isConnected&&!t.disabled&&!t.readOnly}
function qtPick(){var s=window.getSelection();if(!qtEditor()||!c||!s||s.rangeCount!==1||s.isCollapsed)return null;
var r=s.getRangeAt(0),a=qtInside(r.startContainer),b=qtInside(r.endContainer),text=s.toString().trim();
if(!text||!a||a!==b||!a.isConnected||!c.contains(a)||!a.contains(r.commonAncestorContainer))return null;return {range:r,text:text}}
function qtShow(){var keep=qtScrollHide;qtHide();var pick=qtPick();if(!pick||qtSame(qtStamp(),qtSkip))return;var r=pick.range,v=qtVis();
if(!v){qtScrollHide=keep;return}
if(!qtBtn){qtBtn=document.createElement("button");qtBtn.type="button";qtBtn.className="tnquote";qtBtn.textContent="❝ 引用";
qtBtn.addEventListener("mousedown",function(e){e.preventDefault()});qtBtn.addEventListener("pointerdown",function(e){e.preventDefault()});
qtBtn.addEventListener("touchend",function(e){e.preventDefault();qtUse()},{passive:false});
qtBtn.addEventListener("click",qtUse);document.body.appendChild(qtBtn)}
var rects=r.getClientRects(),box=rects.length?rects[rects.length-1]:r.getBoundingClientRect(),first=rects.length?rects[0]:box;
var left=v.left,top=v.top,w=v.w,h=v.h;
if(first.top>=top+h||box.bottom<=top){qtHide();qtScrollHide=P;return}
if(!box.width&&!box.height||w<qtBtn.offsetWidth+16){qtHide();qtScrollHide=P;return}
qtBtn.hidden=false;var bw=qtBtn.offsetWidth,bh=qtBtn.offsetHeight,x=Math.max(left+8,Math.min(box.left,left+w-bw-8)),y=Math.max(top+8,box.bottom+10);
if(y+bh>top+h-8)y=first.top-bh-10;
if(y<top+8||y+bh>top+h-8){qtHide();qtScrollHide=P;return}
qtBtn.style.left=x+"px";qtBtn.style.top=y+"px";qtPane=P;qtScrollHide="";qtRect={left:box.left,top:box.top,right:box.right,bottom:box.bottom}}
function qtUse(){var pick=qtPick();if(!qtBtn||qtBtn.hidden||qtPane!==P||!pick){qtHide();return}
var text=pick.text.replace(/\r\n?/g,"\n"),rect=qtRect,s=window.getSelection();if(s)s.removeAllRanges();qtHide();
pdOpen({quote:text,value:"",anchor:rect,onOk:function(v){pdAddQuote(text,v)}})}
document.addEventListener("selectionchange",function(){clearTimeout(qtTimer);qtTimer=setTimeout(qtShow,120)});
document.addEventListener("pointerdown",function(e){if(e.target!==qtBtn)qtSkip=null});
document.addEventListener("scroll",qtRelocate,true);window.addEventListener("resize",qtRelocate);
if(window.visualViewport){window.visualViewport.addEventListener("resize",qtRelocate);window.visualViewport.addEventListener("scroll",qtRelocate)}
mounts.push(qtDismiss);hooks.push(qtDismiss);
"""
