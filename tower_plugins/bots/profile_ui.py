"""机器人资料卡（页内右滑抽屉 / 手机端底部大抽屉）。

整合头像与状态、高频操作（唤醒/休眠、设为重点、换工具、移分组）、职责就地编辑、
规矩和笔记（待点头/新增/编辑/删除/升规矩）、以及完整档案原地编辑（改名/分组/头像风格与上传/总管/免休眠开关）和删除。
脚本并进 side_ui 的闭包里，复用 state / fresh / refresh / arrange / postJson / toast / drawn / loadLooks / openGo / ltSleep / whyNoSwap。"""
import json

from tower_app.features.web.core import mirror_icons as icons
from . import avatars, memo

_X = icons.svg("x", "bt-ic")
_LOOK_BTNS = ('<button type="button" data-bc-look="">跟整套</button>'
              + "".join(f'<button type="button" data-bc-look="{k}">{n}</button>' for k, n, _ in avatars.STYLES)
              + '<button type="button" data-bc-look="img">上传图片</button>')

HTML = f'''
<div id="bt-card-veil" class="bt-cv" hidden>
  <aside id="bt-card" class="bt-cd" role="dialog" aria-modal="true" aria-labelledby="bc-title">
    <div class="bt-cd-h"><strong id="bc-title">机器人资料卡</strong><button type="button" class="bt-icon-btn" data-bc-shut aria-label="关闭">{_X}</button></div>
    <div class="bt-cd-b" id="bc-body"></div>
    <div class="bt-cd-f" id="bc-foot"></div>
  </aside>
</div>'''

