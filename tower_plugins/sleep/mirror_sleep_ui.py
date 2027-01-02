"""会话页「休眠 / 唤醒」按钮与设置弹层（直接替代原「停放」主入口）。"""
import html

from tower_plugins.sleep.sleep_store import AUTO_HOURS

E = html.escape

CSS = """.slw{display:inline-flex;align-items:center;flex:none;min-width:0}
.slbtn{flex:none;width:34px;height:30px;padding:0;justify-content:center;border:0;background:none;color:var(--faint);cursor:pointer;display:inline-flex;align-items:center}
.slbtn:hover{background:none;color:var(--fg)}
.slbtn[data-sl-state=sleeping]{color:var(--done)}
.slbtn svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
@media (orientation:portrait),(max-width:820px){.slw{display:none}}
.sl-cfm{position:fixed;inset:0;z-index:62;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.42)}
.sl-cfm[hidden]{display:none}
.sl-box{width:min(440px,100%);max-height:calc(100dvh - 48px);overflow:auto;padding:18px 18px 16px;border:1px solid var(--line);border-radius:16px;background:var(--bg);color:var(--fg);box-shadow:0 12px 36px rgba(0,0,0,.22);box-sizing:border-box}
.sl-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
.sl-head h3{margin:0;font:600 var(--fz-t)/1.4 var(--sans)}
.sl-close{width:30px;height:30px;border:0;border-radius:8px;background:none;color:var(--mute);font-size:18px;cursor:pointer}
.sl-close:hover{background:var(--card);color:var(--fg)}
.sl-desc{margin:0 0 12px;font-size:var(--fz-s);color:var(--mute);line-height:1.55}
.sl-sec{padding:12px;border:1px solid var(--line);border-radius:12px;background:var(--card);margin-bottom:12px}
.sl-row{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;font-size:var(--fz-s)}
.sl-row:last-child{margin-bottom:0}
.sl-row input[type=number]{width:92px;height:32px;padding:0 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);font:inherit}
.sl-row input[type=checkbox]{width:16px;height:16px;margin:0;accent-color:var(--acc)}
.sl-row input[type=number],.sl-row select{flex:none;box-sizing:border-box}
.sl-row select{width:92px;height:32px;padding:0 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);font:inherit}
.sl-row select:disabled{opacity:.5}
.sl-hint{margin:0 0 12px}
.sl-tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.sl-tag{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border:1px solid var(--line);border-radius:999px;background:var(--bg);font-size:12px;color:var(--fg)}
.sl-tag button{border:0;background:none;color:var(--mute);cursor:pointer;padding:0;font-size:13px;line-height:1}
.sl-add{display:flex;gap:6px;margin-top:8px}
.sl-add input{flex:1;min-width:0;height:32px;padding:0 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);font-size:13px}
.sl-msg{min-height:18px;margin:2px 0 10px;font-size:var(--fz-s);color:var(--old);overflow-wrap:anywhere}
.sl-msg[data-ok="1"]{color:var(--run)}
.sl-acts{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap}
.sl-acts button,.sl-add button{min-height:34px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.sl-acts .sl-pri{border-color:var(--acc);background:var(--acc);color:var(--acc-fg);font-weight:600}
.sl-acts button:disabled{opacity:.5}
.sl-sug{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:4px var(--col) 6px;padding:7px 12px;border:1px solid var(--line);border-radius:12px;background:color-mix(in srgb,var(--card) 86%,transparent);color:var(--fg);font-size:var(--fz-s);box-sizing:border-box}
.sl-sug[hidden]{display:none}
.sl-sug-info{display:inline-flex;flex-wrap:wrap;align-items:center;gap:4px 7px;min-width:0;color:var(--mute)}
.sl-sug-info svg{flex:none;width:15px;height:15px;fill:none;stroke:var(--you);stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.sl-sug-tx{overflow-wrap:anywhere}
.sl-sug-err{display:block;width:100%;margin-top:2px;color:var(--old);font-size:12px;line-height:1.4}
.sl-sug-err:empty{display:none}
.sl-sug-acts{display:inline-flex;align-items:center;gap:6px;flex:none}
.sl-sug-acts button{height:30px;padding:0 11px;border:1px solid var(--line);border-radius:8px;background:transparent;color:var(--mute);font:inherit;font-size:12.5px;font-weight:500;cursor:pointer;white-space:nowrap;transition:background .15s,border-color .15s,color .15s,opacity .15s}
.sl-sug-acts button:hover:not(:disabled){background:var(--sel);color:var(--fg)}
.sl-sug-acts .sl-pri{border-color:color-mix(in srgb,var(--acc) 55%,var(--line));background:color-mix(in srgb,var(--acc) 12%,var(--card));color:var(--acc);font-weight:600}
.sl-sug-acts .sl-pri:hover:not(:disabled){border-color:var(--acc);background:var(--acc);color:var(--acc-fg)}
.sl-sug-acts button:disabled{opacity:.55;cursor:default}
@media (max-width:820px){.sl-row{min-height:40px}.sl-row select,.sl-row input[type=number]{height:40px}.sl-add input{height:42px}.sl-acts button,.sl-add button{min-height:42px}.sl-sug{flex-wrap:wrap;padding:9px 12px;gap:8px}.sl-sug-acts{width:100%;justify-content:flex-end}.sl-sug-acts button{height:40px;min-height:40px;padding:0 16px;font-size:13.5px}}"""

