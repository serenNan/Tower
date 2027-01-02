"""mirror_goal_sheet.py — 右栏隐藏时（窄屏 / 竖屏，同右栏断点）会话页顶栏「任务」按钮 + 底部弹出的任务卡。
内容就是右栏那张卡：JS 把 mirror_goal_card 的 GOALH（feed 的 d.goals）原样塞进弹层，不另立渲染、不另取数；
点任务行沿用 mirror_goal_card.JS 的 pdAddTask 处理，这里只负责放进去后收起弹层。宽屏（右栏可见）按钮和弹层都不显示。
JS 并进 mirror_sessions_ui 的同一个闭包（用 $ / hooks / mounts / GOALH）；类名/id 全部 g 开头专属，CSS 选择器都带专属父作用域。"""

_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 11 3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"/></svg>'


def button():
    return f'<button type="button" class="pill ico" id="gbtn" aria-label="任务" title="任务" hidden>{_SVG}<i class="gsn" id="gsn" hidden></i></button>'


def sheet():
    return ('<aside class="gsheet" id="gsheet"><div class="mh"><b>任务</b><button type="button" class="mx" id="gsx" aria-label="关闭">✕</button></div>'
            '<div class="mbody" id="gsbody"></div></aside>')


CSS = """#gbtn[hidden],#gbtn .gsn[hidden]{display:none}
#gbtn .gsn{position:absolute;top:0;right:0;min-width:15px;height:15px;padding:0 4px;border-radius:8px;background:var(--acc);color:#fff;font-family:var(--sans);font-size:10px;line-height:15px;font-weight:700;font-style:normal;text-align:center}
.gsheet{position:fixed;left:0;right:0;bottom:0;z-index:41;display:flex;flex-direction:column;max-height:70dvh;background:var(--bg);border-radius:16px 16px 0 0;box-shadow:0 -8px 32px rgba(0,0,0,.14);transform:translateY(105%);visibility:hidden;transition:transform .28s cubic-bezier(.2,.8,.2,1),visibility 0s .28s}
body.gsopen .gsheet{transform:none;visibility:visible;transition:transform .28s cubic-bezier(.2,.8,.2,1)}
body.gsopen .scrim{opacity:1;pointer-events:auto}
.gsheet .mh{touch-action:none}.gsheet .mbody{padding-bottom:calc(18px + env(safe-area-inset-bottom))}.gsheet .rc{border:0;padding:0;margin:0;background:none}.gsheet .gc>h4{display:none}
.gsheet .gc>div,.gsheet .gc>ul,.gsheet .gc .gp,.gsheet .gc .gpn,.gsheet .gc .rv{margin-left:2px;margin-right:2px;font-size:14.5px}.gsheet .gc .gl li{padding:7px 6px;margin:0 -6px}.gsheet .gc .gph,.gsheet .gc .rvh{padding:7px 6px;margin:0 -6px;font-size:14.5px}
@media (min-width:1100px) and (orientation:landscape){#gbtn,.gsheet{display:none}}"""

JS = r"""
var GY=null,GD=0;  // 下拉收起：只认标题栏起手的触摸，GD 为当前下拉距离
function gsInp(){var i=$("txt");return i&&i.isConnected?i:null}  // 输入框（就是 mirror_goal_card 里的 t；本处事件函数里 t 被 e.target 占了）
function gsClose(){document.body.classList.remove("gsopen")}
function gsSync(){var b=$("gbtn");if(!b)return;var h=GOALH||"",has=h.indexOf('class="gl')>=0||h.indexOf('class="gm"')>=0||h.indexOf('class="gp')>=0||h.indexOf('class="rv"')>=0,n=(h.match(/<div class="ri (?:pending|in_progress)(?: ow-[a-z]+)?"/g)||[]).length+(h.match(/<li class="(?:td|ing|wt(?: wu)?)"/g)||[]).length,g=$("gsn"),s=$("gsbody");  // 有任务行/清单进度/终极目标才显示；徽标数 = 未完成清单项 + 未完成阶段任务
b.hidden=!has;if(g){g.hidden=!n;g.textContent=n}if(s&&s.dataset.h!==h){s.innerHTML=has?h:"";s.dataset.h=h}
if(typeof rcApply==="function")rcApply()  // 弹层是整块 innerHTML 重画，新按钮的 aria-expanded 得按当前展开状态重标（与右栏同一份 HTML）
if(!has)gsClose()}
mounts.push(function(){gsClose();gsSync()});
hooks.push(function(d){if(d.goals!==undefined)gsSync()});
document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;
if(t.closest("#gbtn")){document.body.classList.remove("matopen");document.body.classList.toggle("gsopen")}
else if(t.closest("#gsx")||t.id==="scrim"||t.closest("#matbtn,#artbtn"))gsClose();
else if(t.closest("#gsbody .gl li")){var s=window.getSelection&&window.getSelection();if(!(s&&!s.isCollapsed)&&typeof pdAddTask==="function"&&gsInp()&&!gsInp().disabled)gsClose()}});  // 点任务（mirror_goal_card 已放进输入框小条）后收起；输入框没了/禁用（只读会话）时没放进去，不收
document.addEventListener("keydown",function(e){if(e.key==="Escape"&&document.body.classList.contains("gsopen")){gsClose();e.preventDefault();e.stopImmediatePropagation()}},true);  // 弹层开着：Esc 只关弹层，不再触发页面原有的 Esc（停止生成/失焦）；没开不拦
document.addEventListener("touchstart",function(e){GY=e.target.closest&&e.target.closest("#gsheet .mh")?e.touches[0].clientY:null;GD=0},{passive:true});
document.addEventListener("touchmove",function(e){var s=$("gsheet");if(GY===null||!s)return;GD=Math.max(e.touches[0].clientY-GY,0);s.style.transition="none";s.style.transform="translateY("+GD+"px)"},{passive:true});
document.addEventListener("touchend",function(){var s=$("gsheet");if(GY===null||!s)return;s.style.transition="";s.style.transform="";if(GD>70)gsClose();GY=null;GD=0});
"""