CSS = """
.bt-cv[hidden],.bt-cd [hidden]{display:none!important}
.bt-cv{position:fixed;inset:0;z-index:920;display:flex;justify-content:flex-end;background:rgba(0,0,0,.38);font:14px/1.5 var(--sans);color:var(--fg)}
body:has(>.bt-cv:not([hidden])) .lt-menu.bt-menu{z-index:930}
html:has(>body>.bt-cv:not([hidden]))>tower-voice{visibility:hidden}
.bt-cd{width:min(450px,92vw);height:100dvh;display:flex;flex-direction:column;background:var(--card);border-left:1px solid var(--line);box-shadow:-12px 0 36px rgba(0,0,0,.22)}
.bt-cd-h{flex:none;display:flex;align-items:center;justify-content:space-between;gap:8px;padding:12px 12px 12px 18px;border-bottom:1px solid var(--line);font-size:15px}
.bt-cd-b{flex:1;min-height:0;overflow-y:auto;padding:16px 18px;display:flex;flex-direction:column;gap:16px}
.bt-cd-f{flex:none;display:flex;align-items:center;gap:8px;padding:12px 18px;border-top:1px solid var(--line);background:var(--card)}
.bt-cd svg{flex:none;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
.bt-cd :is(button,input,textarea,select):focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.bc-hero{display:flex;align-items:center;gap:12px}
.bc-hero .bt-av{width:54px;height:54px}.bc-hero .bt-av.k-line svg{width:24px;height:24px}
.bc-hi{flex:1;min-width:0}.bc-nm{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.bc-nm b{font-size:16px;font-weight:650;overflow-wrap:anywhere}
.bc-meta{margin-top:2px;font-size:12px;color:var(--mute)}
.bc-pill{display:inline-flex;align-items:center;padding:1px 8px;border-radius:99px;font-size:11.5px;font-weight:600;white-space:nowrap;background:var(--sunk);color:var(--mute)}
.bc-pill.running{background:color-mix(in srgb,var(--run) 14%,transparent);color:var(--run)}
.bc-pill.waiting,.bc-pill.sleeping{background:var(--waitbg);color:var(--wait)}
.bc-pill.boss{background:color-mix(in srgb,var(--acc) 14%,transparent);color:var(--acc)}
.bc-ops{display:flex;flex-wrap:wrap;gap:6px}
.bc-sec-h{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px}
.bc-sec-h b{font-size:13.5px;font-weight:650}.bc-sec-h em{font-style:normal;font-size:12px;color:var(--faint);font-variant-numeric:tabular-nums}
.bc-role{padding:9px 11px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--sunk);font-size:13.5px;line-height:1.55;overflow-wrap:anywhere}
.bc-role.empty{color:var(--faint)}
.bc-ta{display:block;width:100%;box-sizing:border-box;padding:8px 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--fg);font:13.5px/1.5 var(--sans);resize:vertical}
.bc-ta:focus-visible{border-color:var(--acc)}
.bc-ask{padding:10px 12px;border:1px solid color-mix(in srgb,var(--wait) 42%,var(--line));border-radius:11px;background:color-mix(in srgb,var(--wait) 8%,var(--card));display:flex;flex-direction:column;gap:6px}
.bc-ask small{font-size:12px;color:var(--wait);font-weight:600}.bc-ask p{margin:0;font-size:13.5px;overflow-wrap:anywhere}
.bc-r{display:flex;align-items:flex-start;gap:4px;padding:7px 0;border-top:1px solid var(--line)}.bc-r:first-child{border-top:0}
.bc-r>div{flex:1;min-width:0;padding:4px 0;font-size:13.5px;line-height:1.5;overflow-wrap:anywhere}.bc-r small{display:block;color:var(--mute);font-size:12px}
.bc-r .bt-btn,.bc-r .bt-icon-btn{flex:none}.bc-r .bt-icon-btn svg{width:15px;height:15px}
.bc-r .bt-icon-btn.sure{width:auto;padding:0 10px;color:var(--old);font-size:12.5px;font-weight:600;white-space:nowrap}
.bc-r:has(textarea){flex-wrap:wrap;justify-content:flex-end;gap:6px}.bc-r textarea{flex:0 0 100%;min-height:60px}
.bc-none{padding:6px 0;color:var(--faint);font-size:13px}
.bc-add{display:flex;gap:6px;margin-top:8px}.bc-add input{flex:1;min-width:0;height:34px;box-sizing:border-box;padding:0 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--fg);font:13.5px var(--sans)}
.bc-add .bt-btn{flex:none;height:34px}
.bc-tip{margin:2px 0 6px;color:var(--mute);font-size:12px;line-height:1.5}
.bc-note{margin:0;font-size:12.5px;color:var(--mute)}
.bc-sm{height:30px;padding:0 10px;font-size:12px}
.bc-form{display:flex;flex-direction:column;gap:12px}
.bc-form label{display:flex;flex-direction:column;gap:5px;min-width:0;font-size:13px;color:var(--mute)}
.bc-form :is(input[type=text],select,textarea){width:100%;height:38px;box-sizing:border-box;margin:0;padding:0 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);color:var(--fg);font:14px var(--sans)}
.bc-form textarea{height:auto;padding:8px 10px;resize:vertical}
.bc-form .bt-check{flex-direction:row;align-items:flex-start;gap:9px;color:var(--fg);cursor:pointer}
#bc-face .bt-av{width:56px;height:56px}#bc-face .bt-av.k-line svg{width:24px;height:24px}
.bt-cd .bt-ip{height:48px;border-color:transparent;background:none}.bt-cd .bt-ip .bt-av{width:38px;height:38px}
.bt-cd .bt-icon-grid{grid-template-columns:repeat(6,minmax(0,1fr));gap:4px}
@media (max-width:899px),(pointer:coarse){
  .bt-cv{align-items:flex-end}
  .bt-cd{width:100%;height:min(88dvh,760px);border-left:0;border-top:1px solid var(--line);border-radius:18px 18px 0 0;box-shadow:0 -12px 36px rgba(0,0,0,.28)}
  .bt-cd-f{padding-bottom:calc(12px + env(safe-area-inset-bottom))}
  .bc-add input{height:42px;font-size:16px}.bc-add .bt-btn,.bc-sm{height:40px}.bc-ta{font-size:16px}
  .bc-form :is(input[type=text],select,textarea){min-height:42px;font-size:16px}
}
"""