_MOON = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>'
_SUN = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>'

JS = r"""<script>(function(){var g=typeof window!=="undefined"?window:globalThis;if(g.__tnSleep)return;g.__tnSleep=1;
function slTok(){var s=document.getElementById("say"),side=document.querySelector(".side"),b=document.body;
return (s&&s.dataset&&s.dataset.tok)||(side&&side.dataset&&side.dataset.tok)||(b&&b.dataset&&b.dataset.csrf)||""}
function slBox(){return document.getElementById("sl-confirm")}
function slBtn(){return document.getElementById("sleepbtn")}
function slSug(){return document.getElementById("sl-suggest")}
function slSugErr(t,bar){var el=bar||slSug(),e=el&&el.querySelector("[data-sl-sug-err]");if(e)e.textContent=t||""}
function slJson(r,fallback){return r.text().then(function(raw){var d=null;try{d=raw?JSON.parse(raw):null}catch(e){}
if(!r.ok||(d&&d.ok===false)){if(r.status===403&&(!d||(!d.message&&!d.error)))throw new Error("页面凭证已更新，请刷新后重试");
throw new Error((d&&(d.message||d.error))||(raw&&raw.length<120?raw:fallback)||fallback||("请求失败（"+r.status+"）"))}
return d||{ok:true}})}
function slMsg(t,ok){var e=slBox()&&slBox().querySelector("[data-sl-msg]");if(!e)return;e.textContent=t||"";e.setAttribute("data-ok",ok?"1":"0")}
var slCfg={enabled:true,idle_minutes:60,blacklist:[]},slDismissUntil={};
function slDrawTags(){var w=slBox()&&slBox().querySelector("[data-sl-tags]");if(!w)return;w.textContent="";
(slCfg.blacklist||[]).forEach(function(item){var s=document.createElement("span");s.className="sl-tag";s.textContent=item;
var x=document.createElement("button");x.type="button";x.textContent="×";x.title="移出不休眠名单";
x.onclick=function(){slSaveCfg({blacklist:(slCfg.blacklist||[]).filter(function(v){return v!==item})})};s.appendChild(x);w.appendChild(s)})}
function slFillCfg(c){if(!c)return;slCfg=c;var b=slBox();if(!b)return;
var en=b.querySelector("[data-sl-enabled]");if(en)en.checked=!!c.enabled;
var au=b.querySelector("[data-sl-auto]"),ah=b.querySelector("[data-sl-hours]");if(au)au.checked=!!c.auto_enabled;if(ah){ah.value=String(c.auto_hours||2);ah.disabled=!c.auto_enabled}
var mn=b.querySelector("[data-sl-mins]");if(mn)mn.value=String(c.idle_minutes||60);
slDrawTags()}
function slLoadCfg(){return fetch("/sleep/config",{credentials:"same-origin",cache:"no-store"})
.then(function(r){return r.json()}).then(slFillCfg).catch(function(){})}
function slSaveCfg(patch){return fetch("/sleep/config",{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":slTok()},body:JSON.stringify(patch)})
.then(function(r){return slJson(r,"保存失败")})
.then(function(d){if(d.config)slFillCfg(d.config);slMsg("休眠设置已保存",true)})
.catch(function(e){slMsg(e.message||"保存失败",false)})}
function slShow(){var b=slBox();if(!b)return;slMsg("");b.hidden=false;slLoadCfg()}
function slHide(){var b=slBox();if(b)b.hidden=true}
function slAct(kind){var btn=slBtn(),pane=btn&&btn.getAttribute("data-sl-pane");if(!pane)return;
var b=slBox();if(b)b.querySelectorAll("button").forEach(function(x){x.disabled=true});
slMsg(kind==="wake"?"正在唤醒会话…":"正在休眠会话…",true);
fetch("/s/"+encodeURIComponent(pane)+"/"+kind,{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":slTok()},body:"{}"})
.then(function(r){return slJson(r,"操作失败")})
.then(function(d){slMsg(d.message||"已完成",true);setTimeout(function(){slHide();location.reload()},450)})
.catch(function(e){slMsg(e.message||"操作失败",false)})
.finally(function(){if(b)b.querySelectorAll("button").forEach(function(x){x.disabled=false})})}
document.addEventListener("click",function(e){var t=e.target;
if(t&&t.closest&&t.closest("#sleepbtn,[data-sl-more]")){e.preventDefault();slShow();return}
if(t&&t.closest&&t.closest("#sl-confirm .sl-close")){slHide();return}
if(t&&t.closest&&t.closest("#sl-confirm [data-sl-do]")){var act=t.closest("[data-sl-do]").getAttribute("data-sl-do");slAct(act);return}
if(t&&t.closest&&t.closest("#sl-confirm [data-sl-add-btn]")){var inp=slBox().querySelector("[data-sl-add-inp]");
var v=(inp&&inp.value||"").trim();if(!v)return;var bl=(slCfg.blacklist||[]).slice();if(bl.indexOf(v)<0)bl.push(v);
inp.value="";slSaveCfg({blacklist:bl});return}
if(t&&t.closest&&t.closest("#sl-confirm [data-sl-exempt]")){var btn=slBtn(),pane=btn&&btn.getAttribute("data-sl-pane"),name=btn&&btn.getAttribute("data-sl-name");
if(!pane)return;fetch("/s/"+encodeURIComponent(pane)+"/sleep-exempt",{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":slTok()},body:JSON.stringify({target:name||pane})})
.then(function(r){return slJson(r,"切换失败")}).then(function(d){if(d.config)slFillCfg(d.config);slMsg(d.exempt?"已加入不休眠名单":"已移出不休眠名单",true)}).catch(function(err){slMsg(err.message||"切换失败",false)});return}
var hitSleep=t&&t.closest&&t.closest(".sl-sug [data-sl-sug-sleep]");
if(hitSleep){var bar=hitSleep.closest(".sl-sug"),pane=bar&&bar.getAttribute("data-sl-pane");if(!pane)return;
var btns=bar.querySelectorAll("button"),pri=bar.querySelector("[data-sl-sug-sleep]");
btns.forEach(function(x){x.disabled=true});if(pri)pri.textContent="休眠中…";slSugErr("",bar);
fetch("/s/"+encodeURIComponent(pane)+"/sleep",{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":slTok()},body:"{}"})
.then(function(r){return slJson(r,"休眠失败")})
.then(function(){bar.hidden=true;if(typeof g.__tnPoll==="function")g.__tnPoll();else setTimeout(function(){location.reload()},350)})
.catch(function(err){slSugErr(err.message||"休眠失败",bar);if(pri)pri.textContent="休眠";btns.forEach(function(x){x.disabled=false})});return}
var hitDismiss=t&&t.closest&&t.closest(".sl-sug [data-sl-sug-dismiss]");
if(hitDismiss){var bar2=hitDismiss.closest(".sl-sug"),pane2=bar2&&bar2.getAttribute("data-sl-pane");if(!pane2)return;
var btns2=bar2.querySelectorAll("button");btns2.forEach(function(x){x.disabled=true});slSugErr("",bar2);
slDismissUntil[pane2]=Date.now()+8000;
fetch("/s/"+encodeURIComponent(pane2)+"/sleep-dismiss",{method:"POST",credentials:"same-origin",cache:"no-store",
headers:{"Content-Type":"application/json","X-Board-Token":slTok()},body:"{}"})
.then(function(r){return slJson(r,"操作失败")})
.then(function(){bar2.hidden=true;if(typeof g.__tnPoll==="function")g.__tnPoll()})
.catch(function(err){delete slDismissUntil[pane2];slSugErr(err.message||"操作失败",bar2)})
.finally(function(){btns2.forEach(function(x){x.disabled=false})});return}
if(t===slBox())slHide()});
document.addEventListener("change",function(e){var t=e.target;if(!t||!slBox()||!slBox().contains(t))return;
if(t.matches("[data-sl-enabled]"))slSaveCfg({enabled:!!t.checked});
if(t.matches("[data-sl-auto]"))slSaveCfg({auto_enabled:!!t.checked});
if(t.matches("[data-sl-hours]"))slSaveCfg({auto_hours:Number(t.value)});
if(t.matches("[data-sl-mins]"))slSaveCfg({idle_minutes:Number(t.value)||60})});
document.addEventListener("keydown",function(e){if(e.key==="Escape"&&slBox()&&!slBox().hidden){slHide();e.preventDefault()}});
document.addEventListener("submit",function(e){var fm=e.target;if(!fm||fm.id!=="say")return;
var main=document.getElementById("main"),pid=main&&main.dataset&&main.dataset.pid;
if(!pid)return;slDismissUntil[pid]=Date.now()+8000;
document.querySelectorAll(".sl-sug").forEach(function(bar){if(bar.getAttribute("data-sl-pane")===pid)bar.hidden=true})},true);
g.__tnSleepSync=function(s){if(!s)return;var b=slBtn();
if(b&&b.getAttribute("data-sl-pane")===s.pane){var st=s.sleeping?"sleeping":"awake";b.setAttribute("data-sl-state",st);var lb=s.sleeping?"唤醒会话":"休眠会话";
b.title=lb;b.setAttribute("aria-label",lb);var act=slBox()&&slBox().querySelector("[data-sl-do]");
if(act){act.setAttribute("data-sl-do",s.sleeping?"wake":"sleep");act.textContent=s.sleeping?"立即唤醒":"立即休眠"}}
document.querySelectorAll(".sl-sug").forEach(function(bar){if(bar.getAttribute("data-sl-pane")!==s.pane)return;
if(slDismissUntil[s.pane]&&Date.now()<slDismissUntil[s.pane]){if(!s.suggested)delete slDismissUntil[s.pane];bar.hidden=true;return}
var show=!!(s.suggested&&!s.sleeping);bar.hidden=!show;
function slDur(m){m=Math.max(1,Math.floor(Number(m)||60));if(m<60)return m+" 分钟";if(m<1440){var h=Math.floor(m/60),r=m%60;return r?h+" 小时 "+r+" 分":h+" 小时"}var d=Math.floor(m/1440),h2=Math.floor((m%1440)/60);return h2?d+" 天 "+h2+" 小时":d+" 天"}
var tx=bar.querySelector("[data-sl-sug-tx]");if(tx&&show){var m=s.idle_minutes_actual||s.idle_minutes||60;tx.textContent="已闲置 "+slDur(m)+"，建议休眠释放内存"}})}})()</script>"""


