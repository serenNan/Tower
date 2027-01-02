"""mirror_ui_todopanel.py — 对话流末尾（#chat 里最后一块）那一张卡：上面是最新一轮的「在等你」，
中间一条细分隔线，下面是任务清单（进行中细线转圈、未开始虚线圆、已完成实心勾变灰）。
清单默认收成「待办 3/6」一行 + 在做的几行（最多 3 行），点标题行才展开整份。
只一张，原地刷新；清单数据来自 feed 的 d.plan。「在等你」不重做：把最新一条回复里那张橙卡原地搬进来，
里面的同意/不同意/回复… /收起 还是 mirror_ui_awbtn 那套逻辑；更早轮次的卡留在原处不动。
会话不在跑就换成暗色实线空心圆、字也不加粗，prefers-reduced-motion 下换成强调色实线圆表示「在跑但不动」。
卡片下面不再挂动作行：在跑的动作在输入框上方 #act，收尾的「用时 · 完成时间」每条回复下面已有，这里不再重复；
d.plan 里的 dur/tokens/since 后端照旧给着，前端不渲染。清单没变就不碰 DOM。"""
import html
import json

RK = {"pi": "π", "claude": "✻", "codex": "⌬", "agy": "◇"}  # 运行时图标；codex 跟左栏一样用面具图标，这里给字