JS = r"""
/* ---- 机器人资料卡（页内右滑抽屉，含档案原地编辑） ---- */
let bc=null;  // {id, bot, memo, mode:"view"|"edit", roleEdit, editN, sureKey, busy, err, ed:{name,group,role,boss,nosleep,icon,look,photo,photoUrl}}
const BC_IC=__IC__,BC_LOOKS=__LOOKS__;
const bcDay=at=>{const d=new Date(at*1000);return(d.getMonth()+1)+"月"+d.getDate()+"日"};
function bcOpen(){return !$("bt-card-veil").hidden}
function bcShut(){ltClose();$("bt-card-veil").hidden=true;bc=null}
function bcFace(b){
  const v=b.avatar||"",img=v.startsWith("img:");
  const use=img?"img":v||state.style,url=img?"/bots/avatar?f="+encodeURIComponent(v.slice(4)):"";
  const cls={running:" s-run",sleeping:" s-slp",offline:" s-off"}[b.state]||"";
  return drawn(use,b.icon,url).replace('class="bt-av ', 'class="bt-av t-'+esc(b.tone||"p")+cls+' ');
}
function bcGroupName(b){const g=(state.groups||[]).find(x=>x.id===b.group);return g?g.name:(b.hub==="personal"?"个人":"工作")}
function bcStartEdit(b){
  const v=b.avatar||"",img=v.startsWith("img:");
  bc.mode="edit";bc.err="";bc.roleEdit=false;bc.editN=0;bc.sureKey="";
  bc.ed={name:b.name,group:b.group,role:b.role||"",boss:!!b.boss,nosleep:!!b.no_sleep_tip,icon:b.icon||"bot",
    look:img?"img":v,photo:"",photoUrl:img?"/bots/avatar?f="+encodeURIComponent(v.slice(4)):""};
}
function bcDrawLook(){
  if(!bc||bc.mode!=="edit"||!bc.ed)return;
  const ed=bc.ed,own=ed.look==="img",use=own?"img":ed.look||state.style;
  press($("bc-look"),b=>b.dataset.bcLook===ed.look);
  $("bc-up").hidden=!own;$("bc-icons").hidden=own;
  $("bc-face").innerHTML=drawn(own&&!ed.photoUrl?state.style:use,ed.icon,ed.photoUrl);
  if(own)return;
  const at=document.activeElement&&document.activeElement.dataset.bcIcon;
  $("bc-icons").innerHTML=(state.icons||[]).map(i=>'<button type="button" class="bt-ip" data-bc-icon="'+esc(i.key)+'" title="'+esc(i.name)+'" aria-label="'+esc(i.name)+'" aria-pressed="'+(i.key===ed.icon)+'">'+drawn(use,i.key)+"</button>").join("");
  if(at){const k=$("bc-icons").querySelector('[data-bc-icon="'+at+'"]');if(k)k.focus()}
}
async function bcReload(){
  if(!bc)return false;
  const who=bc,b=await fresh(who.id);
  if(!b||bc!==who)return false;
  who.bot=b;await loadLooks();
  if(bc!==who)return false;
  if(!b.self_run){
    try{
      const r=await fetch("/bots/memo?id="+encodeURIComponent(b.id),{cache:"no-store",credentials:"same-origin"});
      const d=await r.json();
      if(bc!==who)return false;
      if(r.ok)who.memo=d;else who.err=d.error||"规矩和笔记读不出来";
    }catch(e){if(bc===who)who.err="网络断了，没读到规矩和笔记"}
  }else who.memo=null;
  return true;
}
function bcDrawEdit(){
  const b=bc.bot,ed=bc.ed,fixed=b.fixed_name||"";
  const grpOpts=[["work","工作"],["personal","个人"]].map(h=>{
    const gs=(state.groups||[]).filter(g=>g.hub===h[0]);
    return gs.length?'<optgroup label="'+h[1]+'">'+gs.map(g=>'<option value="'+esc(g.id)+'"'+(g.id===ed.group?" selected":"")+'>'+esc(g.name)+"</option>").join("")+"</optgroup>":"";
  }).join("");
  $("bc-title").textContent="编辑「"+b.name+"」";
  $("bc-body").innerHTML='<form class="bc-form" id="bc-edit-form">'
    +'<div class="bt-row2"><label>名称<input type="text" id="bc-name" required maxlength="48" value="'+esc(ed.name)+'"'+(fixed?" disabled":"")+' autocomplete="off"></label>'
    +'<label>放到哪个分组<select id="bc-group">'+grpOpts+"</select></label></div>"
    +(fixed?'<p class="bc-note" id="bc-fixed">'+esc(fixed)+"</p>":"")
    +'<div class="bt-field"><span class="bt-fl">头像</span><div class="bt-look"><span id="bc-face"></span><div class="bt-tpl" id="bc-look" role="group" aria-label="头像风格">'+BC_LOOKS+'</div></div>'
    +'<div class="bt-icon-grid" id="bc-icons" role="group" aria-label="挑一个"></div>'
    +'<div class="bt-up" id="bc-up" hidden><button type="button" class="bt-btn" id="bc-file">选一张图片</button><small>自动裁成圆形小图</small><input type="file" accept="image/*" id="bc-pick" hidden></div></div>'
    +'<label>职责<textarea id="bc-role-f" rows="2" maxlength="240" placeholder="它固定负责什么，改完下一句话起生效">'+esc(ed.role)+"</textarea></label>"
    +'<label class="bt-check"><input type="checkbox" id="bc-boss"'+(ed.boss?" checked":"")+'><span>它是总管<small>右边默认列出手下的会话；换工具要走交接</small></span></label>'
    +(b.no_sleep_tip===null?"":'<label class="bt-check" id="bc-nosleep-row"><input type="checkbox" id="bc-nosleep"'+(ed.nosleep?" checked":"")+'><span>闲着时不提示休眠</span></label>')
    +'<p class="bt-err" id="bc-err" role="alert"'+(bc.err?"":" hidden")+'>'+esc(bc.err||"")+"</p></form>";
  $("bc-foot").innerHTML='<button type="button" class="bt-btn bt-danger" data-bc="del">删除机器人</button><span class="bt-sp"></span>'
    +'<button type="button" class="bt-btn" data-bc="edit_cancel">取消</button>'
    +'<button type="submit" form="bc-edit-form" class="bt-btn bt-primary" id="bc-save"'+(bc.busy?" disabled":"")+'>保存</button>';
  bcDrawLook();
}
function bcDraw(){
  if(!bc||!bc.bot)return;
  if(bc.mode==="edit"){bcDrawEdit();return}
  const b=bc.bot,d=bc.memo,on=b.pane!=="",why=on&&!b.can_swap?whyNoSwap(b):"";
  const hubCn=b.hub==="personal"?"个人":"工作",meta=[hubCn,bcGroupName(b),b.agent||""].filter(Boolean).join(" · ");
  const priWake=b.state==="sleeping"?" bt-primary":"";
  const sleepBtn=!on?(b.self_run?"":'<button type="button" class="bt-btn bt-primary" data-bc="start">启动</button>')
    :b.state==="sleeping"?'<button type="button" class="bt-btn'+priWake+'" data-bc="wake">唤醒</button>'
    :'<button type="button" class="bt-btn" data-bc="sleep"'+(b.can_sleep?"":" disabled")+'>休眠</button>';
  const swapBtn=on?'<button type="button" class="bt-btn" data-bc="swap"'+(b.can_swap?"":" disabled")+(why?' title="'+esc(why)+'"':"")+'>换工具</button>':"";
  const ops='<div class="bc-ops">'+sleepBtn
    +'<button type="button" class="bt-btn" data-bc="focus">'+(b.focus?"取消重点":"设为重点")+"</button>"
    +swapBtn+'<button type="button" class="bt-btn" data-bc="move">移分组</button></div>'
    +(why?'<p class="bc-note">'+esc(why)+"</p>":!on&&b.self_run?'<p class="bc-note">'+esc(b.self_run)+"</p>":"");

  const roleSec='<div><div class="bc-sec-h"><b>职责</b>'
    +(bc.roleEdit?"":'<button type="button" class="bt-btn bc-sm" data-bc="role_edit">修改</button>')+'</div>'
    +(bc.roleEdit
      ?'<textarea class="bc-ta" id="bc-role-in" rows="3" maxlength="240" aria-label="机器人职责">'+esc(b.role||"")+'</textarea>'
        +'<div class="bc-ops" style="margin-top:6px;justify-content:flex-end"><button type="button" class="bt-btn bc-sm" data-bc="role_cancel">取消</button>'
        +'<button type="button" class="bt-btn bt-primary bc-sm" data-bc="role_save">保存职责</button></div>'
      :'<div class="bc-role'+(b.role?"":" empty")+'">'+esc(b.role||"还没写职责，点「修改」补充，改完下一句话起生效。")+"</div>")+"</div>";

  let memoSec="";
  if(!b.self_run&&d){
    const asks=d.asks.length?'<section id="bc-asks">'+d.asks.map(r=>'<div class="bc-ask"><small>它想加一条规矩，你点了才算</small><p>'+esc(r.text)+'</p>'
      +'<div class="bc-ops"><button type="button" class="bt-btn bt-primary bc-sm" data-bcm="ask_yes" data-n="'+r.n+'">记下</button>'
      +'<button type="button" class="bt-btn bc-sm" data-bcm="ask_no" data-n="'+r.n+'">不用</button></div></div>').join("")+"</section>":"";
    const delBtn=(act,n,key)=>bc.sureKey===key
      ?'<button type="button" class="bt-icon-btn sure" data-bcm="'+act+'" data-n="'+n+'">确定删掉</button>'
      :'<button type="button" class="bt-icon-btn" data-bc-sure="'+key+'" aria-label="删除" title="删除">'+BC_IC["trash-2"]+"</button>";
    const rules=d.rules.length?d.rules.map(r=>'<div class="bc-r">'+(bc.editN===r.n
      ?'<textarea class="bc-ta" id="bc-rule-ed" rows="2" maxlength="__LONG__" aria-label="改这条规矩">'+esc(r.text)+'</textarea>'
        +'<button type="button" class="bt-btn bc-sm" data-bc="rule_back">取消</button>'
        +'<button type="button" class="bt-btn bt-primary bc-sm" data-bcm="rule_set" data-n="'+r.n+'">保存</button>'
      :'<div>'+esc(r.text)+'</div><button type="button" class="bt-icon-btn" data-bc-edit="'+r.n+'" aria-label="修改" title="修改">'+BC_IC.pencil+"</button>"+delBtn("rule_del",r.n,"r"+r.n))+"</div>").join("")
      :'<div class="bc-none">还没有规矩。在下方直接加，或聊天里跟它说「以后都……」。</div>';
    const notes=d.notes.length?d.notes.map(r=>'<div class="bc-r"><div>'+esc(r.text)+"<small>"+esc(d.why[r.why]||"")+" · "+bcDay(r.at)+"</small></div>"
      +'<button type="button" class="bt-btn bc-sm" data-bcm="note_up" data-n="'+r.n+'">升成规矩</button>'+delBtn("note_del",r.n,"n"+r.n)+"</div>").join("")
      :'<div class="bc-none">还没有自记笔记。</div>';
    memoSec=asks
      +'<section id="bc-rules"><div class="bc-sec-h"><b>你定的规矩</b><em>'+(d.rules.length?d.rules.length+" 条 · ":"")+'下一句话生效</em></div>'
      +'<div>'+rules+'</div>'
      +'<form class="bc-add" id="bc-add-form"><input type="text" id="bc-new-rule" maxlength="__LONG__" placeholder="加一条规矩，如：先说结论，再说原因" aria-label="加一条规矩" autocomplete="off"><button type="submit" class="bt-btn bt-primary">加上</button></form></section>'
      +'<section id="bc-notes"><div class="bc-sec-h"><b>它自己记的笔记</b><em>'+d.notes.length+"/"+d.max+' · 冲突时听规矩</em></div><p class="bc-tip">被你纠正过、或同一个坑又踩了一次，它才记。</p><div>'+notes+"</div></section>";
  }

  $("bc-title").textContent="机器人资料卡";
  $("bc-body").innerHTML='<div class="bc-hero">'+bcFace(b)+'<div class="bc-hi"><div class="bc-nm"><b>'+esc(b.name)+'</b><span class="bc-pill '+esc(b.state)+'">'+esc(b.state_label)+"</span>"
    +(b.boss?'<span class="bc-pill boss">总管</span>':"")+'</div><div class="bc-meta">'+esc(meta)+"</div></div></div>"
    +ops+roleSec+memoSec+'<p class="bt-err" id="bc-err" role="alert"'+(bc.err?"":" hidden")+'>'+esc(bc.err||"")+"</p>";
  $("bc-foot").innerHTML='<button type="button" class="bt-btn bt-danger" data-bc="del">删除机器人</button><span class="bt-sp"></span>'
    +'<button type="button" class="bt-btn" data-bc="edit_all">编辑头像与名称</button>';
}
async function openCard(id,edit){
  const who=bc={id,bot:null,memo:null,mode:edit?"edit":"view",roleEdit:false,editN:0,sureKey:"",busy:false,err:"",ed:null};
  $("bc-body").innerHTML='<div class="bc-none">正在读取…</div>';$("bc-foot").innerHTML="";
  $("bt-card-veil").hidden=false;
  if(await bcReload()){if(bc===who){if(edit)bcStartEdit(bc.bot);bcDraw()}}else if(bc===who)bcShut();
}
function bcShowErr(msg){
  if(!bc)return;
  bc.err=msg||"";const el=$("bc-err");
  if(el){el.textContent=bc.err;el.hidden=!bc.err;if(bc.err)el.scrollIntoView({block:"nearest"})}
}
async function bcMemoDo(op,n,text){
  if(!bc||!bc.bot||bc.busy)return false;
  const who=bc;who.busy=true;bcShowErr("");
  const{ok,data}=await postJson("/bots/memo",{id:who.bot.id,name:who.bot.name,op,n:n||0,text:text||""});
  who.busy=false;if(bc!==who)return false;
  if(!ok){
    const msg=data.error||"没改成，请重试";
    if(who.editN||op==="rule_add"){bcShowErr(msg);return false}
    who.err=msg;
  }else{who.editN=0;who.sureKey=""}
  if(await bcReload())bcDraw();
  document.dispatchEvent(new Event("bt-stale"));return ok;
}
$("bt-card-veil").addEventListener("change",e=>{
  if(!bc||bc.mode!=="edit"||!bc.ed||e.target.id!=="bc-pick")return;
  const f=e.target.files[0];e.target.value="";if(!f)return;
  const url=URL.createObjectURL(f),im=new Image(),who=bc,ed=bc.ed;
  im.onload=()=>{URL.revokeObjectURL(url);if(bc!==who||who.mode!=="edit"||who.ed!==ed)return;
    const n=Math.min(im.width,im.height),c=document.createElement("canvas"),g=c.getContext("2d");
    c.width=c.height=128;g.fillStyle="#fff";g.fillRect(0,0,128,128);g.drawImage(im,(im.width-n)/2,(im.height-n)/2,n,n,0,0,128,128);
    ed.photo=ed.photoUrl=c.toDataURL("image/jpeg",.86);bcShowErr("");bcDrawLook()};
  im.onerror=()=>{URL.revokeObjectURL(url);if(bc===who&&who.mode==="edit"&&who.ed===ed)bcShowErr("这张图打不开，换一张试试")};
  im.src=url;
});
$("bt-card-veil").addEventListener("click",async e=>{
  if(e.target===$("bt-card-veil")||e.target.closest("[data-bc-shut]")){bcShut();return}
  if(!bc||!bc.bot)return;
  const b=bc.bot;
  if(e.target.id==="bc-file"){const p=$("bc-pick");if(p)p.click();return}
  const lk=e.target.closest("[data-bc-look]");if(lk&&bc.ed){bc.ed.look=lk.dataset.bcLook;bcDrawLook();return}
  const ic=e.target.closest("[data-bc-icon]");if(ic&&bc.ed){bc.ed.icon=ic.dataset.bcIcon;bcDrawLook();return}
  const s=e.target.closest("[data-bc-sure]");if(s){bc.sureKey=s.dataset.bcSure;bcDraw();const f=$("bt-card").querySelector(".sure");if(f)f.focus();return}
  const ed=e.target.closest("[data-bc-edit]");if(ed){bc.editN=Number(ed.dataset.bcEdit);bc.sureKey="";bcDraw();const ta=$("bc-rule-ed");if(ta){ta.focus();ta.setSelectionRange(ta.value.length,ta.value.length)}return}
  const mk=e.target.closest("[data-bcm]");if(mk){const act=mk.dataset.bcm,n=Number(mk.dataset.n);bcMemoDo(act,n,act==="rule_set"?($("bc-rule-ed")||{}).value||"":"");return}
  const k=e.target.closest("[data-bc]");if(!k)return;
  const act=k.dataset.bc;
  if(act==="role_edit"){bc.roleEdit=true;bcDraw();const ta=$("bc-role-in");if(ta){ta.focus();ta.setSelectionRange(ta.value.length,ta.value.length)}}
  else if(act==="role_cancel"){bc.roleEdit=false;bcDraw()}
  else if(act==="role_save"){
    if(bc.busy)return;
    const who=bc,role=($("bc-role-in")||{}).value||"";who.busy=true;bcShowErr("");
    const body={id:b.id,was:b.name,name:b.name,group:b.group,icon:b.icon,avatar:b.avatar||"",role:role.trim(),boss:!!b.boss};
    if(b.no_sleep_tip!==null)body.no_sleep_tip=!!b.no_sleep_tip;
    const{ok,data}=await postJson("/bots/save",body);who.busy=false;
    if(bc!==who)return;
    if(!ok){who.err=data.error||"职责没保存成，请重试";bcDraw();return}
    who.roleEdit=false;toast("职责已保存，下一句话起生效");poll();if(await bcReload())bcDraw();
  }
  else if(act==="rule_back"){bc.editN=0;bcDraw()}
  else if(act==="focus"){if(await arrange({op:"focus",id:b.id,name:b.name,on:!b.focus},b.focus?"已取消重点":"已设为重点")){if(await bcReload())bcDraw()}}
  else if(act==="wake"||act==="sleep"){ltSleep({dataset:{pid:b.pane}},act);setTimeout(async()=>{if(bc&&bc.id===b.id&&await bcReload())bcDraw()},900)}
  else if(act==="start"){bcShut();openGo(b,false)}
  else if(act==="swap"){bcShut();openGo(b,true)}
  else if(act==="edit_all"){bcStartEdit(b);bcDraw();const nm=$("bc-name");if(nm&&!nm.disabled)nm.focus()}
  else if(act==="edit_cancel"){bc.mode="view";bc.err="";bcDraw()}
  else if(act==="move"){
    const r=k.getBoundingClientRect();
    menu(k,r.left,r.bottom+4,[{note:"移到分组"}].concat(state.groups.map(g=>({
      label:g.name+(state.groups.some(o=>o!==g&&o.name===g.name)?"（"+(g.hub==="work"?"工作":"个人")+"）":""),
      on:g.id===b.group,off:g.id===b.group,
      run:async()=>{if(await arrange({op:"move",id:b.id,name:b.name,group:g.id},"已移到「"+g.name+"」")){if(bc&&bc.id===b.id&&await bcReload())bcDraw()}}
    }))));
  }
  else if(act==="del"){
    bcShut();
    if(!await towerAsk({title:"删除机器人「"+b.name+"」？",detail:b.pane?"它的窗口不会关，会回到下面的任务会话里；它的规矩和笔记不再用。":"它的规矩和笔记不再用，以前的聊天记录还在。"},[{label:"取消"},{label:"删除",value:true,tone:"danger"}]))return;
    const{ok,data}=await postJson("/bots/delete",{id:b.id,name:b.name});
    if(!ok){toast(data.error||"没删掉，请重试",true);return}
    toast("已删除");poll();
  }
});
$("bt-card-veil").addEventListener("submit",async e=>{
  if(e.target.closest("#bc-add-form")){
    e.preventDefault();const inp=$("bc-new-rule"),v=inp?inp.value.trim():"";
    if(v&&await bcMemoDo("rule_add",0,v)){const n=$("bc-new-rule");if(n)n.focus()}
    return;
  }
  if(!e.target.closest("#bc-edit-form"))return;
  e.preventDefault();
  if(!bc||!bc.bot||!bc.ed||bc.busy)return;
  const who=bc,b=who.bot,ed=who.ed;
  const lookPart=ed.look!=="img"?{avatar:ed.look}:ed.photo?{avatar_image:ed.photo}:{};
  const body={id:b.id,was:b.name,name:$("bc-name").value.trim(),group:$("bc-group").value,icon:ed.icon,...lookPart,
    role:$("bc-role-f").value.trim(),boss:$("bc-boss").checked};
  if($("bc-nosleep"))body.no_sleep_tip=$("bc-nosleep").checked;
  who.busy=true;bcShowErr("");const sv=$("bc-save");if(sv)sv.disabled=true;
  const{ok,data}=await postJson("/bots/save",body);
  who.busy=false;if(bc!==who)return;
  if(sv)sv.disabled=false;
  if(!ok){bcShowErr(data.error||"没保存成，请重试");return}
  who.mode="view";toast("已保存");poll();if(await bcReload())bcDraw();
});
window.addEventListener("keydown",e=>{if(!bcOpen()||e.isComposing||e.key!=="Escape")return;
  if(document.querySelector("dialog[open],#cfm:not([hidden])"))return;
  e.preventDefault();e.stopImmediatePropagation();
  if(ltM){ltClose();return}
  bcShut();
},true);
"""


def js():
    return (JS.replace("__IC__", json.dumps({k: icons.svg(k) for k in ("pencil", "trash-2")}))
              .replace("__LOOKS__", json.dumps(_LOOK_BTNS, ensure_ascii=False))
              .replace("__LONG__", str(memo.LONG)))