def button(pane, info=None):
    info = info if isinstance(info, dict) else {}
    sleeping = bool(info.get("sleeping"))
    name = info.get("name") or pane
    state = "sleeping" if sleeping else "awake"
    label = "唤醒会话" if sleeping else "休眠会话"
    ic = _SUN if sleeping else _MOON
    return (f'<span class="slw" data-sl-state="{state}">'
            f'<button type="button" class="slbtn" id="sleepbtn" data-sl-pane="{E(pane)}" '
            f'data-sl-name="{E(name)}" data-sl-state="{state}" title="{label}" aria-label="{label}">{ic}</button></span>')


def menu_item(pane, info=None):
    sleeping = bool((info or {}).get("sleeping"))
    label = "唤醒会话" if sleeping else "休眠会话"
    return f'<button type="button" class="mi" data-sl-more="{E(pane)}">{label}</button>'


def format_idle(mins):
    """将闲置分钟数格式化为易读中文时长（如 45 分钟 / 4 小时 18 分 / 1 天 2 小时）。"""
    m = max(1, int(mins or 60))
    if m < 60:
        return f"{m} 分钟"
    if m < 1440:
        h, r = divmod(m, 60)
        return f"{h} 小时 {r} 分" if r else f"{h} 小时"
    d, rem = divmod(m, 1440)
    h = rem // 60
    return f"{d} 天 {h} 小时" if h else f"{d} 天"