CSS = """/* 卡片永远排在对话流最后（.chat 是 flex 列，order 直接定顺序、不影响回底部判断），跟对话中栏同宽 */
.chat>.tpw{order:99;flex:none;align-self:stretch;display:flex;flex-direction:column}
/* 底部浮着「↓ 最新」和上一问/下一问那组胶囊：窄屏它们压在对话区底部，给卡片留出这条带，别被盖住；
   宽屏换成左侧刻度条、胶囊不显示，就不留（否则卡片和 #act 之间空出一大块）。 */
.chat:has(>.tpw:not([hidden])){padding-bottom:52px}
.cw.lw>.chat:has(>.tpw:not([hidden])){padding-bottom:14px}
/* 审批面板占住底部时胶囊和「↓ 最新」都被藏掉，同样不留那条带 */
.main.appr-on.appr-on .chat:has(>.tpw:not([hidden])){padding-bottom:14px}
.tpw[hidden]{display:none}
/* 字号走变量：默认 16px（正文大小）；宽度也留一个，预览页 ?tune=1 的调宽工具只改这两个值 */
.tpw{--tp-w:100%;--tp-fs:16px}
.tp{padding:12px 16px;border:1px solid color-mix(in srgb,var(--line) 60%,transparent);border-radius:12px;background:var(--card)}
.tp[hidden]{display:none}
/* 只有在等你、没有清单：整张卡就是原来那张橙卡，.tp 不画框，别套两层 */
.tp.tpa-only{padding:0;border:0;background:none}
.tp #tpa[hidden],.tp #tpl[hidden],.tp #tps[hidden]{display:none}
/* 在等你和清单同时出现：压平橙卡外框，只留橙色左边线和标题色，卡里不再套一个小卡 */
.tp.both #tpa>.aw{padding:2px 0 2px 10px;border:0;border-left:3px solid var(--you);border-radius:0;background:none}
/* 两节之间一条细分隔线（清单默认收成一行摘要，隔线挂在那一行上，展开也连在一起） */
.tp.both #tps{padding-top:10px;margin-top:10px;border-top:1px solid color-mix(in srgb,var(--line) 60%,transparent)}
/* 清单默认收成一行：「待办 3/6 · 正在：改样式」，点整行展开、再点收起，行尾一个小箭头 */
.tp #tps{display:flex;align-items:center;gap:8px;width:100%;min-height:26px;padding:0;border:0;background:none;color:var(--fg);font:inherit;font-size:var(--tp-fs);line-height:26px;text-align:left;cursor:pointer;overflow-wrap:anywhere}
.tp #tps .ar{margin-left:auto;flex:none;color:var(--faint);font-size:12px;transition:transform .15s}
.tp #tps.open .ar{transform:rotate(90deg)}
.tp #tps:focus-visible{outline:2px solid var(--you);outline-offset:2px;border-radius:6px}
@media (prefers-reduced-motion:reduce){.tp #tps .ar{transition:none}}
/* 在等你默认只露前 2 件，其余折成一行「还有 N 件 ›」；按钮/全部按建议/⌘↵ 仍对藏起来的那几件生效（只挡显示，不动 DOM） */
.tpa .aw.tpawfold:not(.tpawopen) .tpaw-hide{display:none!important}
.tpa .tpaw-more{flex-basis:100%;border:0;background:none;color:var(--you);font:inherit;font-size:13px;font-weight:650;padding:2px 0;text-align:left;cursor:pointer;border-radius:6px}
.tpa .tpaw-more:focus-visible{outline:2px solid var(--you);outline-offset:2px}
@media(pointer:coarse){.tpaw-more{position:relative}.tpaw-more:after{content:"";position:absolute;inset:-8px 0}}
/* 每项最右边的「谁在做」小标签：运行时图标 + owner 名。在跑=圈转+正常色，空闲/做完=小点+变灰，
   找不到这个 owner 只剩灰字。窄屏也留名字，长名字省略成「todo-ca…」（title 里仍写着 pane · 状态）。 */
.tp .ri .ow{margin-left:auto;flex:none;display:inline-flex;align-items:center;gap:5px;padding-left:8px;font-size:11.5px;line-height:1.6;color:var(--mute);white-space:nowrap;overflow:hidden;max-width:40%}
.tp .ri .ow .rk{flex:none;font-size:12px;line-height:1;color:inherit}
.tp .ri .ow i{flex:none;width:9px;height:9px;border-radius:50%;border:1.5px solid var(--faint);box-sizing:border-box}
.tp .ri .ow.run i{border-color:var(--you);border-right-color:transparent;animation:tp-spin .9s linear infinite}
.tp .ri .ow.idle i,.tp .ri .ow.none i{animation:none;border:0;width:6px;height:6px;background:var(--faint)}
.tp .ri .ow.none{color:var(--faint)}
.tp .ri .ow .on{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:14em}
/* 窄屏位置紧：名字只留 8 个字宽，超了省略，不缩成只剩图标 */
@media (max-width:820px){.tp .ri .ow .on{max-width:8ch}}
/* 带 owner 的项：那个圈只看它自己的子会话在不在跑，主会话停不停都不影响 */
.tp .ri.ow-run.in_progress .mk{border-color:var(--you);border-right-color:transparent;animation:tp-spin .9s linear infinite}
.tp .ri.ow-idle.in_progress .mk,.tp .ri.ow-none.in_progress .mk{animation:none;border-color:var(--mute);transform:none}
@media (prefers-reduced-motion:reduce){.tp .ri .ow.run i{animation:none;border-color:var(--acc);border-right-color:var(--acc)}}
/* 收起时标题行下面直接列在做的项（带标签），最多 3 行，多的折成一句 */
.tp #tpb{display:flex;flex-direction:column}
.tp #tpb[hidden],.tp #tpb .tpbm[hidden]{display:none}
.tp #tpb .tpbm{min-height:20px;font-size:13px;line-height:20px;color:var(--faint)}
/* 清单下面的「现状」「建议下一步」两行（后台 DeepSeek 写的）：文字跟清单一致，标签用两个现成主题色区分，无动画；
   没有清单、只在等你 + 现状时，用一条细线跟上面的橙卡隔开 */
.tp #tpn{display:flex;flex-direction:column}
.tp #tpn[hidden]{display:none}
.tp #tps:not([hidden])~#tpn,.tp #tpl:not([hidden])~#tpn{margin-top:6px}
.tp.both.nolist #tpn{padding-top:10px;margin-top:10px;border-top:1px solid color-mix(in srgb,var(--line) 60%,transparent)}
.tp .tpn-row{display:flex;align-items:flex-start;gap:10px;min-height:26px;font-size:var(--tp-fs);line-height:26px;color:var(--fg);overflow-wrap:anywhere}
.tp .tpn-row .tpn-k{flex:none;min-width:3.6em;font-size:13px;font-weight:650}
.tp .tpn-row.tpn-s .tpn-k{color:var(--acc)}
.tp .tpn-row.tpn-n .tpn-k{color:var(--you)}
/* 照 Claude 桌面端那种紧凑清单：细边框、淡圆角、无标题，行高 26px、行间不加任何间距 */
.tp .ri{display:flex;align-items:flex-start;gap:10px;min-height:26px;font-size:var(--tp-fs);line-height:26px;color:var(--fg);overflow-wrap:anywhere}
.tp .ri .mk{flex:none;width:14px;height:14px;margin-top:6px;border-radius:50%;border:1px solid var(--faint);box-sizing:border-box;position:relative}
.tp .ri.pending .mk{border-style:dashed;opacity:.6}
.tp .ri.completed{color:var(--faint)}
.tp .ri.completed .mk{border:0;background:var(--faint)}
.tp .ri.completed .mk::after{content:"";position:absolute;left:4px;top:2px;width:3px;height:6px;border:solid var(--card);border-width:0 1.5px 1.5px 0;transform:rotate(45deg)}
/* 进行中就是细线转圈，文字不加粗、颜色与其他项一样 */
.tp .ri.in_progress .mk{border-color:var(--you);border-right-color:transparent;animation:tp-spin .9s linear infinite}
/* 会话不在跑：别停在半个圈上，换成暗色实线空心圆 */
.tp.pause .ri.in_progress:not(.ow-run) .mk{animation:none;border-color:var(--mute);transform:none}
@keyframes tp-spin{to{transform:rotate(360deg)}}
/* 不想要动效时也不留半个圈：用强调色的实线圆表示进行中 */
@media (prefers-reduced-motion:reduce){.tp .ri.in_progress .mk{animation:none;border-color:var(--acc);transform:none}}
"""


