"""会话页里机器人区的样式和交互：头像、分组收起、名字旁的菜单、新建和编辑、分组管理。

片段并进会话页脚本，直接用那边的 sl / P / $ / esc / go / poll / towerAsk / ltToast / ltM。列表刷新会整段换掉，收起状态由这里补回来。"""
import json

from tower_app.features.web.core import mirror_icons as icons, mirror_ui_lineicon as lineicon
from . import avatar_ui, kids_ui, launch_ui, memo_ui, profile_ui

_X = icons.svg("x", "bt-ic")


def new_items():
    """「+」菜单里多出来的三项。"""
    return (f'<button type="button" role="menuitem" data-bt-new="bot">{icons.svg("bot")}新建机器人</button>'
            f'<button type="button" role="menuitem" data-bt-new="group">{icons.svg("layout-grid")}新建分组</button>'
            f'<button type="button" role="menuitem" data-bt-new="look">{icons.svg("sparkles")}头像风格</button>')



def menu_item(pane, tok):
    """手机标题栏放不下名字旁的箭头，入口收进「更多」；是不是机器人由脚本认，不是就一直藏着。"""
    return kids_ui.MENU + '<button type="button" class="mi bt-card-mi" hidden>机器人资料卡</button><button type="button" class="mi bt-mi" hidden>机器人设置</button>'


_HTML = f'''
<dialog id="bt-edit" class="bt-dlg" aria-labelledby="bt-edit-title">
  <form id="bt-form" method="dialog">
    <div class="bt-dlg-h"><strong id="bt-edit-title"></strong><button type="button" class="bt-icon-btn" data-bt-shut aria-label="关闭">{_X}</button></div>
    <div class="bt-dlg-b">
      <div class="bt-field" id="bf-tpl-row"><span class="bt-fl">从模板挑，或者自己填</span><div class="bt-tpl" id="bf-tpl"></div></div>
      <div class="bt-row2">
        <label>名称<input type="text" id="bf-name" required maxlength="48" placeholder="如：日报助手" autocomplete="off"></label>
        <label>放到哪个分组<select id="bf-group"></select></label>
      </div>
      <p class="bg-note" id="bf-fixed"></p>
      {avatar_ui.FIELD}
      <label>职责<textarea id="bf-role" rows="2" maxlength="240" placeholder="它固定负责什么，改完下一句话起生效"></textarea></label>
      <label class="bt-check"><input type="checkbox" id="bf-boss"><span>它是总管<small>右边默认列出手下的会话；换工具要走交接</small></span></label>
      <label class="bt-check" id="bf-nosleep-row"><input type="checkbox" id="bf-nosleep"><span>闲着时不提示休眠</span></label>
      <p class="bt-err" id="bf-err" role="alert" hidden></p>
    </div>
    <div class="bt-dlg-f"><button type="button" class="bt-btn bt-danger" id="bf-del">删除</button><span class="bt-sp"></span>
      <button type="button" class="bt-btn" data-bt-shut>取消</button><button type="submit" class="bt-btn bt-primary" id="bf-save"></button></div>
  </form>
</dialog>
<dialog id="bt-group" class="bt-dlg bt-sm" aria-labelledby="bt-group-title">
  <form id="bt-gform" method="dialog">
    <div class="bt-dlg-h"><strong id="bt-group-title">新建分组</strong><button type="button" class="bt-icon-btn" data-bt-shut aria-label="关闭">{_X}</button></div>
    <div class="bt-dlg-b">
      <label>分组名<input type="text" id="bh-name" required maxlength="24" placeholder="如：客户项目" autocomplete="off"></label>
      <div class="bt-field"><span class="bt-fl">归到哪边</span><div class="bt-seg" id="bh-hub" role="group" aria-label="归到哪边"><button type="button" data-h="work">工作</button><button type="button" data-h="personal">个人</button></div></div>
      <p class="bt-err" id="bh-err" role="alert" hidden></p>
    </div>
    <div class="bt-dlg-f"><span class="bt-sp"></span><button type="button" class="bt-btn" data-bt-shut>取消</button><button type="submit" class="bt-btn bt-primary">新建</button></div>
  </form>
</dialog>''' + avatar_ui.HTML

