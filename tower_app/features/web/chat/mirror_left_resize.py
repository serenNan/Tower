"""桌面左栏的拖动分隔线，管家与会话列表各自记住宽度。"""

CSS = """
.left-resize{display:none}
@media(min-width:900px) and (orientation:landscape){
.left-resize{display:block;position:absolute;z-index:32;top:0;bottom:0;left:var(--left-size);
 width:10px;margin-left:-5px;cursor:col-resize;touch-action:none}
.left-resize:hover,.left-resize:focus-visible,html.resizing-left .left-resize{
 background:linear-gradient(90deg,transparent 4px,var(--faint) 4px,var(--faint) 6px,transparent 6px)}
}
html.resizing-left *{user-select:none!important;-webkit-user-select:none!important}
html.resizing-left iframe{pointer-events:none!important}
html.resizing-left .side,html.resizing-left .st-left,html.resizing-left .st-wrap{transition:none!important}
"""

JS = """
(function(){
var sidebar=document.querySelector(".st-wrap > .st-left,.wrap > .side");
if(!sidebar||document.body.classList.contains("emb"))return;
var wrap=sidebar.parentElement,root=document.documentElement;
var key=sidebar.classList.contains("st-left")?"tower-steward-left-width":"tower-sessions-left-width";
var handle=document.createElement("div"),drag=null;
handle.className="left-resize";handle.tabIndex=0;
handle.setAttribute("role","separator");handle.setAttribute("aria-orientation","vertical");
handle.setAttribute("aria-label","调整左栏宽度");handle.title="左右拖动调整左栏宽度，双击恢复";
wrap.appendChild(handle);
function maximum(){return Math.max(160,Math.min(520,wrap.clientWidth-440))}
function apply(width){
var size=Math.round(Math.min(maximum(),Math.max(160,width)));
root.style.setProperty("--preferred-left",size+"px");return size
}
function persist(value){try{if(value===null)localStorage.removeItem(key);else localStorage.setItem(key,value)}catch(e){}}
function updateValue(){handle.setAttribute("aria-valuemin","160");handle.setAttribute("aria-valuemax",String(maximum()));
handle.setAttribute("aria-valuenow",String(Math.round(sidebar.getBoundingClientRect().width)))}
try{var stored=Number(localStorage.getItem(key));if(stored>0)root.style.setProperty("--preferred-left",stored+"px")}catch(e){}
handle.addEventListener("focus",updateValue);
handle.addEventListener("pointerdown",function(e){
if(e.button!==0||!e.isPrimary)return;e.preventDefault();
drag={id:e.pointerId,x:e.clientX,width:sidebar.getBoundingClientRect().width};
handle.setPointerCapture(e.pointerId);root.classList.add("resizing-left");
window.addEventListener("blur",end)
});
handle.addEventListener("pointermove",function(e){
if(drag&&e.pointerId===drag.id)drag.size=apply(drag.width+e.clientX-drag.x)
});
function end(){if(!drag)return;if(drag.size)persist(drag.size);drag=null;
root.classList.remove("resizing-left");window.removeEventListener("blur",end);updateValue()}
["lostpointercapture","pointerup","pointercancel"].forEach(function(event){handle.addEventListener(event,end)});
handle.addEventListener("dblclick",function(){persist(null);root.style.removeProperty("--preferred-left");updateValue()});
handle.addEventListener("keydown",function(e){if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight")return;
e.preventDefault();persist(apply(sidebar.getBoundingClientRect().width+(e.key==="ArrowLeft"?-16:16)));updateValue()});
})();
"""
