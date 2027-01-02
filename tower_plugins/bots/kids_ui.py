"""总管页的「手下的会话」：只看进度——谁在等你、谁卡住、在跑的在干嘛、刚做完什么，点一行就在右侧展开那条会话；休眠的收成一行。
答题不在这里，在总管输入框上方（hub_answer）。宽屏在右栏（分区壳见 mirror_ui_railsec），右栏藏着的窄屏从「更多」里打开同一份。数据见 kids.extra。"""
import json

from tower_app.features.web.core import mirror_icons as icons, mirror_ui_lineicon as lineicon

MENU = '<button type="button" class="mi kd-mi" hidden>手下的会话</button>'

CSS = """
.rsec[data-sec=kids]:not(.off){max-height:66%;min-height:120px}
.kd button{margin:0;padding:0;border:0;background:none;color:inherit;font:inherit;text-align:left;cursor:pointer}.kd button:focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
.kd{font:13px/1.5 var(--sans);color:var(--fg);overflow-wrap:anywhere}.kd svg{flex:none;width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
.kd .cut{display:block;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.kd .nm{font-weight:600}.kd .sm{color:var(--mute);font-size:12px}.kd .ago{flex:none;color:var(--mute);font-size:12px;font-variant-numeric:tabular-nums}
.kd .m{flex:1;min-width:0;display:block}
.kd-d{flex:none;width:7px;height:7px;border-radius:50%;background:var(--run)}.kd-d.w{background:var(--wait)}.kd-d.o{background:var(--old)}.kd-d.z{background:var(--faint);opacity:.6}
.kd-n{padding:0 7px;border-radius:99px;background:var(--sunk);color:var(--mute);font:600 11.5px/19px var(--sans)}.kd-n.w{color:var(--wait);background:color-mix(in srgb,var(--wait) 15%,transparent)}.kd-n.o{color:var(--old);background:color-mix(in srgb,var(--old) 14%,transparent)}.kd-n.r{color:var(--run)}
.kd .kd-r{display:flex;align-items:center;gap:8px;width:100%;box-sizing:border-box;min-height:36px;padding:4px 8px;border-radius:var(--r-sm)}
.kd-r:hover{background:var(--sunk)}
.kd .kd-b{min-height:30px;padding:3px 12px;border-radius:var(--r-sm);background:color-mix(in srgb,var(--fg) 10%,transparent);font-weight:500}.kd .kd-b:hover{background:color-mix(in srgb,var(--fg) 17%,transparent)}.kd .kd-b:disabled{color:var(--mute);cursor:default}
.kd-end{flex:none;color:var(--mute);font-size:12px;line-height:1.5;text-align:right;font-variant-numeric:tabular-nums}.kd-end b{display:block;color:var(--fg);font-weight:500}
.kd-stk .m{min-height:36px}.kd-stk .sm{color:var(--old)}.kd-stk .kd-b{flex:none}
.kd-lab{display:flex;justify-content:space-between;align-items:center;min-height:26px;padding:6px 8px 0;color:var(--mute);font-size:12px}.kd .kd-lab button{min-height:24px}.kd .kd-lab button:hover{color:var(--fg)}
.kd .kd-zz{color:var(--mute)}.kd-zz .ch{transition:transform .12s}.kd-zz[aria-expanded=true] .ch{transform:rotate(90deg)}.kd .kd-zl .kd-r{min-height:30px;padding:2px 8px 2px 30px}.kd-zl .nm{font-weight:400}
.kd-none{display:flex;align-items:center;gap:8px;padding:8px;color:var(--mute)}.kd-none svg{color:var(--run)}
#kd-sheet .bt-dlg-b{display:block;padding:8px 10px 14px}#kd-sheet .bt-dlg-h strong{flex:1}#kd-sheet .bt-dlg-h span{display:flex;gap:6px}#kd-sheet .bt-icon-btn svg{width:18px;height:18px}
@media (max-width:899px),(pointer:coarse){.kd{font-size:14px}.kd .kd-r,.kd .kd-zl .kd-r{min-height:44px}.kd :is(.kd-b,.kd-lab button){min-height:40px}.kd-stk .m{min-height:44px}}
@media (min-width:1100px) and (orientation:landscape){.head .kd-mi{display:none!important}}
@media (prefers-reduced-motion:reduce){.kd-zz .ch{transition:none}}
""" + f"""@media (max-width:600px){{.head.hm .menu>.pop>.kd-mi::before{{{lineicon.css(f'<path d="{icons.path("layers")}"/>', "18px")}}}}}
"""

