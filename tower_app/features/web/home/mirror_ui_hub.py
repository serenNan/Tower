"""会话列表的工作/个人页签：只消费服务端 hub，保留各类原排序与置顶顺序。"""

from tower_app.features.web.core import mirror_ui_ask

HUBS = (("work", "工作"), ("personal", "个人"))


def tabs(groups, waiting, parked=0):
    # 按线数：执行者（line_root 指向别的 pane，见 line_status.annotate）与休眠会话不计入活会话数字
    counts = {key: sum(p.get("line_root") in (None, p.get("id")) and not p.get("sleeping") for _, ps in groups[key] for p in ps) for key, _ in HUBS}
    counts["all"] = sum(counts.values())
    buttons = []
    for key, label in (("all", "全部"),) + HUBS:
        mark = (f'<span class="hub-wait" data-hub-wait="{key}" role="img" '
                'aria-label="有在等你的会话" title="有在等你的会话"></span>') if key in waiting else ""
        buttons.append(f'<button type="button" role="tab" data-hub-tab="{key}" '
                       f'aria-selected="{"true" if key == "all" else "false"}">{label}'
                       f'<span class="hub-count" data-hub-count="{key}">{counts[key]}</span>{mark}</button>')
    if parked:  # 停放的线不算进「全部」：那里只列开着窗口的会话
        buttons.append('<button type="button" role="tab" data-hub-tab="parked" aria-selected="false">停放'
                       f'<span class="hub-count" data-hub-count="parked">{parked}</span></button>')
    return '<div class="hub-tabs" role="tablist" aria-label="会话归属">' + "".join(buttons) + '</div>'


CSS = """.hub-tabs{display:flex;gap:2px;margin:8px 40px 8px 0}
.hub-tabs button{display:flex;align-items:center;justify-content:center;gap:4px;flex:0 1 auto;min-width:0;height:32px;padding:0 10px;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);font-size:13px;white-space:nowrap;cursor:pointer}
.hub-tabs button:hover{background-color:color-mix(in srgb,var(--sel) 50%,transparent);color:var(--fg)}.hub-tabs button[aria-selected="true"]{background-color:var(--sel);color:var(--fg);font-weight:600}
.hub-tabs button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}.hub-count{font-size:12px;font-weight:400;opacity:.75}
.side .ct{font-style:normal;font-size:11px;margin-right:5px;padding:0 5px;border-radius:4px;background:var(--sel);color:var(--mute);vertical-align:1px}.side .ct.fix,.side .ct.urgent{color:var(--old)}.side .ct.later{color:var(--faint)}
.side .hb-pill{display:none;flex:none;align-items:center;font-size:11px;font-weight:400;line-height:1}
.side a .row-bottom>.hb-pill{order:-1}
.side [data-hub-view="all"] .hb-pill,.side[data-hub-view="all"] .hb-pill,.side:has(.hub-tabs [data-hub-tab="all"][aria-selected="true"]) .hb-pill{display:inline-flex}
.side .pr[data-hub="work"] .hb-pill{color:color-mix(in srgb,var(--done) 78%,var(--faint))}
.side .pr[data-hub="personal"] .hb-pill{color:color-mix(in srgb,var(--run) 78%,var(--faint))}
.hub-wait{flex:none;width:7px;height:7px;border-radius:50%;background:var(--you)}
.hub-tabs button[aria-selected="true"] .hub-wait{display:none}
.side .parked{display:flex;align-items:center;gap:8px;padding:6px 8px}.side .parked .nm{overflow-wrap:anywhere}
.side .pk{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}.side .pk small{color:var(--faint);font-size:11px;overflow-wrap:anywhere}
.side .resume{flex:none;min-height:30px;padding:2px 10px;border:1px solid var(--line);border-radius:999px;background:none;color:var(--fg);font-size:12px}
.side .resume:disabled{opacity:.55}.side .resume:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
@media (max-width:899px),(pointer:coarse){.hub-tabs{margin-right:50px}.hub-tabs button{height:40px;padding:0 12px;border-block:4px solid transparent;border-radius:var(--r);background-clip:padding-box}.side .resume{min-height:40px}}""" + mirror_ui_ask.CSS

