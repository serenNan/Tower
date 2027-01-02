"""ui_modal_js.py — 会话页「分享」弹窗的前端脚本（无外部资源；只借用会话页的 tnCopy 复制和 towerAsk 弹框）。
弹窗由脚本在点击时挂到 body 末尾，所有动态文字一律 textContent，不拼 HTML；POST 统一带 X-Board-Token（取 body[data-csrf]）。
这段拼进会话页已有脚本的中间（__EXT__），自己不带 script 标签，首尾留分号。"""

JS = r"""
;(function(){var g=typeof window!=="undefined"?window:globalThis;if(g.__tnShare)return;g.__tnShare=1;
var ov=null,busySel=false,pane="",gen=0,timer=0,made=null,seenList=false;
var PERMS=[["readonly","只读","朋友只能看，发不了消息"],["approve","审批后发送","朋友发的每条消息先给你看，你点同意才发进会话"],["direct","直接发送","朋友的话直接进这个会话，请只发给可信的人"]];
function permOf(s){return s.mode!=="interactive"?"readonly":s.exec_policy==="direct"?"direct":"approve"}
function permBody(v){return{mode:v==="readonly"?"readonly":"interactive",exec_policy:v==="direct"?"direct":"approve"}}
function permName(v){return PERMS.filter(function(x){return x[0]===v})[0][1]}
var ACCS=[["turn","沙箱·原会话","访客那一轮只能动项目文件、不能联网和用插件；你一发话就恢复全权限"],["session","沙箱·单开会话","另开一个只看得到项目副本的新会话给访客，最安全；它看不到你之前的对话"],["full","全权限","访客的话用你这个会话的完整权限执行，只发给完全信得过的人"]];
var STYLES=[["chat","纯聊天","只有双方的话和成品文件，像聊天软件"],["std","标准","多一行进度和用时，不显示命令和代码"],["dev","程序员详细","工具调用、改动、任务列表都展示，方便复核"]];
var TERMS=[["1","1 小时"],["24","24 小时"],["168","7 天"],["720","30 天"],["0","永不过期"]],openTerm="",openSwap="",swapSet={},toolsFor=null;
function accName(v){var x=ACCS.filter(function(a){return a[0]===v})[0];return x?x[1]:"全权限"}
function isClaude(){var m=document.getElementById("modelbar"),a=m&&m.dataset&&m.dataset.agent;return !a||["claude","pi","opencode","antigravity","codex"].indexOf(a.toLowerCase())>=0}
function tok(){var b=document.body;return b&&b.dataset&&b.dataset.csrf||""}
function h(tag,a,kids){var e=document.createElement(tag);a=a||{};Object.keys(a).forEach(function(k){var v=a[k];
if(k==="text")e.textContent=v;else if(k==="class")e.className=v;else if(k==="checked"||k==="disabled"||k==="hidden"||k==="value")e[k]=v;else e.setAttribute(k,v)});
(kids||[]).forEach(function(c){if(c!=null)e.appendChild(typeof c==="string"?document.createTextNode(c):c)});return e}
function api(method,path,body){var o={method:method,credentials:"same-origin",cache:"no-store",headers:{}};
if(method==="POST"){o.headers["Content-Type"]="application/json";o.headers["X-Board-Token"]=tok();o.body=JSON.stringify(body||{})}
return fetch(path,o).then(function(r){return r.json().catch(function(){return{}}).then(function(d){return{ok:r.ok,status:r.status,d:d||{}}})})
.catch(function(){return{ok:false,status:0,d:{error:"网络不通，请重试"}}})}
function q(n){return ov&&ov.querySelector('[data-sh="'+n+'"]')}
function put(n,kids){var e=q(n);if(!e)return null;e.textContent="";(kids||[]).forEach(function(c){if(c)e.appendChild(c)});return e}
function msg(t,ok){var e=q("msg");if(!e)return;e.textContent=t||"";e.setAttribute("data-ok",ok?"1":"0")}
function pad(n){return n<10?"0"+n:""+n}
function fmt(ts){var d=new Date(ts*1000);return pad(d.getMonth()+1)+"-"+pad(d.getDate())+" "+pad(d.getHours())+":"+pad(d.getMinutes())}
function left(ts){var s=ts-Date.now()/1000;if(s<=0)return"已到期";if(s<3600)return"剩 "+Math.ceil(s/60)+" 分钟";if(s<86400)return"剩 "+Math.floor(s/3600)+" 小时";return"剩 "+Math.floor(s/86400)+" 天"}
function radio(name,val,label,on,hint){return h("label",{class:"sh-opt"},[h("input",{type:"radio",name:name,value:val,checked:!!on}),h("span",{},[h("b",{text:label}),hint?h("small",{text:hint}):null])])}
function check(label,on,hint){return h("label",{class:"sh-opt"},[h("input",{type:"checkbox",checked:!!on}),h("span",{},[h("b",{text:label}),hint?h("small",{text:hint}):null])])}
function on_(lab){return lab.querySelector("input").checked}
function val(root,name){var r=root.querySelector('input[name="'+name+'"]:checked');return r?r.value:""}
function fld(label,input,hint){return h("label",{class:"sh-fld"},[h("span",{text:label}),input,hint?h("small",{text:hint}):null])}
function sec(t){return h("div",{class:"sh-lb",text:t})}
// 新建表单：权限三选一 + 有效期 + 两个复选框
function perm(pre){var el=h("div",{class:"sh-perm"}),m=pre+"m";el.appendChild(sec("权限"));
PERMS.forEach(function(x){el.appendChild(radio(m,x[0],x[1],x[0]==="readonly",x[2]))});
var am=pre+"a",cl=isClaude();el.appendChild(sec("访问范围"));
ACCS.forEach(function(x){var r=radio(am,x[0],x[1],cl?x[0]==="turn":x[0]==="full",x[2]);if(!cl&&x[0]!=="full"){r.querySelector("input").disabled=true;r.title="这类会话还不支持沙箱"}el.appendChild(r)});
if(!cl)el.appendChild(h("small",{class:"sh-bl",text:"这类会话还不支持沙箱，暂时只能全权限分享。"}));
var sm=pre+"s";el.appendChild(sec("对话风格"));STYLES.forEach(function(x){el.appendChild(radio(sm,x[0],x[1],x[0]==="chat",x[2]))});
var mask=check("隐藏敏感信息",true,"自动遮住密码、令牌和本机路径");
var exp=h("select",{},TERMS.map(function(o){return h("option",{value:o[0],text:o[1]})}));exp.value="24";
el.appendChild(sec("有效期"));el.appendChild(fld("",exp));el.appendChild(sec("可见内容"));el.appendChild(mask);
el.read=function(){var b=permBody(val(el,m));b.style=val(el,sm)||"chat";b.mask_sensitive=on_(mask);b.expires_hours=Number(exp.value);b.access=val(el,am)||"full";return{body:b}};return el}
function renderNet(p){p=p||{};var host=p.base_url||"";try{host=new URL(host).host}catch(e){}
put("net",[p.online?h("div",{class:"sh-net ok"},[h("i",{class:"sh-dot"}),h("span",{text:"公网已连通 · "+host})])
:h("div",{class:"sh-net bad"},[h("i",{class:"sh-dot"}),h("span",{},[h("b",{text:"公网未连通，朋友暂无法访问"}),p.warning?h("small",{text:p.warning}):null])])])}
function renderMade(){if(!made){put("made",[]);return}
var url=made.url||(location.origin+"/share/"+made.token),inp=h("input",{type:"text",readonly:"readonly",value:url,"aria-label":"分享链接"}),btn=h("button",{type:"button",class:"sh-b pri",text:"一键复制"});
btn.onclick=function(){function done(){btn.textContent="已复制 ✓"}function fb(){inp.focus();inp.select();var ok=false;try{ok=document.execCommand("copy")}catch(e){}
if(ok)done();else btn.textContent="请手动复制"}
if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(url).then(done,fb);else fb()};
inp.addEventListener("focus",function(){inp.select()});
put("made",[h("div",{class:"sh-made"},[h("b",{text:"分享已创建"}),h("small",{text:made.url?"发给朋友即可打开；之后也能在下方列表里点「复制链接」再拿到。":"没有可用的公网地址，下面是本机地址，只有内网能打开。"}),h("div",{class:"sh-copy"},[inp,btn])])])}
function badge(t,w){return h("span",{class:"sh-bg"+(w?" w":""),text:t})}
function statusOf(s){return s.expired?"已过期":s.paused?"已暂停":"生效中"}
function card(s){var st=statusOf(s),cur=permOf(s),bs=[badge(permName(cur)),badge(accName(s.access),s.access==="full")];
bs.push(badge(s.expires_at?"到期 "+fmt(s.expires_at)+" · "+left(s.expires_at):"永不过期",!!s.expired));bs.push(badge(s.mask_sensitive?"已隐藏敏感信息":"未隐藏敏感信息",!s.mask_sensitive));
if(s.last_seen_at)bs.push(badge("最近访问 "+fmt(s.last_seen_at)));
var c=h("div",{class:"sh-card","data-id":s.id},[h("div",{class:"sh-ct"},[h("b",{text:s.title||"（无标题）"}),h("span",{class:"sh-st","data-s":st,text:st})]),h("div",{class:"sh-bgs"},bs)]);
var seg=h("div",{class:"sh-seg",role:"group","aria-label":"切换权限"});
PERMS.forEach(function(x){var b=h("button",{type:"button",class:"sh-b"+(x[0]===cur?" on":""),text:x[1],"aria-pressed":x[0]===cur?"true":"false"});b.disabled=!!s.expired||x[0]===cur;
b.onclick=function(){var body=permBody(x[0]);body.id=s.id;post("/api/shares/update",body,"权限已更新为「"+x[1]+"」")};seg.appendChild(b)});c.appendChild(seg);
if(s.access!=="session"&&String(s.session_identity||"").indexOf("claude:")===0){var sg2=h("div",{class:"sh-seg",role:"group","aria-label":"切换访问范围"});
[["turn","沙箱"],["full","全权限"]].forEach(function(x){var on=(s.access||"full")===x[0],b=h("button",{type:"button",class:"sh-b"+(on?" on":""),text:x[1],"aria-pressed":on?"true":"false"});b.disabled=!!s.expired||on;
b.onclick=function(){post("/api/shares/update",{id:s.id,access:x[0]},"访问范围已改为「"+x[1]+"」")};sg2.appendChild(b)});c.appendChild(sg2)}
(s.guard_blocks||[]).slice(0,3).forEach(function(x){c.appendChild(h("small",{class:"sh-bl",text:"已拦截 "+x.at+" "+x.tool+"："+x.why}))});
if(!s.expired){var sg3=h("div",{class:"sh-seg",role:"group","aria-label":"切换对话风格"});
STYLES.forEach(function(x){var on=s.style===x[0],b=h("button",{type:"button",class:"sh-b"+(on?" on":""),text:x[1],title:x[2],"aria-pressed":on?"true":"false"});b.disabled=on;
b.onclick=function(){post("/api/shares/update",{id:s.id,style:x[0]},"对话风格已改为「"+x[1]+"」，链接不变")};sg3.appendChild(b)});c.appendChild(h("div",{class:"sh-sl",text:"对话风格"}));c.appendChild(sg3)}
if(openTerm===s.id)c.appendChild(term(s));if(openSwap===s.id&&!s.expired)c.appendChild(swap(s));
var acts=h("div",{class:"sh-acts"}),tm=h("button",{type:"button",class:"sh-b"+(openTerm===s.id?" cur":""),text:s.expired?"重新启用":"改期限","aria-expanded":openTerm===s.id?"true":"false"});
tm.onclick=function(){openTerm=openTerm===s.id?"":s.id;openSwap="";load(false)};acts.appendChild(tm);
if(!s.expired&&s.access!=="session"){var sw=s.swap,wb=h("button",{type:"button",class:"sh-b"+(openSwap===s.id?" cur":""),text:sw&&sw.busy?"准备中":sw?"没换成":"换工具","aria-expanded":openSwap===s.id?"true":"false"});
wb.onclick=function(){openTerm="";if(openSwap===s.id){openSwap="";return load(false)}openSwap=s.id;toolsFor=null;swapSet={tell:true};load(false);
var n=gen;api("GET","/api/shares/switch?id="+encodeURIComponent(s.id)).then(function(x){if(n!==gen||openSwap!==s.id)return;toolsFor=x.ok?x.d.tools:[];if(!x.ok)msg(x.d.error||"读不到可用的工具");load(false)})};acts.appendChild(wb)}
if(!s.expired&&s.link){var cp=h("button",{type:"button",class:"sh-b",text:"复制链接"}),url=s.link.charAt(0)==="/"?location.origin+s.link:s.link;
cp.onclick=function(){function done(){cp.textContent="已复制 ✓";setTimeout(function(){cp.textContent="复制链接"},2000)}
window.tnCopy(url).then(done,function(){towerAsk({title:"没能自动复制",link:url,note:"链接已选中：电脑按 ⌘C，手机长按复制。"},[{label:"知道了"}])})};acts.appendChild(cp)}
if(!s.expired){var tg=h("button",{type:"button",class:"sh-b",text:s.paused?"恢复":"暂停"});tg.onclick=function(){tg.disabled=true;post("/api/shares/update",{id:s.id,paused:!s.paused})};acts.appendChild(tg)}
var rv=h("button",{type:"button",class:"sh-b dng",text:"撤销"}),armed=0;rv.onclick=function(){if(!armed){armed=1;rv.textContent="再点一次确认撤销";setTimeout(function(){armed=0;rv.textContent="撤销"},4000);return}
rv.disabled=true;post("/api/shares/revoke",{id:s.id},"已撤销，链接立即失效")};acts.appendChild(rv);c.appendChild(acts);if(!s.expired)c.appendChild(bridge(s));return c}
// 改期限：从现在起重新算，过期的也能救回
function term(s){var g=h("div",{class:"sh-seg",role:"group","aria-label":"新的期限"});
TERMS.forEach(function(x){var b=h("button",{type:"button",class:"sh-b",text:x[1]});b.onclick=function(){openTerm="";post("/api/shares/update",{id:s.id,expires_hours:Number(x[0])},x[0]==="0"?"已改为永不过期，链接不变":"已改为从现在起 "+x[1]+"，链接不变")};g.appendChild(b)});
return h("div",{class:"sh-pan"},[h("div",{class:"sh-sl",text:"从现在起重新算"}),g,h("small",{text:"改完立即生效，链接不变。"})])}
// 换工具：选好开始，备好后客户页面自动接过去；没备好就留在原来的工具
function swapAct(s,a,okMsg){return function(e){e.currentTarget.disabled=true;if(a==="cancel")openSwap="";post("/api/shares/switch",{id:s.id,action:a},okMsg)}}
function swap(s){var w=s.swap,acts=h("div",{class:"sh-acts"}),p;
function btn(t,cls,fn){var b=h("button",{type:"button",class:"sh-b"+cls,text:t});b.onclick=fn;acts.appendChild(b);return b}
if(w){p=h("div",{class:"sh-pan"},[h("div",{class:"sh-sl",text:w.busy?"正在准备新助手…":"这次没换成，客户还在原来的会话"}),
h("small",{text:w.busy?"新助手在读交接内容，通常要几分钟。客户照常看、照常发，这段时间发的话会先收下，备好后自动送过去，页面不用刷新。":w.reason||"原因没记下来，可以重试"}),acts]);
if(w.can_cancel)btn(w.busy?"取消":"不换了","",swapAct(s,"cancel","已取消，客户还在原来的会话"));if(!w.busy&&w.can_retry)btn("重试"," pri",swapAct(s,"retry",""));return p}
if(!toolsFor)return h("div",{class:"sh-pan"},[h("small",{text:"正在读可用的工具…"})]);
var pick=toolsFor.filter(function(t){return t.key===swapSet.tool&&!t.current})[0],seg=h("div",{class:"sh-seg",role:"group","aria-label":"换成哪个工具"});
toolsFor.forEach(function(t){var on=pick===t,b=h("button",{type:"button",class:"sh-b"+(on?" on":""),text:t.name+(t.current?"（现在）":""),"aria-pressed":on?"true":"false"});b.disabled=t.current||on;
b.onclick=function(){swapSet.tool=t.key;swapSet.model="";load(false)};seg.appendChild(b)});
p=h("div",{class:"sh-pan"},[h("div",{class:"sh-sl",text:"换成哪个工具"}),seg]);
if(pick&&pick.models.length){var sel=h("select",{},pick.models.map(function(m){return h("option",{value:m.id,text:m.label})}));if(swapSet.model)sel.value=swapSet.model;
sel.onchange=function(){swapSet.model=sel.value};sel.onfocus=function(){busySel=true};sel.onblur=function(){busySel=false};p.appendChild(h("div",{class:"sh-sl sh-gap",text:"模型"}));p.appendChild(fld("",sel))}
var tell=check("告诉客户换了助手",swapSet.tell,"在对话里留一行说明");tell.querySelector("input").onchange=function(e){swapSet.tell=e.target.checked};p.appendChild(tell);
p.appendChild(h("small",{text:"备好后自动切过去，链接和之前的对话都不变；没备好就留在原来的工具。原会话交接完会关闭。"}));
btn("开始换"," pri",function(){busySel=false;var b={id:s.id,action:"start",tool:swapSet.tool,tell:swapSet.tell};if(swapSet.model)b.model=swapSet.model;msg("处理中…");this.disabled=true;var n=gen;
api("POST","/api/shares/switch",b).then(function(x){if(n!==gen)return;msg(x.ok?"":x.d.error||"操作失败（"+x.status+"）",x.ok);load(false)})}).disabled=!pick;
p.appendChild(acts);return p}
// 分享已经跟到新会话：旧会话的弹窗给个去处
function renderMoved(m){var a=h("a",{class:"sh-b pri",href:"/s/"+encodeURIComponent(m.pane),text:"打开新会话"});
put("list",[h("div",{class:"sh-pan"},[h("div",{class:"sh-sl",text:"客户已自动接到 "+m.tool+"，链接不变"}),h("small",{text:"分享跟到了新会话，之后在新会话里管理。"}),h("div",{class:"sh-acts"},[a])])])}
// 连接访客电脑：开关 + 状态 + 最近操作
var BOPS={connect:"连接",disconnect:"断开",list:"列目录",read:"读取",search:"搜索",write:"写文件",run:"跑命令",open:"打开",apps:"看软件",look:"看窗口",act:"操作软件",web:"操作浏览器",other:"其他请求"},
BCAPS={files:"看文件",write:"写文件",run:"跑命令",open:"打开",control:"操控软件",web:"操控浏览器"};
function bridge(s){var i=s.bridge_info||{},on=i.connected,w=h("div",{class:"sh-br"}),acts=h("div",{class:"sh-acts"});
function act(a,t,okMsg,cls){var b=h("button",{type:"button",class:"sh-b"+(cls||""),text:t});b.onclick=function(){b.disabled=true;post("/api/shares/bridge",{id:s.id,action:a},okMsg)};acts.appendChild(b);return b}
w.appendChild(h("div",{class:"sh-ct"},[h("b",{text:"连接访客电脑"}),h("small",{text:!s.bridge?"未开放":on?"已连接 · "+on.folder:"等访客连接"})]));
w.appendChild(h("small",{text:on&&on.kind==="helper"?"访客助手允许："+(on.caps||[]).map(function(c){return BCAPS[c]||c}).join("、")+"；改文件、跑命令、打开软件都由访客本机逐项确认。访客电脑上的内容可能藏有诱导 AI 的话，只给信得过的人用。":s.bridge?"会话里的 AI 能只读访客选的文件夹；访客装了访客助手还可经其本机确认后改文件、跑命令、操作软件。只给信得过的人用。":"开放后，访客可以选文件夹给会话里的 AI 只读，或装访客助手后经其本机确认改文件、跑命令、操作软件；链接只认第一台连接的设备。只给信得过的人用。"}));
if(s.bridge){(i.log||[]).slice(0,5).forEach(function(x){w.appendChild(h("small",{class:"sh-bl",text:fmt(x.ts)+" "+(BOPS[x.op]||x.op)+" "+x.target+(x.ok?"":"（未成功）")}))});
if(on)act("disconnect","断开","已断开访客电脑");act("disable","关闭连接","已关闭")}
else{var e=act("enable","开放连接","已开放，访客页会出现「连接我的电脑」");e.disabled=permOf(s)==="readonly"||!!s.paused}
if(s.device_bound)act("reset","重置设备","已重置，下一台连接的设备会重新绑定");
w.appendChild(acts);return w}
function renderList(shares){var kids=[];if(shares.length){kids.push(sec("已分享（"+shares.length+"）"));shares.forEach(function(s){kids.push(card(s))})}put("list",kids)}
function renderQueue(items){if(!items.length){put("queue",[]);return}var kids=[h("div",{class:"sh-lb warn",text:"待审批消息（"+items.length+"）"})];
items.forEach(function(it){var ok=h("button",{type:"button",class:"sh-b pri",text:"同意投递"}),no=h("button",{type:"button",class:"sh-b",text:"拒绝"});
function act(a){ok.disabled=no.disabled=true;post("/api/shares/approve",{queue_id:it.id,action:a},a==="approve"?"已投递给会话":"已拒绝")}
ok.onclick=function(){act("approve")};no.onclick=function(){act("reject")};
kids.push(h("div",{class:"sh-card q"},[h("div",{class:"sh-ct"},[h("b",{text:it.share_title||"访客"}),h("small",{text:fmt(it.created_at)})]),h("div",{class:"sh-qt",text:it.text}),h("div",{class:"sh-acts"},[ok,no])]))});put("queue",kids)}
function post(path,body,okMsg){var n=gen;msg("处理中…");api("POST",path,body).then(function(x){if(n!==gen)return;msg(x.ok?x.d.note||okMsg||"":x.d.error||"操作失败（"+x.status+"）",x.ok);load(false)})}
function load(poll){var n=gen,p0=pane;api("GET","/api/shares?pane="+encodeURIComponent(p0)).then(function(x){if(n!==gen||!ov)return;
if(!x.ok||!x.d.ok){renderNet(null);msg(x.d.error||"读取分享列表失败（"+x.status+"）");return}
renderNet(x.d.public);renderQueue(x.d.queue||[]);if(x.d.moved)renderMoved(x.d.moved);else if(!(poll&&busySel))renderList(x.d.shares||[]);
if(!seenList){seenList=true;var d=q("new");if(d)d.open=!(x.d.shares||[]).length}})}
function buildForm(){var f=perm("n-"),go=h("button",{type:"button",class:"sh-b pri",text:"创建分享链接"});
go.onclick=function(){var r=f.read();r.body.pane=pane;go.disabled=true;msg("创建中…");var n=gen;
api("POST","/api/shares",r.body).then(function(x){if(n!==gen)return;go.disabled=false;
if(x.status===201&&x.d.ok){msg("");made={url:x.d.url,token:x.d.token};renderMade();load(false)}else msg(x.d.error||"创建失败（"+x.status+"）")})};
put("form",[h("details",{class:"sh-new","data-sh":"new"},[h("summary",{text:"新建分享"}),f,h("div",{class:"sh-acts"},[go])])])}
function mainPid(){var m=document.getElementById("main");return m&&m.dataset&&m.dataset.pid||""}
function close(){gen++;clearInterval(timer);timer=0;if(ov&&ov.parentNode)ov.parentNode.removeChild(ov);ov=null;made=null;pane="";seenList=false;openTerm="";openSwap="";busySel=false}
function open(p){if(ov)close();pane=p;gen++;
ov=h("div",{class:"sh-ov",role:"dialog","aria-modal":"true","aria-labelledby":"sh-t"},[h("div",{class:"sh-box"},[
h("div",{class:"sh-hd"},[h("h3",{id:"sh-t",text:"分享这个会话"}),h("button",{type:"button",class:"sh-x","aria-label":"关闭","data-sh-close":"1",text:"×"})]),
h("div",{"data-sh":"net"}),h("div",{class:"sh-msg","data-sh":"msg",role:"status"}),h("div",{"data-sh":"queue"}),h("div",{"data-sh":"made"}),h("div",{"data-sh":"list"}),h("div",{"data-sh":"form"})])]);
document.body.appendChild(ov);buildForm();load(false);
timer=setInterval(function(){if(mainPid()&&mainPid()!==pane)return close();if(!document.hidden)load(true)},4000);var x=ov.querySelector(".sh-x");if(x&&x.focus)x.focus()}
document.addEventListener("click",function(e){var t=e.target;if(!t||!t.closest)return;
var b=t.closest("[data-share-pane]");if(b){e.preventDefault();var m=b.closest("details");if(m)m.open=false;open(b.getAttribute("data-share-pane"));return}
if(ov&&(t===ov||t.closest("[data-sh-close]")))close()});
document.addEventListener("keydown",function(e){if(ov&&e.key==="Escape"&&!e.isComposing){close();e.preventDefault()}})})();
"""