JS = r"""
var btKids=(function(){
var rows=[],who="",IC=__ICONS__,SEEN="tower-kids-seen",folded=true,pushed={};
function list(){return who===P?rows:[]}
function one(id){return list().filter(function(t){return t.id===id})[0]}
function seen(){try{return JSON.parse(localStorage.getItem(SEEN)||"{}")||{}}catch(e){return{}}}
function see(ts){var s=seen(),now=Date.now()/1000;ts.forEach(function(t){s[t.id]=t.mt});Object.keys(s).forEach(function(k){if(now-s[k]>3*86400)delete s[k]});try{localStorage.setItem(SEEN,JSON.stringify(s))}catch(e){}}
function past(m){return m<1?"刚刚":m<60?m+" 分钟前":m<1440?Math.floor(m/60)+" 小时前":Math.floor(m/1440)+" 天前"}
function tok(){var s=$("say");return document.body.dataset.csrf||s&&s.dataset.tok||""}
function groups(){var s=seen(),now=Date.now()/1000,g={ask:[],stuck:[],run:[],done:[],idle:[],sleep:[]};
list().forEach(function(t){if(t.group==="done"&&(s[t.id]===t.mt||now-t.mt>86400))return g.idle.push(t);(g[t.group]||g.idle).push(t)});
g.ask.sort(function(a,b){return b.urgent-a.urgent||b.mins-a.mins});return g}
function btn(cls,act,id,body,more){return '<button type="button" class="'+cls+'" data-kd="'+act+'" data-id="'+esc(id)+'"'+(more||"")+">"+body+"</button>"}
function line(t,cls,end){return btn("kd-r","go",t.id,'<i class="kd-d '+cls+'"></i><span class="m"><span class="nm cut">'+esc(t.name)+"</span>"+(t.note?'<span class="sm cut">'+esc(t.note)+"</span>":"")+'</span><span class="kd-end">'+end+"</span>",' title="在右侧展开会话"')}
function stuck(t){var p=pushed[t.id],same=p&&p.mt===t.mt;
return '<div class="kd-r kd-stk"><i class="kd-d o"></i>'+btn("m","go",t.id,'<span class="nm cut">'+esc(t.name)+'</span><span class="sm cut">'+esc(same&&p.err?p.err:t.note)+"</span>")+(t.can_send?btn("kd-b","push",t.id,same&&!p.again?"已催":"催一下",same&&!p.again?" disabled":""):"")+"</div>"}
function body(){if(!list().length)return"";
var g=groups(),rest=g.idle.concat(g.sleep);
return '<div class="kd">'+(g.ask.length?g.ask.map(function(t){return line(t,"w",t.mins<1?"刚刚":"等了 "+past(t.mins).slice(0,-1))}).join(""):'<div class="kd-none">'+IC.check+"没人等你</div>")+g.stuck.map(stuck).join("")
+(g.run.length?'<div class="kd-lab"><span>在跑 '+g.run.length+"</span></div>"+g.run.map(function(t){return line(t,"",(t.plan?"<b>"+esc(t.plan)+"</b>":"")+past(t.mins))}).join(""):"")
+(g.done.length?'<div class="kd-lab"><span>刚做完 '+g.done.length+"</span>"+btn("","seen","","都看过了")+"</div>"+g.done.map(function(t){return line(t,"z",past(t.mins))}).join(""):"")
+(rest.length?btn("kd-r kd-zz","fold","",IC.moon+'<span class="m">'+[[g.idle," 个闲着"],[g.sleep," 个休眠"]].filter(function(x){return x[0].length}).map(function(x){return x[0].length+x[1]}).join("、")+"</span>"+IC["chevron-right"].replace("<svg",'<svg class="ch"'),' aria-expanded="'+!folded+'"')
+(folded?"":'<div class="kd-zl">'+rest.map(function(t){return btn("kd-r","go",t.id,'<span class="nm cut m">'+esc(t.name)+'</span><span class="ago">'+esc(t.ago||"")+"</span>")}).join("")+"</div>"):"")+"</div>"}
function pills(){var g=groups(),h=(g.ask.length?'<span class="kd-n w">'+g.ask.length+" 等你</span>":"")+(g.stuck.length?'<span class="kd-n o">'+g.stuck.length+" 卡住</span>":"");return h||(g.run.length?'<span class="kd-n r">'+g.run.length+" 在跑</span>":"")}
RAIL_EXT.kidsHtml=body;RAIL_EXT.kidsSum=pills;
function sheet(){return $("kd-sheet")}
function draw(){rail();var d=sheet(),h;if(d&&d.open){h=body();if(!h)d.close();else{swapHtml(d.querySelector(".bt-dlg-b"),h);d.querySelector("span").innerHTML=pills()}}menu()}
function menu(){var m=document.querySelector("#main .kd-mi"),n;if(!m)return;n=groups().ask.length;m.hidden=!list().length;m.textContent="手下的会话"+(n?" · "+n+" 个等你":"")}
function pop(){var d=sheet();if(!d){document.body.insertAdjacentHTML("beforeend",'<dialog id="kd-sheet" class="bt-dlg" aria-label="手下的会话"><div class="bt-dlg-h"><strong>手下的会话</strong><span></span><button type="button" class="bt-icon-btn" data-bt-shut aria-label="关闭">'+IC.x+'</button></div><div class="bt-dlg-b"></div></dialog>');d=sheet();
d.addEventListener("keydown",function(e){e.stopPropagation()});d.addEventListener("click",function(e){if(e.target===d||e.target.closest("[data-bt-shut]"))d.close()})}
if(!d.open)d.showModal();draw()}
function newId(){return"kid-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,10)}
function soon(){[2500,6000].forEach(function(ms){setTimeout(function(){document.dispatchEvent(new Event("bt-stale"))},ms)})}  // 服务端先给旧快照、后台再算新的，所以要两次
function push(t){var p=pushed[t.id];if(p&&p.mt===t.mt&&!p.again)return;p=pushed[t.id]={mt:t.mt};draw();
fetch("/s/"+encodeURIComponent(t.id)+"/send",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok(),"X-Send-Id":newId(),"X-Send-Identity":t.key},
body:JSON.stringify({text:/^接口/.test(t.note)?"刚才接口报错断了，请接着做。":"好一会儿没动静了：没卡住就接着做；卡住了说一声卡在哪、要我做什么。"})})
.then(function(r){if(r.status===202)return soon();return r.text().then(function(x){p.again=r.status<500;p.err=p.again?"没催成："+(x.slice(0,120)||r.status):"不确定催到没有，点进去看看"})},function(){p.err="网络断了，不确定催到没有"}).then(draw)}
function go(t){if(t.group==="done")see([t]);var d=sheet();if(d&&d.open)d.close();if(window.tnSide)window.tnSide.open("/s/"+encodeURIComponent(t.id)+"?embed=1",t.name);draw()}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-kd],.kd-mi,.menu>summary"),k,t;if(!b)return;
if(b.matches("summary"))return menu();if(b.matches(".kd-mi")){b.closest("details").open=false;return pop()}
k=b.dataset.kd;if(k==="fold"){folded=!folded;return draw()}if(k==="seen"){see(groups().done);return draw()}
t=one(b.dataset.id);if(!t)return;if(k==="go")go(t);else if(k==="push")push(t)});
return function(d){rows=d.boss?d.tasks:[];who=P;draw()}})();
"""


def js():
    used = ("check", "chevron-right", "moon", "x")
    return JS.replace("__ICONS__", json.dumps({k: icons.svg(k) for k in used}))