CSS = """
.side .bots{-webkit-user-select:none;user-select:none;display:flex;flex-direction:column;gap:6px;margin:2px 0 4px}.bots button,.bt-nm,.bt-dlg button{font-family:var(--sans)}
#sidelist[data-hub-view=work] .bots [data-bh=personal],#sidelist[data-hub-view=personal] .bots [data-bh=work],#sidelist[data-hub-view=parked] :is(.bots,.bt-tasks),
#sidelist[data-hub-view=work] .bt-off[data-work="0"],#sidelist[data-hub-view=personal] .bt-off[data-personal="0"],
#sidelist[data-hub-view=work] .bots[data-none~=work]+.bt-tasks,#sidelist[data-hub-view=personal] .bots[data-none~=personal]+.bt-tasks,.side .bt-tasks:last-child{display:none}
.bt-duo{display:grid;grid-template-columns:repeat(auto-fit,minmax(108px,1fr));gap:8px}
.side .bots .bt-big{min-width:0;display:grid;grid-template-columns:auto minmax(0,1fr);align-content:start;gap:4px 9px;align-items:center;margin:0;padding:10px;border:1px solid var(--line);border-radius:12px;background:var(--card);box-shadow:none;color:var(--fg);text-align:left;text-decoration:none;cursor:pointer}
.side .bots .bt-big:hover{border-color:var(--faint)}.side .bots .bt-big.sel{border-color:color-mix(in srgb,var(--acc) 55%,var(--line));background:color-mix(in srgb,var(--acc) 10%,var(--card))}
.side .bt-big .nm{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:14px;font-weight:600}.side .bots .bt-big small{grid-column:1/3;margin:0;font-size:12px;line-height:1.4;color:var(--mute);display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;white-space:normal;overflow-wrap:anywhere}
.bt-av{position:relative;display:grid;place-items:center;flex:none;width:40px;height:40px;border-radius:50%;--t:var(--mute);background:color-mix(in srgb,var(--t) 15%,var(--card));color:color-mix(in srgb,var(--t) 82%,var(--fg))}
.bt-av.t-p{--t:var(--acc)}.bt-av.t-b{--t:var(--done)}.bt-av.t-g{--t:var(--run)}.bt-av.t-o{--t:var(--wait)}
.bots svg,.bt-nm svg,.bt-dlg svg{flex:none;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}.bt-av svg{width:18px;height:18px}
.bt-av.s-run::before{content:"";position:absolute;inset:-3px;border-radius:50%;border:2px solid var(--run)}.bt-av:is(.s-slp,.s-off){background:var(--sunk);color:var(--mute);opacity:.7}.bt-av.s-off{border:1px dashed var(--faint);background:none;box-sizing:border-box}
.bt-av i{position:absolute;font-style:normal}.bt-av .n{top:-6px;right:-8px;box-sizing:border-box;min-width:19px;height:19px;padding:0 3px;border-radius:99px;border:2px solid var(--side);background:var(--wait);color:var(--bg);font:700 10.5px/15px var(--sans);text-align:center}
.bt-gh{display:flex;align-items:center;color:var(--faint);font-size:12px;font-weight:600}.bt-gh button{display:flex;align-items:center;gap:4px;height:28px;padding:0 5px;border:0;border-radius:var(--r-sm);background:none;color:inherit;font-size:12px;font-weight:600;cursor:pointer}.bt-gh button:first-child{flex:1;min-width:0;text-align:left}
.bt-gh button:first-child>span:first-of-type{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bt-gh button:hover{background:var(--sel);color:var(--fg)}.bt-gh svg{width:14px;height:14px}.bt-gh em{font-style:normal;font-weight:400}.bt-g.shut .bt-gh button:first-child>svg{transform:rotate(-90deg)}
.bt-g.shut :is(.bt-grid,.bt-hint){display:none}.bt-g:not(.shut) .bt-w{display:none}.bt-w{padding:0 7px;border-radius:99px;background:var(--waitbg);color:var(--wait);font-size:11.5px;line-height:18px}
.bt-off .c-work,.bt-off .c-personal,#sidelist[data-hub-view=work] .bt-off .c-all,#sidelist[data-hub-view=personal] .bt-off .c-all{display:none}#sidelist[data-hub-view=work] .bt-off .c-work,#sidelist[data-hub-view=personal] .bt-off .c-personal{display:inline}
#sidelist:not([data-hub-view=work],[data-hub-view=personal]) .bots[data-all="1"] .bt-g:not(.bt-off) .bt-gh,#sidelist[data-hub-view=work] .bots[data-work="1"] .bt-g:not(.bt-off) .bt-gh,#sidelist[data-hub-view=personal] .bots[data-personal="1"] .bt-g:not(.bt-off) .bt-gh{display:none}
#sidelist:not([data-hub-view=work],[data-hub-view=personal]) .bots[data-all="1"] .bt-g:not(.bt-off) .bt-grid,#sidelist[data-hub-view=work] .bots[data-work="1"] .bt-g:not(.bt-off) .bt-grid,#sidelist[data-hub-view=personal] .bots[data-personal="1"] .bt-g:not(.bt-off) .bt-grid{display:grid}
.bt-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:2px 0}
.side .bots .bt-f{min-width:0;min-height:0;display:flex;flex-direction:column;align-items:center;justify-content:flex-start;gap:6px;margin:0;padding:7px 0 5px;border:0;border-radius:12px;background:none;box-shadow:none;color:var(--fg);font-size:12px;line-height:1.3;text-decoration:none;cursor:pointer}
.side .bots .bt-f:hover{background:var(--sel)}.side .bots .bt-f.sel{background:color-mix(in srgb,var(--acc) 12%,var(--card));box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--acc) 38%,var(--line));font-weight:600}
.side .bt-f .nm{max-width:100%;overflow:hidden;font:inherit;letter-spacing:-.01em;white-space:normal;word-break:keep-all;overflow-wrap:anywhere;text-align:center;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2}
.side .bots :is(a,button)::before,.side .bots :is(a,button)::after{content:none}.bots .remind-icon{display:none}.bots :is(a,button):focus-visible,.bt-nm:focus-visible,.bt-dlg button:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.bt-hint{margin:0;padding:4px 6px;color:var(--faint);font-size:12px;line-height:1.5}.side .bt-tasks{margin:8px 0 2px;padding:0 6px;color:var(--faint);font-size:12px;font-weight:600}
@media (min-width:900px){.head .bt-mi,.head .bt-card-mi{display:none!important}}.head .nm.bt-can{cursor:pointer}.bt-nm{flex:none;display:inline-grid;place-items:center;width:26px;height:26px;margin-left:2px;padding:0;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);vertical-align:middle;cursor:pointer}.bt-nm:hover,.bt-nm[aria-expanded=true]{background:var(--sel);color:var(--fg)}.bt-nm svg{width:15px;height:15px}
.lt-menu.bt-menu{width:216px}.bt-menu button{justify-content:flex-start}.bt-menu button>svg{color:var(--mute);fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}.bt-menu small{padding:5px 10px;color:var(--mute);font-size:12px;line-height:1.45}.bt-menu .on::after{content:"现在在这";margin-left:auto;color:var(--faint);font-size:12px}
.bt-ic{width:16px;height:16px}.lt-toast.bt-ok{color:var(--fg)}
.bt-btn{display:inline-flex;align-items:center;justify-content:center;gap:5px;height:32px;padding:0 13px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font-size:13px;font-weight:550;white-space:nowrap;cursor:pointer}.bt-btn:hover{background:var(--sel)}.bt-btn:disabled{opacity:.5;cursor:default}
.bt-primary,.bt-primary:hover{background:var(--acc);border-color:var(--acc);color:var(--acc-fg)}.bt-primary:hover{filter:brightness(1.06)}.bt-danger{color:var(--old)}
.bt-icon-btn{display:grid;place-items:center;width:32px;height:32px;padding:0;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);cursor:pointer}.bt-icon-btn:hover{background:var(--sel);color:var(--fg)}
.bt-dlg{width:min(520px,calc(100vw - 24px));max-width:none;padding:0;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card);color:var(--fg);box-shadow:0 14px 40px rgba(0,0,0,.32);font:14px/1.5 var(--sans)}.bt-dlg.bt-sm{width:min(400px,calc(100vw - 24px))}.bt-dlg::backdrop{background:rgba(0,0,0,.45)}.bt-dlg [hidden]{display:none!important}
.bt-dlg-h{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 10px 10px 16px;border-bottom:1px solid var(--line);font-size:15px}.bt-dlg-b{display:flex;flex-direction:column;gap:12px;padding:16px;max-height:68dvh;overflow:auto}.bt-dlg-f{display:flex;align-items:center;gap:8px;padding:12px 16px;border-top:1px solid var(--line)}
.bt-dlg-b label{display:flex;flex-direction:column;gap:5px;min-width:0;font-size:13px;color:var(--mute)}.bt-dlg-b :is(input[type=text],select,textarea){width:100%;height:38px;box-sizing:border-box;margin:0;padding:0 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--fg);font:14px var(--sans)}.bt-dlg .bt-dlg-b textarea{height:auto;padding:8px 10px;resize:vertical}.bt-dlg-b :is(input[type=text],select,textarea):focus-visible{outline:2px solid var(--acc);outline-offset:-1px}
.bt-row2{display:grid;grid-template-columns:1fr 1fr;gap:10px}.bt-field{display:flex;flex-direction:column;gap:6px}.bt-fl{font-size:13px;color:var(--mute)}.bt-sp{flex:1}#bf-fixed:empty{display:none}
.bt-dlg-b .bt-check{flex-direction:row;align-items:flex-start;gap:9px;color:var(--fg);cursor:pointer}.bt-check input{flex:none;width:17px;height:17px;margin:1px 0 0;accent-color:var(--acc)}.bt-check small{display:block;color:var(--mute);font-size:12.5px}
.bt-tpl{display:flex;flex-wrap:wrap;gap:6px}.bt-tpl button{height:30px;padding:0 11px;border:1px solid var(--line);border-radius:99px;background:var(--bg);color:var(--fg);font-size:12.5px;cursor:pointer}.bt-tpl button:hover{background:var(--sel)}.bt-tpl button[aria-pressed=true]{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 12%,var(--card));font-weight:600}
.bt-icon-grid{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:6px}.bt-ip{display:grid;place-items:center;height:34px;padding:0;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--mute);cursor:pointer}.bt-ip svg{width:16px;height:16px}.bt-ip:hover{background:var(--sel);color:var(--fg)}.bt-ip[aria-pressed=true]{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 16%,var(--card));color:var(--acc)}
.bt-seg{display:flex;gap:2px;padding:3px;border-radius:var(--r);background:var(--sel)}.bt-seg button{flex:1;height:32px;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);font-size:13px;font-weight:600;cursor:pointer}.bt-seg button[aria-pressed=true]{background:var(--card);color:var(--fg)}
.bt-err{margin:0;padding:8px 10px;border-radius:var(--r-sm);background:color-mix(in srgb,var(--old) 12%,var(--card));color:var(--old);font-size:13px}
@media (max-width:899px),(pointer:coarse){.bt-gh button,.bt-btn,.bt-icon-btn,.bt-nm,.bt-tpl button,.bt-ip,.bt-seg button{height:40px}.bt-gm,.bt-icon-btn,.bt-nm{width:40px;justify-content:center}.bt-av{width:44px;height:44px}.bt-dlg-b :is(input[type=text],select,textarea){min-height:42px;font-size:16px}.bt-menu button{min-height:44px}}
""" + avatar_ui.CSS + launch_ui.CSS + kids_ui.CSS + memo_ui.CSS + profile_ui.CSS
CSS += f"""@media (max-width:600px){{.head.hm .menu>.pop>:is(.bt-mi,.bt-card-mi)::before{{{lineicon.css(f'<path d="{icons.path("bot")}"/>', "18px")}}}}}
"""