JS = mirror_ui_ask.JS + """
var hubChoice="all";
try{var hubSaved=localStorage.getItem("tower.sessionHub");if(["all","work","personal","parked"].indexOf(hubSaved)>=0)hubChoice=hubSaved}catch(e){}
function hubFilter(){if(!sl)return;var hubTabs=sl.querySelectorAll("[data-hub-tab]"),hubHas=false;hubTabs.forEach(function(b){if(b.dataset.hubTab===hubChoice)hubHas=true});
if(!hubHas&&hubChoice==="parked")hubChoice="all";
if(sl.dataset)sl.dataset.hubView=hubChoice;
hubTabs.forEach(function(b){b.setAttribute("aria-selected",String(b.dataset.hubTab===hubChoice))});
var h=null,n=0,m=0,sc=null,sn=0,sm=0;
/* 自动排序的标题：分区标题（h3.asec）管整个区（含折叠里的条数），区内没有匹配就藏；h3.asg 标题只数真正的行（不含子行、折叠），0 条就藏；数字随页签变 */
function is(e,k){return !!(e.classList&&e.classList.contains&&e.classList.contains(k))}
function hubHead(h,n,m){var a=is(h,"asg"),c=a&&h.querySelector&&h.querySelector("[data-asn]");h.style.display=((a?m:n)?"":"none");if(c)c.textContent=m}
function secHead(){if(sc)hubHead(sc,sn,sm)}
Array.prototype.forEach.call(sl.children,function(el){if(el.tagName==="H3"){if(h)hubHead(h,n,m);h=null;n=m=0;if(is(el,"asec")){secHead();sc=el;sn=sm=0}else{if(!is(el,"asg")){secHead();sc=null}h=el}}  /* 原始 h3（停放等）结束当前分区 */
else if(el.dataset.hub){var ok=hubChoice==="all"?el.dataset.hub!=="parked":el.dataset.hub===hubChoice;
el.style.display=ok?"":"none";if(ok){n++;var real=!is(el,"stale")&&!is(el,"sleepfold")&&el.dataset.hub!=="parked";  /* 旧影子、休眠、停放不计入自动排序的档位/分区数 */
if(real){if(sc)sn++;if(is(el,"idlefold")){if(sc)sm+=+el.dataset.n||0}else if(!is(el,"sub")){m++;if(sc)sm++}}}}});if(h)hubHead(h,n,m);secHead()}
/* 切到某会话后让它在左栏看得见：行在别的归属页签里就切过去，在折叠的旧会话里就展开，再滚到可视区 */
function sideReveal(a){if(!a||!sl)return;var pr=a.closest("[data-hub]"),at=pr?pr.dataset.hub:a.dataset.bh;  // data-bh：顶上机器人区里的头像
if(at&&hubChoice!=="all"&&at!==hubChoice){hubChoice=at;try{localStorage.setItem("tower.sessionHub",hubChoice)}catch(x){}hubFilter()}
var d=a.closest("details");if(d&&!d.open)d.open=true;
a.scrollIntoView({block:"nearest"})}
var resuming={};  /* 停放线编号 -> 正在等结果的按钮；列表刷新换了按钮也认得 */
if(sl){sl.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-hub-tab]");
if(b){e.preventDefault();hubChoice=b.dataset.hubTab;try{localStorage.setItem("tower.sessionHub",hubChoice)}catch(x){}filt();return}
var r=e.target.closest&&e.target.closest("[data-resume]");if(!r||r.disabled)return;
e.preventDefault();var id=r.dataset.resume,again=resuming[id],t=r.textContent,line=r.closest(".parked"),nm=line&&line.querySelector(".nm"),name=nm?nm.textContent:"";
r.disabled=true;r.textContent="恢复中…";resuming[id]=r;if(again)return;
function end(words){var b=resuming[id];delete resuming[id];b.textContent=words;return b}
function back(title,note){var b=end(t);b.disabled=false;if(title)towerAsk({title:title,detail:name,note:note},[{label:"知道了"}]);else b.focus()}
function post(body){return fetch("/sessions/resume",{method:"POST",credentials:"same-origin",
headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(body)})
.then(function(x){return x.json().then(function(d){return{ok:x.ok,d:d}})})}
function go(o){if(!o.ok)return back("恢复没完成",o.d.error);if(o.d.url)location.href=o.d.url;else end("已恢复")}
/* 先问资格：建议 A 就直接续接原会话；建议 B 由用户选换新会话、续接原会话还是先不恢复 */
fetch("/sessions/hint",{method:"POST",credentials:"same-origin",
headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify({id:id})})
.then(function(x){return x.ok?x.json():{verdict:"A"}}).catch(function(){return{verdict:"A"}})
.then(function(h){
if(h.verdict!=="B")return post({id:id}).then(go);
return towerAsk({title:"这条线在等你拍板",detail:name,note:(h.reason?h.reason+"\\n":"")+"换新会话：只读短交接，省输入。\\n续接原会话：保留全部历史。"},
[{label:"换新会话",value:"b",tone:"main"},{label:"续接原会话",value:"a"},{label:"先不恢复"}]).then(function(how){
if(!how)return back();
return post(how==="b"?{id:id,mode:"b",confirm:true}:{id:id}).then(go)})})
.catch(function(){back("没等到恢复结果","可能已经恢复了。先看会话列表里有没有它，没有再点一次。")})});hubFilter()}
"""
