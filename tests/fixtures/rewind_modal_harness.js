var window=globalThis;
var P="pane",FEED="/s/pane/m",calls=[],timers=[],now=1000,deferStop=false;
var saved={},sessionStorage={getItem:function(k){return saved[k]},setItem:function(k,v){saved[k]=v},removeItem:function(k){delete saved[k]}};
var note={textContent:""},LAST={status:"在跑"};
function el(tag){var e={tagName:tag,children:[],dataset:{},style:{},className:"",_txt:"",hidden:false,disabled:false,
type:"",title:"",onclick:null,selectionStart:0,selectionEnd:0,parentNode:null,
appendChild:function(c){this.children.push(c);c.parentNode=this;return c},
removeChild:function(c){this.children=this.children.filter(function(x){return x!==c});c.parentNode=null;return c},
insertBefore:function(c,ref){this.children.unshift(c);c.parentNode=this;return c},
setAttribute:function(){},addEventListener:function(){},removeEventListener:function(){},
focus:function(){document.activeElement=this},blur:function(){},
classList:{add:function(k){if((" "+e.className+" ").indexOf(" "+k+" ")<0)e.className=(e.className+" "+k).trim()},
remove:function(k){e.className=e.className.split(/\s+/).filter(function(x){return x&&x!==k}).join(" ")},
contains:function(k){return (" "+e.className+" ").indexOf(" "+k+" ")>=0}},
querySelectorAll:function(sel){return all(e,sel)},
querySelector:function(sel){return all(e,sel)[0]||null},
scrollIntoView:function(){}};
Object.defineProperty(e,"textContent",{get:function(){return e._txt},
set:function(v){e._txt=String(v);e.children.length=0}});return e}
function match(e,sel){var neg=false,nots=[];
sel=sel.replace(/:not\(([^)]*)\)/g,function(_,x){nots.push(x);return ""});
if(sel==="[disabled]")return !!e.disabled;
var ok=sel.charAt(0)==="."?sel.slice(1).split(".").every(function(k){return (" "+e.className+" ").indexOf(" "+k+" ")>=0}):(e.tagName||"").toLowerCase()===sel.toLowerCase();
if(!ok)return false;
return nots.every(function(x){return !match(e,x)});
}
function all(root,sel){var out=[];(function walk(n){n.children.forEach(function(c){if(match(c,sel))out.push(c);walk(c)})})(root);return out}
var MOUNTROOT=el("body");
var document={createElement:el,body:MOUNTROOT,activeElement:null,addEventListener:function(){},
querySelectorAll:function(sel){return all(rwP||MOUNTROOT,sel)},
querySelector:function(sel){return all(rwP||MOUNTROOT,sel)[0]||null}};
var c=el("div"),main=el("main"),f={dataset:{tok:"t"},parentNode:main,addEventListener:function(){},removeEventListener:function(){}};
var t=el("textarea");t.value="";t.setSelectionRange=function(){};document.activeElement=t;/* 真 textarea 有它，rwDone 回填后要移光标 */
Date.now=function(){return now};
// stop 可控：deferStop=true 时 stop 的 promise 先挂着，由测试决定什么时候 settle
var stopQ=null,stopReply={ok:true,status:202,txt:"ok"},openReply=null,undoReply={ok:true,status:200,txt:'{"text":"x","restored":true,"stopped":true}'};
function fetch(u,o){var body=o&&o.body?JSON.parse(o.body):null;calls.push({u:u,body:body});
if(/\/undo$/.test(u)){var ur=undoReply;
 return Promise.resolve({ok:ur.ok,status:ur.status,text:function(){return Promise.resolve(ur.txt)}})}
if(/\/stop$/.test(u)){
 var reply=stopReply;
 var p=Promise.resolve({ok:reply.ok,status:reply.status,text:function(){return Promise.resolve(reply.txt)}});
 if(deferStop){stopQ={};var held=new Promise(function(res){stopQ.res=res});return held.then(function(){return p})}
 return p}
var txt="ok",st=202;
if(/\/rewind$/.test(u)){st=200;
 if(body.op==="open"){if(openReply){st=openReply.status;txt=openReply.txt}else txt=JSON.stringify({level:"list",items:[]})}
 else if(body.op==="pick"&&body.id==="fail"){st=409;txt="这条消息不在当前对话分支里"}
 else if(body.op==="pick"&&body.id)txt=JSON.stringify({done:true,id:body.id,text:body.id==="turn-1"?"甲甲":"乙乙",
  label:body.id==="pi-1"?"No summary":"Restore conversation"});
 else if(body.op==="pick")txt=JSON.stringify({level:"action",text:body.text,opts:[{n:1,t:"Restore conversation",ok:true},{n:2,t:"Never mind",ok:true}]});
 else if(body.op==="act")txt=JSON.stringify({done:true,text:"乙乙",label:"Restore conversation"});
 else txt=JSON.stringify({ok:true})}
return Promise.resolve({ok:st<400,status:st,text:function(){return Promise.resolve(txt)}})}
function setTimeout(fn,ms){timers.push({fn:fn,ms:ms});return timers.length}
function clearTimeout(){}
var inC={hidden:true};
function inOpen(){return false}
function inFire(){}
function inHist(cb){cb([])}
function poll(){}
function grow(){}
var esBusy=false,esLabels={},esJobs={},esLast=null,esc0=null;
var atts=[],scAttUrls=function(list){return (list||[]).map(function(a){a.url="blob:"+a.f.name;return a})};
function cards(){}
var hooks=[],mounts=[];
function flush(){var p=Promise.resolve();for(var i=0;i<20;i++)p=p.then(function(){});return p}
function drain(){var n=0;while(timers.length&&n++<50){var x=timers.shift();x.fn()}}
function esc(o){o=o||{};window.tnEsc({key:"Escape",preventDefault:function(){},stopImmediatePropagation:function(){},
 isComposing:!!o.composing,keyCode:o.composing?229:27,repeat:!!o.repeat})}
function bubble(cls,id){var b=el("div");b.className=cls;b.dataset.id=id;c.appendChild(b);return b}
function escBtn(){return (document.body.children||[]).filter(function(b){return b.textContent==="取回原话"})[0]||null}
// 建一条「刚发出去」的乐观气泡：esTrack 靠它取 id/候选，scUnsent 靠 _sc 判状态
function sent(txt,id,state){var b=bubble("b me pend",id||"s-"+txt);b._sc={id:id||"s-"+txt,pane:P,identity:"i",text:txt,
state:state||"delivered",attachments:[],at:now};b.dataset.raw=txt;return b}
function btn(label){return (document.body.children||[]).filter(function(b){return b.textContent===label})[0]||null}