def owner_state(item, people=None):
    """这项的 owner 状态：run 在跑 / idle 空闲或做完 / none 找不到这个人；没有 owner 返回空串。"""
    owner = str(item.get("owner") or "")
    if not owner:
        return ""
    p = (people or {}).get(owner) or {}
    return "run" if p.get("run") else "idle" if p else "none"


def row(item, people=None):
    """一行：进行中优先显示 activeForm（ds 面板没有 activeForm，自然显示 content 全文），全部转义。首屏先服务端铺一份（无脚本也能看），挂载后由 tpHtml 接管。
    带 owner 的项最右边再挂一个小标签（运行时图标 + 名字）；找不到这个人就只剩灰名字。
    带 owner 的项转不转圈只看那个子会话（ow-run/ow-idle/ow-none），跟主会话在不在跑无关。"""
    status = html.escape(str(item.get("status") or "pending"))
    text = (item.get("activeForm") if status == "in_progress" else "") or item.get("text") or ""
    st = owner_state(item, people)
    return (f'<div class="ri {status}{"" if not st else " ow-" + st}"><span class="mk"></span>'
            f'<span class="tx">{html.escape(str(text))}</span>{label(item, people, st)}</div>')


def label(item, people=None, state=""):
    """owner 小标签：图标 + 名字；在跑=圈转、空闲/做完/找不到=灰点。窄屏也留名字（超 8 字省略），title 里写全。"""
    owner = str(item.get("owner") or "")
    if not owner:
        return ""
    p = (people or {}).get(owner) or {}
    state = state or owner_state(item, people)
    rk = RK.get(str(p.get("agent") or ""), "◆")
    title = f'{p.get("pane") or "?"} · {"在跑" if state == "run" else "空闲" if state == "idle" else "找不到这个子会话"}'
    return (f'<span class="ow {state}" title="{html.escape(title, quote=True)}">'
            f'<i></i><span class="rk" aria-hidden="true">{html.escape(rk)}</span>'
            f'<span class="on">{html.escape(owner)}</span></span>')


def items_of(plan):
    """plan -> 清单条目列表；没有清单时空列表。"""
    todo = (plan or {}).get("todo") or {}
    items = todo.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def summary(plan):
    """`待办 3/6` 这一截（收起时的标题行）。没有清单给空串。"""
    todo = (plan or {}).get("todo") or {}
    if not (todo.get("items") or []):
        return ""
    return f'待办 {todo.get("done") or 0}/{todo.get("total") or 0}'


def notes(plan):
    """清单下面的两行「现状」「建议下一步」（有才显示）；全部转义。首屏先服务端铺一份，挂载后由 tpPaint 接管。"""
    todo = (plan or {}).get("todo") or {}
    return "".join(f'<div class="tpn-row {cls}"><span class="tpn-k">{label}</span><span class="tpn-x">{html.escape(str(todo[key]))}</span></div>'
                   for key, label, cls in (("status", "现状", "tpn-s"), ("next", "下一步", "tpn-n")) if todo.get(key))