_JS = r"""
function btGo(url){go(url,true,null)}
(function(){
if(!sl||!document.body.hasAttribute("data-list"))return;
document.body.insertAdjacentHTML("beforeend",__HTML__);
const IC=__ICONS__;
let state={bots:[],groups:[]},folds={};
function readFolds(){try{folds=JSON.parse(localStorage.getItem("tower.botFold")||"{}")||{}}catch(e){}}
readFolds();
const toast=(msg,isErr)=>isErr?towerAsk({title:msg},[{label:"知道了",tone:"main"}]):(document.querySelectorAll(".lt-toast").forEach(t=>t.remove()),ltToast(msg),document.body.lastElementChild.classList.add("bt-ok"));  // 没办成的要人点掉，办成的自己收
async function postJson(url,body){let res,data={};
  try{res=await fetch(url,{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(body)})}
  catch(e){return{ok:false,data:{error:"网络断了，不确定有没有办成，请刷新看看"}}}
  try{data=await res.json()}catch(e){}return{ok:res.ok&&data.ok!==false,data}}
async function refresh(){try{const r=await fetch("/bots/m",{cache:"no-store",credentials:"same-origin"});if(!r.ok)return false;state=await r.json();return true}catch(e){return false}}
async function fresh(id){if(!await refresh()){toast("读不到机器人，请稍后再试",true);return null}
  const bot=id&&state.bots.find(b=>b.id===id);if(id&&!bot)toast("这个机器人刚变过，请刷新后再试",true);return bot||(id?null:state)}
async function arrange(body,done){const{ok,data}=await postJson("/bots/arrange",body);if(!ok){toast(data.error||"没办成，请重试",true);return false}if(done)toast(done);poll();return true}

/* ---- 列表刷新后补回：选中、收起、名字旁的箭头 ---- */
function shut(key){return key in folds?folds[key]===1:key==="off"}
function paint(){sl.querySelectorAll(".bt-g").forEach(g=>{const off=shut(g.dataset.g);g.classList.toggle("shut",off);g.querySelector("[data-bt-fold]").setAttribute("aria-expanded",String(!off))});
  let mine="";sl.querySelectorAll(".bots a[data-pid]").forEach(a=>{const on=a.dataset.pid===P;a.classList.toggle("sel",on);if(on){mine=a.dataset.bot;a.setAttribute("aria-current","true")}else a.removeAttribute("aria-current")});
  const nm=document.querySelector("#main .head .hl b.nm"),old=document.querySelector("#main .bt-nm");
  const more=document.querySelector("#main .bt-mi");if(more){more.hidden=!mine;more.dataset.bot=mine}
  const cmi=document.querySelector("#main .bt-card-mi");if(cmi){cmi.hidden=!mine;cmi.dataset.bot=mine}
  if(!nm||!mine){if(old)old.remove();if(nm){nm.classList.remove("bt-can");nm.removeAttribute("title");delete nm.dataset.bot}return}
  nm.classList.add("bt-can");nm.title="点此打开机器人资料卡";nm.dataset.bot=mine;if(old){old.dataset.bot=mine;return}
  const b=document.createElement("button");b.type="button";b.className="bt-nm";b.dataset.bot=mine;b.title="机器人设置";b.setAttribute("aria-label","机器人设置");b.setAttribute("aria-haspopup","menu");b.innerHTML=IC["chevron-down"];nm.appendChild(b)}
new MutationObserver(paint).observe(sl,{childList:true});mounts.push(paint);addEventListener("storage",e=>{if(e.key==="tower.botFold"){readFolds();paint()}});  // 别的窗口收起展开，这边跟上，也免得拿旧记录盖回去
document.addEventListener("tower-painted",paint);paint();

/* ---- 菜单 ---- */
let asked=0,openAt=null;
addEventListener("pointerdown",()=>{openAt=ltM&&ltM._at||null},true);
function menu(at,x,y,rows){ltClose();const m=document.createElement("div");m.className="lt-menu bt-menu";m.setAttribute("role","menu");m._at=at;
  rows.forEach(r=>{if(!r)return;if(r.note){const s=document.createElement("small");s.textContent=r.note;m.appendChild(s);return}
    const b=document.createElement("button");b.type="button";b.setAttribute("role","menuitem");b.innerHTML=(r.icon?IC[r.icon]:"")+"<span>"+esc(r.label)+"</span>";b.disabled=!!r.off;if(r.on)b.className="on";
    b.onclick=()=>{if(!r.keep)ltClose();r.run()};m.appendChild(b)});
  document.body.appendChild(m);ltM=m;m.style.left=Math.max(4,Math.min(x,innerWidth-m.offsetWidth-4))+"px";m.style.top=Math.max(4,Math.min(y,innerHeight-m.offsetHeight-4))+"px";
  const f=m.querySelector("button:not(:disabled)");if(f)f.focus()}
async function under(at,rows,x,y){if(openAt===at){openAt=null;return}const mine=++asked,r=at.getBoundingClientRect(),got=await rows();if(!got||mine!==asked)return;menu(at,x===undefined?r.left:x,y===undefined?r.bottom+4:y,got)}
function whyNoSwap(b){return b.boss?"它是总管，换工具要走交接":b.self_run?b.self_run:b.restart_daily?"它每天自动交接重启，不能换工具":b.state==="sleeping"?"先唤醒，再换工具":b.state==="running"?"正在干活，停下来再换工具":""}
function botRows(b,at,x,y){const on=b.pane!=="",why=on&&!b.can_swap?whyNoSwap(b):"";return[
  {icon:"bot",label:"资料卡",run:()=>openCard(b.id)},
  {icon:"star",label:b.focus?"取消重点":"设为重点",run:()=>arrange({op:"focus",id:b.id,name:b.name,on:!b.focus},b.focus?"已取消重点，回到所在分组":"已设为重点，放大显示")},
  {icon:"folder",label:"移到分组",keep:true,run:()=>menu(at,x,y,[{note:"移到分组"}].concat(state.groups.map(g=>({label:g.name+(state.groups.some(o=>o!==g&&o.name===g.name)?"（"+(g.hub==="work"?"工作":"个人")+"）":""),on:g.id===b.group,off:g.id===b.group,run:()=>arrange({op:"move",id:b.id,name:b.name,group:g.id},"已移到「"+g.name+"」")}))))},
  {icon:"pencil",label:"编辑",run:()=>openCard(b.id,true)},
  on?{icon:"refresh-cw",label:"换工具",off:!b.can_swap,run:()=>openGo(b,true)}:{icon:"play",label:"启动",off:!!b.self_run,run:()=>openGo(b,false)},
  why?{note:why}:!on&&b.self_run?{note:b.self_run}:null,
  !on?null:b.state==="sleeping"?{icon:"sun",label:"唤醒",run:()=>ltSleep({dataset:{pid:b.pane}},"wake")}:{icon:"moon",label:"休眠",off:!b.can_sleep,run:()=>ltSleep({dataset:{pid:b.pane}},"sleep")}]}
function botMenu(at,id,x,y){const r=at.getBoundingClientRect();if(x===undefined){x=r.left;y=r.bottom+4}under(at,async()=>{const b=await fresh(id);return b&&botRows(b,at,x,y)},x,y)}
function groupMenu(at){const id=at.dataset.btGroup;under(at,async()=>{if(!await fresh())return null;const g=state.groups.find(o=>o.id===id),i=state.groups.indexOf(g);if(!g)return null;
  return[{note:g.name+" · 归"+(g.hub==="work"?"工作":"个人")},
  {icon:"pencil",label:"改名",run:async()=>{const v=await towerAsk({title:"分组改名",input:g.name,max:24},[{label:"取消"},{label:"保存",value:true,tone:"main"}]);if(v!==undefined&&v.trim()!==g.name)arrange({op:"group_rename",id,name:v})}},
  {icon:"arrow-up",label:"上移",off:!i,run:()=>arrange({op:"group_up",id})},
  {icon:"trash-2",label:"删除分组",off:!state.groups.some(o=>o!==g&&o.hub===g.hub),run:async()=>{if(await towerAsk({title:"删除分组「"+g.name+"」？",detail:"里面的机器人不会删，会移到同一边的第一个分组。"},[{label:"取消"},{label:"删除",value:true,tone:"danger"}]))arrange({op:"group_delete",id},"已删除分组")}}]})}

/* ---- 新建、编辑 ---- */
let editing=null,saving=false,icon="bot",hub="work";
function formErr(id,msg){$(id).textContent=msg||"";$(id).hidden=!msg}
function press(box,on){box.querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",String(on(b))))}
function groupOptions(value){$("bf-group").innerHTML=[["work","工作"],["personal","个人"]].map(h=>{const gs=state.groups.filter(g=>g.hub===h[0]);return gs.length?'<optgroup label="'+h[1]+'">'+gs.map(g=>'<option value="'+esc(g.id)+'">'+esc(g.name)+"</option>").join("")+"</optgroup>":""}).join("");$("bf-group").value=value}
const firstGroup=h=>(state.groups.find(g=>g.hub===h)||state.groups[0]||{}).id;
function openEdit(b){editing=b||null;saving=false;const tpl=(state.templates||[]).filter(t=>!state.bots.some(o=>o.name===t.name)),fixed=b&&b.fixed_name||"";
  $("bt-edit-title").textContent=b?"编辑「"+b.name+"」":"新建机器人";$("bf-save").textContent=b?"保存":"下一步：选工具";$("bf-save").disabled=false;$("bf-del").hidden=!b;
  $("bf-tpl-row").hidden=!!b||!tpl.length;$("bf-tpl").innerHTML=tpl.map(t=>'<button type="button" aria-pressed="false" data-tpl="'+esc(t.name)+'">'+esc(t.name)+"</button>").join("");
  $("bf-name").value=b?b.name:"";$("bf-name").disabled=!!fixed;$("bf-fixed").textContent=fixed;$("bf-role").value=b?b.role:"";$("bf-boss").checked=!!(b&&b.boss);
  $("bf-nosleep-row").hidden=!b||b.no_sleep_tip===null;$("bf-nosleep").checked=!!(b&&b.no_sleep_tip);
  groupOptions(b?b.group:firstGroup(sl.dataset.hubView==="personal"?"personal":"work"));startLook(b);formErr("bf-err");$("bt-edit").showModal();if(!fixed)$("bf-name").focus()}
$("bf-tpl").onclick=e=>{const k=e.target.closest("[data-tpl]"),t=k&&state.templates.find(o=>o.name===k.dataset.tpl);if(!t)return;press($("bf-tpl"),b=>b===k);
  $("bf-name").value=t.name;$("bf-role").value=t.role;$("bf-boss").checked=t.boss;$("bf-group").value=firstGroup(t.hub);setIcon(t.icon)};
$("bf-icons").onclick=e=>{const k=e.target.closest("[data-icon]");if(k)setIcon(k.dataset.icon)};
$("bt-form").onsubmit=async e=>{e.preventDefault();if(saving)return;const was=editing,body={name:$("bf-name").value.trim(),group:$("bf-group").value,icon,...lookBody(),role:$("bf-role").value.trim(),boss:$("bf-boss").checked};
  if(was){body.id=was.id;body.was=was.name;if(!$("bf-nosleep-row").hidden)body.no_sleep_tip=$("bf-nosleep").checked}
  saving=true;$("bf-save").disabled=true;formErr("bf-err");const{ok,data}=await postJson("/bots/save",body);saving=false;$("bf-save").disabled=false;
  if(!ok){formErr("bf-err",data.error||"没保存成，请重试");return}
  $("bt-edit").close();poll();if(was){toast("已保存");return}
  const b=await fresh(data.bot.id);if(!b)return;
  if(b.pane)toast("「"+b.name+"」本来就开着，已放进机器人区");else if(b.self_run)toast(b.self_run,true);else openGo(b,false)};
$("bf-del").onclick=async()=>{const b=editing;if(!b)return;$("bt-edit").close();
  if(!await towerAsk({title:"删除机器人「"+b.name+"」？",detail:b.pane?"它的窗口不会关，会回到下面的任务会话里；它的规矩和笔记不再用。":"它的规矩和笔记不再用，以前的聊天记录还在。"},[{label:"取消"},{label:"删除",value:true,tone:"danger"}]))return;
  const{ok,data}=await postJson("/bots/delete",{id:b.id,name:b.name});if(!ok){toast(data.error||"没删掉，请重试",true);return}toast("已删除");poll()};

/* ---- 新建分组 ---- */
function setHub(h){hub=h;press($("bh-hub"),b=>b.dataset.h===h)}
$("bh-hub").onclick=e=>{const k=e.target.closest("[data-h]");if(k)setHub(k.dataset.h)};
function openGroup(){$("bh-name").value="";setHub(sl.dataset.hubView==="personal"?"personal":"work");formErr("bh-err");$("bt-group").showModal();$("bh-name").focus()}
$("bt-gform").onsubmit=async e=>{e.preventDefault();const name=$("bh-name").value.trim(),{ok,data}=await postJson("/bots/arrange",{op:"group_add",name,hub});if(!ok){formErr("bh-err",data.error||"没建成，请重试");return}
  $("bt-group").close();toast("已新建分组「"+name+"」");poll()};

/* ---- 点击总入口 ---- */
document.querySelectorAll(".bt-dlg").forEach(d=>{d.addEventListener("keydown",e=>e.stopPropagation());d.addEventListener("click",e=>{if(e.target===d||e.target.closest("[data-bt-shut]"))d.close()})});  // 弹窗里按 Esc 只关它，不带停会话
document.addEventListener("click",e=>{const t=e.target.closest&&e.target.closest("[data-bt-fold],[data-bt-group],[data-bt-start],[data-bt-new],.bt-nm,.bt-mi,.bt-card-mi,.head .nm.bt-can");if(!t)return;
  if(t.matches("[data-bt-fold]")){const g=t.closest(".bt-g").dataset.g,to=shut(g)?0:1;readFolds();folds[g]=to;try{localStorage.setItem("tower.botFold",JSON.stringify(folds))}catch(x){}paint()}
  else if(t.dataset.btGroup)groupMenu(t);
  else if(t.dataset.btNew==="group")openGroup();
  else if(t.dataset.btNew==="look")openLooks();
  else if(t.dataset.btNew)fresh().then(ok=>ok&&openEdit(null));
  else if(t.matches("[data-bt-start]"))fresh(t.dataset.bot).then(b=>{if(!b)return;if(b.pane){poll();btGo(b.url)}else if(b.self_run)toast(b.self_run,true);else openGo(b,false)});
  else if(t.matches(".bt-card-mi")){t.closest("details").open=false;openCard(t.dataset.bot)}
  else if(t.matches(".bt-mi")){const r=t.closest(".menu").getBoundingClientRect();t.closest("details").open=false;botMenu(t,t.dataset.bot,r.right-216,r.bottom+4)}
  else if(t.matches(".bt-nm")){botMenu(t,t.dataset.bot)}
  else{const b=document.querySelector("#main .bt-nm"),id=t.dataset.bot||(b&&b.dataset.bot);if(id)openCard(id)}});
sl.addEventListener("contextmenu",e=>{const a=e.target.closest(".bots [data-bot]");if(!a||!matchMedia("(hover:hover)").matches)return;e.preventDefault();openAt=null;botMenu(a,a.dataset.bot,e.clientX,e.clientY)});
"""

def js():
    used = ("bot", "chevron-down", "star", "folder", "pencil", "refresh-cw", "play", "moon", "sun", "arrow-up", "trash-2")
    head = _JS.replace("__HTML__", json.dumps(_HTML + launch_ui.HTML + profile_ui.HTML, ensure_ascii=False)).replace("__ICONS__", json.dumps({k: icons.svg(k) for k in used}))
    return kids_ui.js() + head + avatar_ui.JS + launch_ui.JS + profile_ui.js() + "\n})();\n"