def suggest_bar(pane, info=None):
    """对话区底部「建议休眠」提示条：仅闲置达标且未休眠时显示，点了才睡。"""
    info = info if isinstance(info, dict) else {}
    show = bool(info.get("suggested") and not info.get("sleeping"))
    mins = int(info.get("idle_minutes_actual") or info.get("idle_minutes") or 60)
    hid = "" if show else " hidden"
    return (
        f'<div id="sl-suggest" class="sl-sug" data-sl-pane="{E(pane)}" role="region" aria-label="建议休眠"{hid}>'
        f'<div class="sl-sug-info">{_MOON}<span class="sl-sug-tx" data-sl-sug-tx>已闲置 {format_idle(mins)}，建议休眠释放内存</span>'
        '<span class="sl-sug-err" data-sl-sug-err role="alert"></span></div>'
        '<div class="sl-sug-acts">'
        '<button type="button" data-sl-sug-dismiss>暂不</button>'
        '<button type="button" class="sl-pri" data-sl-sug-sleep>休眠</button>'
        '</div></div>'
    )


def dialog(info=None):
    info = info if isinstance(info, dict) else {}
    sleeping = bool(info.get("sleeping"))
    exempt = bool(info.get("exempt"))
    act = "wake" if sleeping else "sleep"
    act_label = "立即唤醒" if sleeping else "立即休眠"
    desc = ("当前会话已休眠，窗口、编号和记录都在；点「立即唤醒」或直接发消息即可恢复。"
            if sleeping else "休眠会优雅退出助手进程释放内存，保留窗口、编号、置顶和聊天记录，发消息即自动唤醒。")
    return (
        '<div id="sl-confirm" class="sl-cfm" hidden role="dialog" aria-modal="true" aria-label="会话休眠">'
        '<div class="sl-box">'
        '<div class="sl-head"><h3>会话休眠与唤醒</h3><button type="button" class="sl-close" aria-label="关闭">×</button></div>'
        f'<p class="sl-desc">{E(desc)}</p>'
        '<div class="sl-sec">'
        '<div class="sl-row"><span>开启闲置休眠建议</span><input type="checkbox" data-sl-enabled checked></div>'
        '<div class="sl-row"><span>闲置多久提示（分钟）</span><input type="number" min="5" max="1440" value="60" data-sl-mins></div>'
        '<label class="sl-row"><span>闲置后自动休眠</span><input type="checkbox" data-sl-auto></label>'
        '<label class="sl-row"><span>闲置多久自动休眠</span><select data-sl-hours disabled>'
        f'{"".join(f"<option value={h}>{h} 小时</option>" for h in AUTO_HOURS)}</select></label>'
        '<p class="sl-desc sl-hint">在跑、等你回答、有后台或定时任务、输入框有字的都不会睡；来消息自动叫醒</p>'
        '<div class="sl-row" style="margin-bottom:4px"><span>不休眠名单（常驻会话免睡）</span></div>'
        '<div class="sl-tags" data-sl-tags></div>'
        '<div class="sl-add"><input type="text" placeholder="输入会话名或窗格号加入不休眠" data-sl-add-inp>'
        '<button type="button" data-sl-add-btn>添加</button></div>'
        '</div>'
        '<div class="sl-msg" data-sl-msg></div>'
        '<div class="sl-acts">'
        f'<button type="button" data-sl-exempt>{"移出不休眠名单" if exempt else "本会话免休眠"}</button>'
        f'<button type="button" class="sl-pri" data-sl-do="{act}">{act_label}</button>'
        '</div></div></div>'
    )