def box(plan, people=None, awdone=None):
    """容器 + 首屏数据（data-d）；挂载后跟着长轮询的 d.plan 原地刷新。
    #tpa 是「在等你」那节（运行时把最新一轮的橙卡搬进来），#tps 是收起时那一行，
    #tpb 是收起时「在做的几行」（最多 3 行，多的折一句），#tpl 是展开后的整份清单。"""
    people = people or (plan or {}).get("owners") or {}
    items = items_of(plan)
    rows = "".join(row(i, people) for i in items)
    doing_rows = [i for i in items if i.get("status") == "in_progress"]
    brief = "".join(row(i, people) for i in doing_rows[:3])
    if len(doing_rows) > 3:
        brief += f'<div class="tpbm">还有 {len(doing_rows) - 3} 个在做</div>'
    head = summary(plan)
    data = html.escape(json.dumps(plan or None, ensure_ascii=False), quote=True)
    ticked = "" if awdone is None else f' data-awd="{" ".join(awdone)}"'  # 「在等你」里已划掉的键；访客没有这个属性，也就没有「完成」「解释」
    return (f'<div class="tpw" id="tpw" data-d="{data}"{ticked} hidden><div class="tp" id="tp">'
            f'<div class="tpa" id="tpa" hidden></div>'
            f'<button class="tps" id="tps" type="button"{"" if head else " hidden"}>'
            f'<span class="tx">{html.escape(head)}</span><span class="ar">›</span></button>'
            f'<div class="tpb" id="tpb"{r"" if brief else " hidden"}>{brief}</div>'
            f'<div class="tpl" id="tpl" hidden>{rows}</div>'
            f'<div class="tpn" id="tpn" hidden></div></div></div>')


JS = r"""
// 任务清单卡片（上面并着最新一轮的「在等你」）：d.plan = {todo:{items:[{status,text,activeForm}],done,total,cur},act,dur,since}
// 清单默认收成「待办 3/6」一行 + 在做的几行，点整行展开、再点收起；展开状态按会话记在 sessionStorage，重画不丢。
// 只渲染清单；「在等你」那节是对话流里那张橙卡搬进来的，卡片不自己拼它的内容。
// 清单没变就不重写 DOM；会话停着（没有活动）就把进行中的圆换成实线圆，别停在半个圈上（带 owner 的项只看那个子会话）。
var TP=null,TPH="",TPK="",TPN="",TPO=false,TPW=false;
var RKI={pi:"π",claude:"✻",codex:"⌬",agy:"◇"};
function tpEsc(s){return String(s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
// 清单条目最右边的「谁在做」：按 owner 到 d.plan.owners 里找那个人（服务端用 herdr agent list 填的）。
// 在跑=圈转+正常色，空闲/做完=小点+变灰，找不到只剩灰名字；不带 owner 的项什么都不加。
// 带 owner 的行挂 ow-run/ow-idle/ow-none：这一项转不转圈只看那个子会话，跟主会话在不在跑无关。
function tpOwn(i){var n=String(i&&i.owner||"");if(!n)return null
var p=(TP&&TP.owners||{})[n]||{},st=p.run?"run":(p.pane?"idle":"none")
return {name:n,rk:RKI[p.agent]||"◆",state:st,
  title:(p.pane||"未找到")+(st==="run"?" · 在跑":st==="idle"?" · 空闲":" · 找不到这个子会话")}}
function tpLab(i){var o=tpOwn(i);if(!o)return ""
return '<span class="ow '+o.state+'" title="'+tpEsc(o.title)+'"><i></i><span class="rk" aria-hidden="true">'+tpEsc(o.rk)+
'</span><span class="on">'+tpEsc(o.name)+"</span></span>"}
function tpDoing(t){return ((t&&t.items)||[]).filter(function(i){return i.status==="in_progress"})}
// 收起行的文案就是「待办 3/6」（在做的几项单独列在下面那几行）
function tpSum(t){if(!(t&&t.items&&t.items.length))return ""
return "待办 "+(t.done||0)+"/"+(t.total||t.items.length)}
// 一行清单：状态 + 文字 + owner 标签；带 owner 的再挂 ow-<状态>，CSS 据此决定这一项转不转圈
function tpRow(i,s){var o=tpOwn(i)
return '<div class="ri '+tpEsc(s)+(o?" ow-"+o.state:"")+'"><span class="mk"></span><span class="tx">'+tpEsc(s==="in_progress"&&i.activeForm?i.activeForm:i.text)+"</span>"+tpLab(i)+"</div>"}
function tpHtml(t){return t.items.map(function(i){return tpRow(i,i.status)}).join("")}
// 清单下面的「现状」「建议下一步」两行（有才画）；文字全部转义
function tpNotes(t){var o="";if(t&&t.status)o+='<div class="tpn-row tpn-s"><span class="tpn-k">现状</span><span class="tpn-x">'+tpEsc(t.status)+"</span></div>"
if(t&&t.next)o+='<div class="tpn-row tpn-n"><span class="tpn-k">下一步</span><span class="tpn-x">'+tpEsc(t.next)+"</span></div>"
return o}
// 收起时标题行下面只列在做的，最多 3 行，多的折一句；一条在做的都没有就只剩标题行。
function tpBrief(t){var d=tpDoing(t),out=d.slice(0,3).map(function(i){return tpRow(i,"in_progress")}).join("")
return d.length>3?out+'<div class="tpbm">还有 '+(d.length-3)+" 个在做</div>":out}
function tpRun(){return !!(TP&&TP.act)}
// 展开状态按会话记（sessionStorage，存不了就当本次页面内有效）：清单 / 在等你 各一个键
function tpKey(n){return P?"tn-tp-"+n+"-"+P:""}
function tpPref(n){var k=tpKey(n);if(!k)return false;try{return sessionStorage.getItem(k)==="1"}catch(e){return false}}
function tpSave(n,v){var k=tpKey(n);if(!k)return;try{sessionStorage.setItem(k,v?"1":"0")}catch(e){}}
function tpBub(x){while(x&&x!==c){if(x.classList&&x.classList.contains("b"))return x;x=x.parentNode}return null}
// 在等你：把最新一条回复里那张橙卡搬进卡片顶部；更早轮次的留在原处。
// 稳态不动 DOM；最新一轮换了（新回复）就把旧卡还回原位，原气泡已被替换过（节点断开）的直接丢掉。
function tpAw(){var a=$("tpa");if(!a)return
var bs=typeof awBubbles==="function"?awBubbles():[],b=bs.length?bs[bs.length-1]:null
Array.from(a.children).forEach(function(card){var home=card.tpHome
if(home&&home.isConnected&&tpBub(home)===b)return
if(home&&home.isConnected){var nx=card.tpNext;if(nx&&nx.parentNode===home)home.insertBefore(card,nx);else home.appendChild(card)}
else card.remove()})
if(b)Array.from(b.querySelectorAll(".aw")).forEach(function(card){if(card.parentNode===a)return
card.tpHome=card.parentNode;card.tpNext=card.nextSibling;a.appendChild(card)})}
// 在等你默认只露前 2 件：多的折成「还有 N 件 ›」，点开全显再点收起。
// 只加类名和一行按钮，行本身不动，所以按钮/全部按建议/⌘↵ 对藏起来的件照旧生效。
function tpAwFold(){var a=$("tpa");if(!a)return
Array.from(a.querySelectorAll(".aw")).forEach(function(card){var rows=typeof awItems==="function"?awItems(card).filter(function(row){return !row.classList.contains("aw-answered")}):[]
var n=rows.length,k
if(n<=2){card.classList.remove("tpawfold");card.classList.remove("tpawopen");rows.forEach(function(r){r.classList.remove("tpaw-hide")})
var x=card.querySelector(".tpaw-more");if(x)x.remove();return}
card.classList.add("tpawfold");card.classList[TPW?"add":"remove"]("tpawopen")
rows.forEach(function(r,j){r.classList[j>1?"add":"remove"]("tpaw-hide")})
k=card.querySelector(".tpaw-more")
// 第 2 行之后插折叠按钮：多件时 rows 是 <ol> 里的 <li>，参照节点必须用它自己的父节点插，直接插到 card 上会抛 NotFoundError
if(!k){k=awElement("button","tpaw-more");k.type="button"}
if(rows[1].nextSibling!==k)rows[1].parentNode.insertBefore(k,rows[1].nextSibling)
var txt=TPW?"收起 ›":"还有 "+(n-2)+" 件 ›";
if(k.textContent!==txt)k.textContent=txt;k.setAttribute("aria-expanded",TPW?"true":"false");
k.onclick=function(e){if(e&&e.preventDefault)e.preventDefault();var pin=gap()<=80;TPW=!TPW;tpSave("aw",TPW);tpAwFold();if(pin)down(false)}})}  /* 展开/收起也是撑开，贴底的补一下 */
// 卡片高了多少：没有布局（假 DOM / 老浏览器）就当 0，只靠「本来藏着现在露出来」判断
function tpH(w){return w.getBoundingClientRect?Math.round(w.getBoundingClientRect().height):0}
function tpPaint(){var w=$("tpw"),b=$("tp"),a=$("tpa"),s=$("tps"),l=$("tpl"),k=$("tpb");if(!w||!b||!s||!l)return
// 动手前先记：还贴着底没有、卡片本来露没露、卡片原来多高。卡片撑开会把可视区顶高一段，
// 贴底的人就看不见下面那截（「在等你」的按钮正好在那儿），画完按这三样补一次贴底。
var pin=gap()<=80,was=!w.hidden,h0=tpH(w)
// 完整会话页的清单由右栏与窄屏任务面板展示。聊天区只留下需要回复的事项。
var t=!$("goalbox")&&TP&&TP.todo,run=tpRun(),has=!!(t&&t.items&&t.items.length),h=has?tpHtml(t):""
if(TPH!==h){TPH=h;l.innerHTML=h}
var brief=has&&!TPO&&!!tpDoing(t).length
l.hidden=!(has&&TPO)
if(k){k.hidden=!brief;if(brief){var bh=tpBrief(t);if(TPK!==bh){TPK=bh;k.innerHTML=bh}}}
if(!has)s.hidden=true;else{if(s.hidden)s.hidden=false
var tx=tpSum(t),e=s.querySelector(".tx");if(e&&e.textContent!==tx)e.textContent=tx
s.classList.toggle("open",TPO);s.setAttribute("aria-expanded",TPO?"true":"false")}
var nn=$("tpn"),hasN=false
if(nn)nn.hidden=true
var aw=!!(a&&Array.from(a.children).some(function(card){return !card.classList.contains("aw-answered")}));if(a)a.hidden=!aw
tpAwFold()
b.classList.toggle("both",aw&&(!!has||hasN));b.classList.toggle("tpa-only",aw&&!has&&!hasN);b.classList.toggle("nolist",!has)
b.hidden=!(aw||has||hasN);w.hidden=b.hidden
b.classList.toggle("pause",!run||document.hidden)  /* pause 只挡住不带 owner 的行；带 owner 的行看 ow-* */
// 只补两种情况：卡片刚露出来、或者本来就露着但高矮变了；上翻看历史（不贴底）一律不拽回去。
if(pin&&!w.hidden&&(!was||tpH(w)!==h0))down(false)}
function tpFold(){var s=$("tps");if(!s)return;s.onclick=function(e){if(e&&e.preventDefault)e.preventDefault();TPO=!TPO;tpSave("todo",TPO);tpPaint()}}

// 贴底不再在这里补：tpPaint 自己知道卡片高多少、变高没变高，补得更准（见上面）。
hooks.push(function(d){if(!("plan" in d))return;TP=d.plan||null;tpAw();tpPaint()})
document.addEventListener("visibilitychange",function(){var b=$("tp");if(b)b.classList.toggle("pause",!tpRun()||document.hidden)})
// 放哪儿：对话流末尾（#chat 里最后一块，CSS 的 order:99 兜底）。只在挂载和换会话时挪，不轮询。
function tpPlace(){var w=$("tpw");if(w&&c&&w.parentNode!==c)c.appendChild(w)}
mounts.push(function(){var w=$("tpw");TPH="";TPK="";TPN="";TP=null
TPO=tpPref("todo");TPW=tpPref("aw")  // 换会话时按新会话的展开偏好重取（翻页回来就恢复原来那次的样子）
tpPlace();tpFold()
if(w&&w.dataset.d){try{TP=JSON.parse(w.dataset.d)}catch(e){TP=null}}
tpAw();tpPaint()})"""
