"""mirror_sessions_ui.py — 「看对话」页的前端常量：CSS 与内联 JS（无外部资源）。"""
from tower_app.features.web.chat.mirror_ui_appr import APPR_CSS, APPR_JS
from tower_app.features.web.home.mirror_agent_icons import icon
from tower_app.features.web.chat.mirror_ui_attach import ATT_CSS, ATT_JS
from tower_app.features.web.chat.mirror_ui_chat import CSS_EXT, EXT_JS
from tower_app.features.web.chat.mirror_float_draft import JS as FLOAT_DRAFT_JS
from tower_app.features.web.chat.mirror_float_reading import CSS as FLOAT_CSS, JS as FLOAT_JS
from tower_app.features.web.chat.mirror_ui_read import READ_CSS
from tower_app.features.web.chat.mirror_ui_ring import RING_CSS, RING_JS
from tower_app.features.web.chat import mirror_left_resize
from tower_app.features.web.chat.mirror_ui_fold import FOLD_CSS, FOLD_JS
from tower_app.features.web.chat.mirror_ui_ctl import CTL_CSS, CTL_JS
from tower_app.features.web.chat.mirror_ui_waitlist import WRAP_CSS as WL_CSS, JS as WL_JS  # 列表样式（LIST_CSS）已随 NAV_CSS 进页，这里只补会话页的挂载定位
from tower_app.features.web.chat.mirror_ui_diff import DIFF_CSS, DIFF_JS
from tower_app.features.web.chat.mirror_ui_hs import HS_CSS, HS_JS
from tower_app.features.web.chat.mirror_ui_table import TABLE_CSS, TABLE_JS
from tower_app.features.web.chat.mirror_ui_widget import WIDGET_CSS, WIDGET_JS
from tower_app.features.web.chat.mirror_ui_copy import JS as COPY_JS
from tower_app.features.web.home.mirror_ui_jump import JUMP_CSS, JUMP_JS
from tower_app.features.web.chat.mirror_ui_blankfocus import BF_JS
from tower_app.features.web.chat.mirror_ui_who import WHO_CSS, WHO_JS
from tower_app.features.web.core.mirror_ui_chatstyle import CSS as CHATSTYLE_CSS
from tower_app.features.web.chat.mirror_srcpill import SRC_CSS
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS
from tower_app.features.web.chat.mirror_ui_input import INP_CSS, INP_JS
from tower_app.features.web.chat.mirror_ui_quote import QUOTE_CSS, QUOTE_JS
from tower_app.features.web.chat.mirror_ui_pending import PEND_CSS, PEND_JS
from tower_app.features.web.chat.mirror_ui_caret import CARET_JS
from tower_app.features.web.chat.mirror_ui_mode import MODE_CSS, MODE_JS
from tower_app.features.web.chat.mirror_ui_model import MODEL_CSS, MODEL_JS
from tower_app.features.web.chat.mirror_ui_background import CSS as BGRUN_CSS, JS as BGRUN_JS
from tower_app.features.web.chat.mirror_ui_rewind import REW_CSS, REW_JS
from tower_app.features.web.chat.mirror_ui_kit import KIT_CSS
from tower_app.features.web.core.mirror_ui_morebtn import CSS as MORE_CSS, JS as MORE_JS
from tower_app.features.sessions.closeout.mirror_close_button import CSS as CLOSE_CSS, JS as CLOSE_JS
from tower_app.features.web.chat.mirror_ui_toolbar import CSS as TB_CSS, JS as TB_JS
from tower_app.features.web.chat.mirror_ui_todopanel import CSS as PLAN_CSS, JS as PLAN_JS
from tower_app.features.web.chat.mirror_ui_sidepane import CSS as SIDE_CSS, JS as SIDE_JS
from tower_app.features.web.chat.mirror_ui_mat import MAT_CSS, MAT_JS
from tower_app.features.web.chat.mirror_ui_arts import ARTS_CSS, ARTS_JS
from tower_app.features.web.chat.mirror_ui_railsec import RAILSEC_CSS, RAILSEC_JS
from tower_app.features.web.chat.mirror_ui_subcards import CSS as SUBCARDS_CSS, JS as SUBCARDS_JS
from tower_app.features.web.chat.mirror_ui_railsize import RAILSIZE_CSS, RAILSIZE_JS
from tower_app.features.web.home.mirror_ui_hub import CSS as HUB_CSS, JS as HUB_JS
from tower_app.features.web.home.mirror_ui_linetag import LT_CSS, LT_JS
from tower_app.features.web.home.mirror_ui_rowtips import ROW_CSS, ROW_JS
from tower_app.features.web.home.mirror_ui_pin import PIN_CSS, PIN_JS
from tower_app.features.web.home.mirror_ui_pinsort import SORT_CSS, SORT_JS
from tower_app.features.web.home.mirror_autosort import CSS as AUTO_CSS, JS as AUTO_JS
from tower_app.features.web.chat.mirror_ui_tools import TOOLS_CSS, TOOLS_JS
from tower_app.features.web.chat import mirror_tool_turn
from tower_app.features.sessions.launch.mirror_macbtn import CSS as MACBTN_CSS
from tower_app.features.web.core.mirror_nav import CSS as NAV_CSS
from tower_app.features.web.chat.mirror_ui_scale import CSS as SCALE_CSS
from tower_app.features.web.core.ui_theme import TOKENS
from tower_app.features.web.chat.mirror_chat_hl import CSS as CHAT_HL_CSS
from tower_app.features.web.chat.mirror_ui_awbtn import AWBTN_CSS, AWBTN_JS
from tower_app.features.web.chat.mirror_ui_content import CONTENT_CSS, CONTENT_JS
from tower_app.features.web.chat.mirror_ui_order import ORDER_JS
from tower_app.features.web.home.mirror_ui_identity import CSS as IDENTITY_CSS, JS as IDENTITY_JS
from tower_app.features.sessions.launch.mirror_ui_worktree import CSS as WT_CSS, JS as WT_JS
from tower_app.features.sessions.launch.mirror_ui_openwith import CSS as OW_CSS, JS as OW_JS
from tower_app.features.sessions.launch.mirror_ui_openrt import CSS as ORT_CSS, JS as ORT_JS
from tower_app.features.web.chat.mirror_chat_img import CSS as CIMG_CSS
from tower_app.features.sessions.launch.mirror_filecard import CSS as FC_CSS

COL = "max(16px,calc(50% - 380px))"  # 对话列居中、最宽 760px 的左右内边距
CSS = (TOKENS + """:root{--col:__COL__}  /* 输入框上方各条（含插件的）左右外边距都用它，跟输入框同宽 */
html,body{height:100%;overflow:hidden;overscroll-behavior:none}
body{position:fixed;inset:0;height:100dvh;display:flex;flex-direction:column}
@media (min-width:900px){html.mac-titlebar body{position:relative;inset:auto}}  /* 固定定位会让系统内核多合成一张整窗大的层，约 60 MB；手机要靠它防键盘顶页，不改 */
button{font:inherit;color:inherit;cursor:pointer}
.bar{display:flex;align-items:center;gap:4px;min-height:calc(46px + env(safe-area-inset-top));padding:env(safe-area-inset-top) 8px 0;background:var(--bg);border-bottom:1px solid var(--line)}
.ttl{flex:1;font:600 16px/1 var(--sans);padding-left:6px}
.wrap{flex:1;min-height:0;display:flex}
.side{width:300px;flex:none;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;touch-action:pan-y;background:var(--side);border-right:1px solid var(--line);padding:10px 10px 24px}
.side h3{font-size:11.5px;font-weight:600;color:var(--faint);margin:12px 10px 4px}.side .stale>summary{font-size:11.5px;color:var(--faint);margin:12px 10px 4px;cursor:pointer}
.side a{display:flex;align-items:center;gap:8px;min-height:44px;padding:6px 10px;border-radius:8px;color:var(--fg);text-decoration:none;font-size:14px}
.side a .tx{flex:1;min-width:0;display:flex;flex-direction:column}.side a .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.side a .sm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute);font-size:12.5px;line-height:1.4}
.side a small{flex:none;color:var(--faint);font-size:12px;white-space:nowrap}
.side .pr.sub>a{padding-left:calc(12px + 14px * var(--parent-depth,1))}.side a.sel .nm{font-weight:600}
/* 行底色用正文色的透明度，不占不透明灰：选中 12%、悬停 6%（与墨色文字同源，明暗都自动协调）。
   悬停只给精确指针设备，触屏不粘着；选中优先于悬停；两者共用一条 0.1s 过渡，降动态时关掉。
   --row-hover / --row-sel 只在 .side 里取值，不动全站 --sel，其它组件照旧。 */
.side a{--row-hover:color-mix(in srgb,var(--fg) 6%,transparent);--row-sel:color-mix(in srgb,var(--fg) 12%,transparent);transition:background-color .1s ease-out}
.side a.sel{background-color:var(--row-sel)}
@media (hover:hover) and (pointer:fine){.side a:hover:not(.sel){background-color:var(--row-hover)}}
@media (prefers-reduced-motion:reduce){.side a{transition:none}}
.dot{display:inline-block;flex:none;width:7px;height:7px;border-radius:50%}
.side a>.dot:not([data-k]),.hl>.dot:not([data-k]),#sw>.dot:not([data-k]){margin:0 6.5px}
.dot[data-k]{width:20px;height:20px;margin:0;border:0;border-radius:0;box-shadow:none;opacity:1;filter:none;-webkit-mask-size:contain;mask-size:contain;-webkit-mask-position:center;mask-position:center;-webkit-mask-repeat:no-repeat;mask-repeat:no-repeat}
.dot[data-k="claude"]{-webkit-mask-image:url("__CLAUDE__");mask-image:url("__CLAUDE__")}
.dot[data-k="codex"]{-webkit-mask-image:url("__CODEX__");mask-image:url("__CODEX__")}
.dot[data-k="opencode"]{-webkit-mask-image:url("__OPENCODE__");mask-image:url("__OPENCODE__")}
.dot[data-k="pi"]{-webkit-mask-image:url("__OPENCODE__");mask-image:url("__OPENCODE__")}
.dot[data-k="agy"]{-webkit-mask-image:url("__AGY__");mask-image:url("__AGY__")}
.dot[data-k="generic"]{-webkit-mask-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Ccircle cx='12' cy='8' r='4'/%3E%3Cpath d='M4 22c0-5 3.2-8 8-8s8 3 8 8'/%3E%3C/svg%3E");mask-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Ccircle cx='12' cy='8' r='4'/%3E%3Cpath d='M4 22c0-5 3.2-8 8-8s8 3 8 8'/%3E%3C/svg%3E")}
.side a:has(.row-bottom){align-items:flex-start}.side a:has(.row-bottom)>.dot[data-k]{align-self:flex-start;margin-top:calc((1.6em - 20px)/2)}
.side a .row-top,.side a .row-bottom{display:flex;align-items:center;min-width:0;width:100%}
.side a .row-top{justify-content:space-between;gap:6px}.side a .row-top .nm{flex:1;min-width:0}.side a .row-end{display:flex;align-items:center;flex:none}
.side a .row-bottom{justify-content:flex-start;gap:5px;flex-wrap:nowrap;overflow:hidden}.side a .row-bottom small{max-width:45%;overflow:hidden;text-overflow:ellipsis}.side a .row-bottom .ct{margin:0;flex:none}
/* 副行有没有标记、放大字号，行高都一样 */
/* 副行左边只放 Agent（图标、子会话数），::before 撑开，其余标记连同前端后插的（静音、闹钟、火苗）一律靠右，火苗最右 */
.side a .row-bottom::before{content:"";flex:1;order:1}.side a .row-bottom>*{order:2}.side a .row-bottom>.subagents,.side a .row-bottom>.kc{order:0}.side a .row-bottom>.remind-icon{order:3}.side a .row-bottom>.urgent,.side a .row-bottom>.later{order:4}
.side a .row-no{font-weight:700}.side a .row-bottom{min-height:max(16px,1.2em);line-height:max(16px,1.2em)}.side a .sm.row-bottom:empty{display:flex}
.side .subagents{display:flex;align-items:center;flex:0 1 auto;min-width:0;min-height:16px;overflow-x:auto;scrollbar-width:none;white-space:nowrap}
.side .subagents::-webkit-scrollbar{display:none}.side .subagents>.dot{width:16px;height:16px;margin-left:-3px}.side .subagents>.dot:first-child{margin-left:0}
.side .subagents>.subw{display:inline-flex;align-items:center;justify-content:center;flex:none;width:16px;height:16px;margin-left:-3px;border-radius:5px}.side .subagents>.subw:first-child{margin-left:0}.side .subagents>.subw>.dot{width:16px;height:16px;margin:0}.side .subagents>.subw.subsel{background:color-mix(in srgb,var(--acc) 22%,transparent)}
.side a .kc{flex:none;margin-right:6px;color:var(--faint);font-size:11px;font-style:normal;white-space:nowrap}.side a>.dot.kid{margin:0 3px 0 0}
.side a .stk{flex:none;display:inline-flex;align-items:center;gap:4px;margin-right:6px;padding:0 6px;border-radius:8px;border:1px solid var(--old);color:var(--old);font-size:11px;font-weight:700;font-style:normal;white-space:nowrap}.side a .stk::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--old)}
.main{flex:1;min-width:0;min-height:0;display:flex;flex-direction:column;position:relative}
.head{display:flex;align-items:center;gap:8px;min-height:46px;padding:6px 12px 6px 18px;border-bottom:1px solid var(--line)}
.hl{flex:1;min-width:0;display:flex;align-items:center;gap:8px;white-space:nowrap}
.hl .nm{font-size:15.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis}.hl .meta{color:var(--mute);font-size:11.5px}
.acts{display:flex;align-items:center;gap:6px;flex:none}
.pill{position:relative;display:inline-flex;align-items:center;height:30px;padding:0 10px;border-radius:8px;border:0;background:none;color:var(--mute);font-size:13px;font-weight:500;text-decoration:none;white-space:nowrap}
.pill::before{content:"";position:absolute;inset:-5px -3px}.pill:hover{background:var(--sunk)}.pill.ico{width:34px;padding:0;justify-content:center;font-size:18px;letter-spacing:-1px}
.menu{position:relative}.menu summary{list-style:none;cursor:pointer}.menu summary::-webkit-details-marker{display:none}
.pop{position:absolute;right:0;top:calc(100% + 8px);z-index:20;min-width:200px;padding:6px;background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:0 4px 20px rgba(0,0,0,.12)}
.mi{display:flex;align-items:center;width:100%;min-height:44px;padding:0 12px;border:0;border-radius:10px;background:none;font-size:15px;text-align:left}.mi:active{background:var(--sunk)}
.chat{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;touch-action:pan-y;padding:12px __COL__ 14px;display:flex;flex-direction:column;gap:14px}
.hint{color:var(--mute);padding:48px 20px;text-align:center}
.b{flex:none;min-width:0;overflow-wrap:anywhere;font-size:var(--fz);line-height:1.6}
.me{align-self:flex-end;max-width:min(85%,600px);background:var(--me);padding:7px 14px;border-radius:18px}
.ai{align-self:stretch;padding:0 2px}
.peer{align-self:flex-start;max-width:min(94%,680px);background:var(--peer);border:1px solid var(--line);padding:6px 12px 8px;border-radius:12px}
.who{font:600 11.5px/1.6 var(--mono);color:var(--mute);margin-bottom:2px}.who::before{content:"↪ "}
.in>*{margin:0 0 .8em}.in>:last-child{margin-bottom:0}.in ul,.in ol{padding-left:1.35em}.in li{margin:.25em 0}.in li::marker{color:var(--faint)}
.in blockquote{margin:0 0 .8em;padding:.1em 0 .1em .9em;border-left:3px solid color-mix(in srgb,var(--faint) 70%,transparent);color:var(--mute)}.in blockquote blockquote{margin:.4em 0 0}.in blockquote p{margin:0}.in blockquote p+p{margin-top:.5em}.in hr{border:0;border-top:1px solid var(--line);margin:1em 0}.in del{color:var(--mute)}
.in li ul,.in li ol{margin:.2em 0 0}.in strong{font-weight:650}.in a{text-underline-offset:2px}
.in h4,.in h5,.in h6{margin:1.2em 0 .45em;font-size:1em;font-weight:650;line-height:1.4}.in h4{font-size:1.14em}.in>h4:first-child,.in>h5:first-child{margin-top:0}
.in code{font:13px/1.5 var(--mono);background:var(--sunk);padding:1px 5px;border-radius:5px;font-weight:500}
.in pre{background:var(--code);border:1px solid var(--line);padding:10px 12px;border-radius:10px;overflow-x:auto;-webkit-overflow-scrolling:touch}
.in pre code{background:none;padding:0;font-size:12.5px;line-height:1.55;white-space:pre}
.in pre.df{padding:6px 0;overflow:hidden;font:12.5px/1.55 var(--mono);white-space:pre-wrap}.cb pre.df{padding:34px 0 6px}
.df .r{position:relative;min-height:1.55em;padding:0 10px 0 26px;overflow-wrap:anywhere}.df .r::before{content:attr(data-s);position:absolute;left:9px;color:var(--faint);user-select:none;-webkit-user-select:none}
.df .r.p::before{color:var(--add-fg)}.df .r.m::before{color:var(--del-fg)}.df .r.h{padding-left:10px;background:var(--hunk);color:var(--mute);font-size:11.5px}.df .r.h span{color:var(--mute)}
.me .in code,.me .in pre{background:rgba(127,120,100,.14);border-color:transparent}
.tw{overflow-x:auto;border:1px solid var(--line);border-radius:var(--r)}.tw table{border-collapse:collapse;min-width:100%;font-size:14px;line-height:1.5}
.tw th,.tw td{padding:8px 12px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line)}.tw tr:last-child td{border-bottom:0}
.tw th{background:var(--sunk);font-weight:600;white-space:nowrap}.tw td+td,.tw th+th{border-left:1px solid var(--line)}
.cb{position:relative}.cb pre{position:relative;z-index:1;margin:0;padding-top:34px;background:none;border:0}.cb{background:var(--code);border:1px solid var(--line);border-radius:10px;overflow:hidden}.cb::before{content:"";position:absolute;left:0;right:0;top:0;height:28px;background:var(--codeh);border-radius:10px 10px 0 0;z-index:0}
.cp{position:absolute;top:2px;right:6px;z-index:2;height:24px;padding:0 6px;border:0;border-radius:6px;background:none;color:var(--mute);font-size:12px}
.cp::before{content:"";position:absolute;inset:-9px -6px}
.kb .say{margin-bottom:10px}
.fold .in{max-height:16em;overflow:hidden;-webkit-mask-image:linear-gradient(#000 65%,transparent);mask-image:linear-gradient(#000 65%,transparent)}
.fold.open .in{max-height:none;-webkit-mask-image:none;mask-image:none}
.more{position:relative;display:inline-flex;align-items:center;height:32px;margin-top:8px;padding:0 14px;border:0;border-radius:999px;background:var(--sunk);color:var(--mute);font-size:13px;font-weight:500}
.more::before{content:"";position:absolute;inset:-6px -2px}
.latest{position:absolute;left:50%;transform:translateX(-50%);bottom:12px;min-height:40px;padding:0 18px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);font-size:14px;font-weight:600;box-shadow:var(--sh);display:none}
.latest::before{content:"";position:absolute;inset:-4px -2px}
.say{display:flex;gap:6px;align-items:flex-end;margin:4px __COL__ calc(10px + env(safe-area-inset-bottom));padding:4px 4px 4px 16px;border:1px solid var(--line);border-radius:26px;background:var(--card);box-shadow:var(--sh)}
.say:focus-within{border-color:color-mix(in srgb,var(--acc) 70%,transparent)}
.say textarea{flex:1;min-height:44px;max-height:40vh;resize:none;border:0;outline:0;background:none;color:var(--fg);font:16px/1.45 var(--sans);padding:11px 0}
.say textarea::placeholder{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.say button{flex:none;display:grid;place-items:center;width:36px;height:36px;margin:2px 0;border:0;border-radius:50%;background:var(--acc);color:var(--acc-fg)}
.say button:disabled{opacity:.3}.say svg{width:17px;height:17px}
.saymsg{font-size:13px;color:var(--mute);padding:0 __COL__;text-align:center}.saymsg:empty{display:none}
.cw{flex:1;min-height:0;position:relative;display:flex;flex-direction:column}.main.appr-on.appr-on .latest{display:none!important}
@media (orientation:portrait),(max-width:820px){.side,.ttl,.hl .nm{display:none}.head{padding:4px 10px 4px 16px;min-height:46px}}
@media (min-width:900px) and (orientation:landscape){.bar{display:contents}.bar>:not(.tn){display:none}}
@media (max-width:600px){.chat{padding:10px 16px 12px;gap:14px}.me{max-width:88%}}
@media (min-width:900px){.side{width:calc(var(--fz) * 19)}.side h3{font-size:calc(var(--fz) * .85)}.side a{font-size:var(--fz)}.side a .sm{font-size:calc(var(--fz) * .85)}.side a small{font-size:calc(var(--fz) * .78)}
.hl .nm{font-size:calc(var(--fz) * 1.1)}.hl .meta{font-size:calc(var(--fz) * .85)}.pill{font-size:calc(var(--fz) * .85)}}""" + CSS_EXT + FLOAT_CSS + KIT_CSS + CTL_CSS + ATT_CSS + TOOLS_CSS + DIFF_CSS + HS_CSS + WHO_CSS + SRC_CSS + JUMP_CSS + APPR_CSS + PIN_CSS + LT_CSS + SORT_CSS + AUTO_CSS + READ_CSS + NAV_CSS + MAT_CSS + MACBTN_CSS + RING_CSS + FOLD_CSS + MORE_CSS + CLOSE_CSS + "/*__CHAT_CSS_SLOT__*/" + TB_CSS + SCALE_CSS + INP_CSS + REW_CSS + MODE_CSS + """
html:not(#_s):not(#_t) body .chat .b.me{background:color-mix(in srgb,var(--acc) 6%,var(--sunk))!important;border:1px solid color-mix(in srgb,var(--acc) 18%,var(--line))!important;padding-left:14px!important}
html:not(#_s):not(#_t) body .chat .b.me::before{display:none!important}
html:not(#_s):not(#_t) body .chat .b.me .wm{color:color-mix(in srgb,var(--acc) 55%,var(--mute))!important}
html:not(#_s):not(#_t) body .chat .b.me.guest{background:color-mix(in srgb,var(--done) 7%,var(--sunk))!important;border:1px solid color-mix(in srgb,var(--done) 22%,var(--line))!important}
html:not(#_s):not(#_t) body .chat .b.me.guest .wm{color:color-mix(in srgb,var(--done) 62%,var(--mute))!important}""").replace("__COL__", COL).replace("__CLAUDE__", icon("claude")).replace("__CODEX__", icon("codex")).replace("__OPENCODE__", icon("opencode")).replace("__AGY__", icon("agy"))

CSS += IDENTITY_CSS + CHAT_HL_CSS + AWBTN_CSS + HUB_CSS + CONTENT_CSS + WT_CSS + OW_CSS + ORT_CSS + FC_CSS + CIMG_CSS + PLAN_CSS + CHATSTYLE_CSS + WIDGET_CSS + TABLE_CSS

# 当前会话号从 #main 的 data-pid 读，脚本里不写死：各会话共用同一份文件（page_assets）；会话切换不整页刷新：换 .main 内容后重新 mount()
JS = "<script>(function(){" + COPY_JS + """
var P=document.getElementById("main").dataset.pid||"",SK="mirror-open",unseen=0,c=null,btn=null,mounts=[],hooks=[],moreOld=true,loading=false,FEED="",stick=true,HREV="",HGEN=0;
function $(i){return document.getElementById(i)}
function open_(){try{return JSON.parse(sessionStorage.getItem(SK)||"[]")}catch(e){return[]}}
function save(id,on){try{var a=open_().filter(function(x){return x!==id});if(on)a.push(id);sessionStorage.setItem(SK,JSON.stringify(a.slice(-200)))}catch(e){}}
function more(b){var m=b.querySelector(".more");if(m)m.textContent=b.classList.contains("open")?"收起":"展开全文"}
function restore(root){var o=open_();root.querySelectorAll(".fold").forEach(function(b){if(o.indexOf(b.dataset.id)>=0)b.classList.add("open");more(b)})}
function deco(root){turns();foldToolTurns(root);root.querySelectorAll("pre").forEach(function(p){if(p.parentNode.className==="cb"||p.closest(".det,.full-view"))return;var w=document.createElement("div");w.className="cb";
p.parentNode.insertBefore(w,p);w.appendChild(p);w.insertAdjacentHTML("afterbegin",'<button type="button" class="cp">复制</button>')});awRefresh();fullDecorate(root);tblDecorate(root);if(window.tnEditDeco)window.tnEditDeco(root);(window.tnRowDeco||[]).forEach(function(f){try{f()}catch(e){console.error("[deco]",e)}})}  // tnRowDeco：插件往气泡里加会占高度的东西，登记到这里，接旧消息时才能先加好再对位置
function copy(b){var pre=b.parentNode.querySelector("pre"),txt=pre.innerText;function ok(){b.textContent="✓";setTimeout(function(){b.textContent="复制"},1500)}
tnCopy(txt).then(ok,function(){b.textContent="请手动复制";var r=document.createRange();r.selectNodeContents(pre);var s=getSelection();s.removeAllRanges();s.addRange(r)})}
function gap(){return c?c.scrollHeight-c.scrollTop-c.clientHeight:0}
function down(smooth){if(!c||(!smooth&&!stick&&c.closest?.('html.mac-session-float')))return;c.scrollTo?c.scrollTo({top:c.scrollHeight,behavior:smooth?"smooth":"auto"}):(c.scrollTop=c.scrollHeight)}
// 对话列两侧还剩多少白：对话列靠 __COL__ 左右内边距居中（内容最宽 760px），那段内边距就是两侧的空白。
// 左侧那段的宽度就是放刻度条的地方，刻度条按它决定出不出来。
function railSide(){var cs=c?getComputedStyle(c):null;return{left:cs?parseFloat(cs.paddingLeft)||0:0,right:cs?parseFloat(cs.paddingRight)||0:0}}
function label(){btn.textContent=unseen?"\\u2193 "+unseen+" 条新消息":"\\u2193 最新"}
function sync(){if(!c||!btn)return;var far=gap()>(c.closest?.('html.mac-session-float')?1:80),w=btn.parentNode;if(!far)unseen=0;btn.style.display=far?"block":"none";if(w&&w.classList)w.classList.toggle("lat-on",far);label()}
// 往上翻历史：手指按着、还在滑的时候不插新内容——iPhone 这时改滚动位置不作数，会直接跳到新一页的顶上；等停稳再插，眼前这句不动。滚轮、触控板没有这个毛病，取到就接，不让人撞顶干等。
var TOUCH=false,byTouch=false,glide=0,olderDue=null,dueT=0;
function olderSoon(){clearTimeout(dueT);if(!olderDue||TOUCH)return;var left=byTouch?glide+150-Date.now():0;if(left>0){dueT=setTimeout(olderSoon,left);return}olderNow()}
function olderNow(){var f=olderDue;olderDue=null;if(f)f()}
// 贴着底时，右栏滑出来让这一列变窄、「在等你」的按钮晚一步画出来，都会把底顶下去：跟着补到底，别让跳转条压住选项。
// 正在翻历史（stick 为假）、手指按着、点开过内容还没再滚动的不动（点链接、点选项不算）。
var FIT=window.ResizeObserver?new ResizeObserver(function(){if(c&&stick&&!TOUCH&&!chatTap&&gap()>=1){down(false);sync()}}):null,chatTap=false;
function touchOn(e){TOUCH=byTouch=true;var n=e.target,up=function(x){if(Array.from(x.touches).some(function(t){return c&&c.contains(t.target)}))return;n.removeEventListener("touchend",up);n.removeEventListener("touchcancel",up);TOUCH=false;glide=Date.now();olderSoon()};
n.addEventListener("touchend",up);n.addEventListener("touchcancel",up)}  // 挂在按下的那个元素上：它中途被新内容换掉，也收得到松手
function prepend(msgs){var h="";(msgs||[]).forEach(function(m){if(!c.querySelector('[data-id="'+m.id+'"]'))h+=m.html});if(!h)return false;
var h0=c.scrollHeight,t0=c.scrollTop,a=viewAnchor(),b0=a&&a.node.getBoundingClientRect().bottom;c.insertAdjacentHTML("afterbegin",h);restore(c);deco(c);
var r=a&&a.node.isConnected?a.node.getBoundingClientRect():null;c.scrollTop=r&&r.height?c.scrollTop+r.bottom-b0:t0+c.scrollHeight-h0;if(typeof qrail==="function")qrail();if(typeof qindexSoon==="function")qindexSoon();return true}  // 对准眼前那一句的底边（它的头上可能多出或少掉一条「执行过程」）；它被折起来了才按总高差算。都从插入前的位置算：有的浏览器会自己先补一次，不能叠加
function older(){var f=c.querySelector("[data-id]");if(!f||loading||!moreOld)return;loading=true;var p0=P,g0=HGEN;
fetch(FEED+"?before="+f.dataset.id,{credentials:"same-origin"}).then(function(r){if(!r.ok)throw Error(r.status===409?"历史来源已变化，请刷新":"历史读取失败");return r.json()}).then(function(d){
if(p0!==P||g0!==HGEN)return;olderDue=function(){if(p0!==P||g0!==HGEN)return;loading=false;if(d&&!(prepend(d.msgs)&&d.more))moreOld=false};olderSoon()}).catch(function(error){if(p0===P&&g0===HGEN){loading=false;historyError([],error.message,function(){older()})}})}
function loadUntil(tid,done){if(!c||!tid){done&&done(null);return}
olderNow();
var hit=c.querySelector('[data-id="'+tid+'"]');if(hit){done&&done(hit);return}
if(!moreOld||loading){done&&done(null);return}
var p0=P,g0=HGEN,left=12;loading=true;
function step(){if(p0!==P||g0!==HGEN){loading=false;return}
var hit=c.querySelector('[data-id="'+tid+'"]');if(hit){loading=false;done&&done(hit);return}
var f=c.querySelector("[data-id]");if(!f||!moreOld||left--<=0){loading=false;done&&done(null);return}
fetch(FEED+"?before="+f.dataset.id+"&until="+encodeURIComponent(tid),{credentials:"same-origin"}).then(function(r){if(!r.ok)throw Error(r.status===409?"历史来源已变化，请刷新":"历史读取失败");return r.json()}).then(function(d){
if(p0!==P||g0!==HGEN)return;if(!d){loading=false;done&&done(null);return}
if(!(prepend(d.msgs)&&d.more))moreOld=false;
var found=c.querySelector('[data-id="'+tid+'"]');if(found||!moreOld){loading=false;done&&done(found||null);return}
step()}).catch(function(error){if(p0===P&&g0===HGEN){loading=false;historyError([],error.message,function(){loadUntil(tid,done)})}})}
step()}
function add(msgs,recovered){if(!Array.isArray(msgs))return;if(!recovered&&needsCatch(msgs)){catchUp(msgs);return}
var was=gap()<=(c.closest?.('html.mac-session-float')?1:80),anchor=was?null:viewAnchor(),h=c.querySelector(".hint");if(!recovered)rwReconcile(msgs);
var fresh=orderedInsert(msgs);if(fresh&&h)h.remove();restore(c);deco(c);
if(was){down(false)}else{keepAnchor(anchor);unseen+=fresh}sync()}
hooks.push(function(d){var st=$("st"),lb=d.dot_label||d.status;if(st)st.textContent=lb;
document.querySelectorAll(".hl .dot").forEach(function(x){x.style.background=d.color;x.title=lb;x.setAttribute("aria-label",lb)});
document.querySelectorAll("#sw .dot").forEach(function(x){x.style.background=d.color;x.removeAttribute("title");x.setAttribute("aria-label",lb)});rwHistoryRev(d.history_rev);add(d.msgs)});
var TOK="",LAST={},ctl=null,gen=0,errN=0,timer=0,lastOk=0,FPRE=null;  // FPRE：切会话时跟新页一起预取的首包，首轮直接用
function feedState(d,full){var fill=full?null:LAST._fill;LAST=Object.assign({},full?{}:LAST,d);delete LAST._fill;if(fill)fill.forEach(function(x){if(!(x in d))LAST[x]=null});feedKeep();["main","nav","sw","bodyclass","pid"].forEach(function(k){delete LAST[k]});return LAST}  // _fill：首包里替它垫上旧值的那几项；下一份差量没再提，就是真的没有
var KEEP={},KEEPK=["ring","git","session_git"];  // 会话 -> 上一份完整数据里的这几块：首包（tok=part）为了快故意留空，留空不等于没有
function keepK(){return P+"|"+(c&&c.dataset&&c.dataset.sendSid||"")}  // 同一个窗口里换了会话，不拿上一条的来垫
function feedKeep(){if(!P)return;var K=keepK();if(LAST.tok!=="part"){if(!("ring" in LAST))return;var n={};KEEPK.forEach(function(x){n[x]=LAST[x]});delete KEEP[K];KEEP[K]=n;var ks=Object.keys(KEEP);if(ks.length>60)delete KEEP[ks[0]];return}
var k=KEEP[K]||{},f=[];KEEPK.forEach(function(x){if(LAST[x]==null){if(k[x]){LAST[x]=k[x];if(x!=="session_git")f.push(x)}else delete LAST[x]}});if(f.length)LAST._fill=f}
/* 停在列表页（没选会话）没有对话可轮询，单独挂左栏那份，不然列表一直是刚打开时的样子。手指按着、刚滚动、左滑露着按钮或在拖排序时先不换；停手后手上那份可能已经旧了（刚置顶、刚拖完），丢掉重取 */
function listHeld(){return autoDownAt||actEl&&actEl.isConnected||Date.now()<Math.max(autoQuiet,pdU)}
function listLoop(){if(document.hidden||!sl||!document.body.classList.contains("home"))return;var g=++gen,t0=Date.now();if(ctl)ctl.abort();ctl=window.AbortController?new AbortController():null;
fetch("/side/m"+(TOK?"?wait=20&since="+TOK:""),{credentials:"same-origin",signal:ctl&&ctl.signal}).then(function(r){return r.ok?r.json():Promise.reject()}).then(function(d){
if(g!==gen||P)return;if(!d.tok)throw 0;errN=0;lastOk=Date.now();var same=d.tok===TOK,late=false;TOK=d.tok;
(function put(){if(g!==gen||P)return;if(listHeld()){late=true;timer=setTimeout(put,200);return}
if(late){TOK="";loop();return}
if(d.side!=null&&d.side!==lastSide){lastSide=d.side;sideSet(d.side)}timer=setTimeout(loop,same?Math.max(0,5000-Date.now()+t0):0)})()  // 开的页面多、没挂住就回来的，隔 5 秒再问
}).catch(function(){if(g!==gen||P)return;timer=setTimeout(loop,[2000,5000,10000][Math.min(errN++,2)])})}
function loop(){if(!P)return listLoop();if(document.hidden||!c)return;var p0=P,g=++gen,t0=Date.now(),full=!TOK;if(ctl)ctl.abort();ctl=window.AbortController?new AbortController():null;
var pre=full&&FPRE&&FPRE.u===FEED?FPRE.q:null,stale=pre&&FPRE.old;FPRE=null;  // stale：屏上是存着的旧首包。服务端按它自己最近发的首包算差量，中间的新消息会当成「已经有了」漏掉，所以下一轮要完整的
(pre?pre.then(function(d){return d||Promise.reject()}):fetch(FEED+(TOK?"?wait=20&since="+TOK:""),{credentials:"same-origin",signal:ctl&&ctl.signal}).then(function(r){return r.ok?r.json():Promise.reject()})).then(function(d){
if(g!==gen||p0!==P)return;errN=0;lastOk=Date.now();var same=d.tok===TOK;TOK=stale?"":d.tok||"";d=feedState(d,full);hooks.forEach(function(f){f(d)});
timer=setTimeout(loop,same&&Date.now()-t0<800?1000:0)}).catch(function(){if(g!==gen)return;timer=setTimeout(loop,[2000,5000,10000][Math.min(errN++,2)])})}
function poll(){clearTimeout(timer);TOK="";loop()}
document.addEventListener("visibilitychange",function(){if(!document.hidden)poll()});window.addEventListener("pageshow",poll);window.addEventListener("online",poll);
function mount(){c=$("chat");btn=$("latest");P=$("main").dataset.pid||"";FEED=$("main").dataset.feed||("/s/"+encodeURIComponent(P)+"/m");unseen=0;moreOld=true;loading=false;gen++;if(ctl)ctl.abort();clearTimeout(timer);TOK="";LAST={};
HREV=c&&c.dataset?c.dataset.historyRev||"":"";HGEN++;
TOUCH=false;byTouch=false;chatTap=false;glide=0;olderDue=null;clearTimeout(dueT);if(FIT)FIT.disconnect();
if(c){stick=true;var seen=c.scrollTop,scrRaf=0;c.addEventListener("scroll",function(){var el=this;if(el!==c)return;
var run=function(){scrRaf=0;if(el!==c)return;
var top=c.scrollTop,up=top<seen,near=gap()<=(c.closest?.('html.mac-session-float')?1:80);seen=top;
stick=near||stick&&!up&&!chatTap;  // 没往上翻、也没点开内容，离底却远了：是排版把底顶下去的，仍算贴着底，由 FIT 补
if(near)chatTap=false;sync();glide=Date.now();
if(top<60||up&&top<c.clientHeight*5)older()};
if(typeof requestAnimationFrame==="function"){if(!scrRaf)scrRaf=requestAnimationFrame(run)}else run()},{passive:true});  // 往上翻到离顶五屏就先取，到顶前多半已经接上
c.addEventListener("load",function(){if(stick){down(false);sync()}},true);
c.addEventListener("touchstart",touchOn,{passive:true});c.addEventListener("wheel",function(){byTouch=false},{passive:true});c.addEventListener("click",function(e){if(!e.target.closest("a,.awbtn-row"))chatTap=true},true);
if(FIT){FIT.observe(c);if($("tpw"))FIT.observe($("tpw"))}
c.addEventListener("click",function(e){var t=e.target.closest&&e.target.closest(".more,.cp");if(!t)return;if(t.className==="cp")return copy(t);
var b=t.parentNode;b.classList.toggle("open");more(b);save(b.dataset.id,b.classList.contains("open"))});
btn.addEventListener("click",function(){down(true)});restore(c);deco(c);down(false);sync()}
// 挂载完再贴一次底：挂载里卡片可能刚由藏变露（服务端给的是 hidden），可视区被顶高一截，
// 上面那次 down 发生在它之前就贴不准。原本贴底才贴，上翻看历史不拽回来。
var bottomed=c&&gap()<=80;mounts.forEach(function(f){f()});if(bottomed){down(false);sync()}poll()}
setInterval(function(){if(!document.hidden&&Date.now()-lastOk>45000)poll()},15000);__EXT__
mount()})()</script>"""

SAY = ('<button type="button" class="chg" id="chg" hidden></button><div class="act" id="act" hidden><span class="spin"></span><span class="ak"></span><code class="av"></code></div>'
       '<div class="cfm" id="cfm" hidden><p>停止这个会话正在做的事？</p><small>__STOP_HELP__</small>'
       '<div class="row"><button type="button" class="ab sec">取消</button><button type="button" class="ab danger">停止</button></div></div>'
       '<div class="appr" id="appr" data-tok="__TOK__"></div><div class="saymsg" id="saymsg"></div><div class="atts" id="atts" hidden></div>'
       '__BGRUN__<div class="gitbar" id="gitbar">__GIT__</div><form class="say" id="say" data-tok="__TOK__"__FORM_ATTRS__>'
       '<button type="button" class="plus" id="plus" aria-label="添加附件"__PLUS_ATTRS__><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg></button>'
       '<input type="file" id="fil" multiple hidden><textarea id="txt" rows="1" placeholder="回复这个会话…（回车发送，Shift+回车换行）" enterkeyhint="send"></textarea>'
       '<span class="ctxr" id="ctxr" data-d="__RING__" tabindex="0" role="img" aria-label="上下文用量" hidden></span>'
       '<button type="submit"__SEND_ATTRS__ aria-label="发送"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
       'stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button></form>'
       '<div class="modelbar" id="modelbar" data-agent="__MODEL_AGENT__" data-status-line="__MODEL_DATA__">__MODEL__</div>'
       '<div class="stbar" id="stbar" hidden></div>')

CSS += ARTS_CSS + RAILSEC_CSS + RAILSIZE_CSS + SUBCARDS_CSS + BGRUN_CSS.replace("__COL__", COL) + QUOTE_CSS + PEND_CSS + MODEL_CSS
JS = JS.replace("__EXT__", ORDER_JS + IDENTITY_JS + CONTENT_JS + EXT_JS + HUB_JS + PIN_JS + LT_JS + ROW_JS + SORT_JS + AUTO_JS + CTL_JS + WL_JS + ATT_JS + TOOLS_JS + DIFF_JS + HS_JS + TABLE_JS + WIDGET_JS + WHO_JS + JUMP_JS + APPR_JS + MAT_JS + "/*__CHAT_JS_SLOT__*/" + ARTS_JS + RAILSEC_JS + RAILSIZE_JS + SUBCARDS_JS + RING_JS + INP_JS + CARET_JS + ESC_JS + REW_JS + MODE_JS + MODEL_JS + BGRUN_JS + BF_JS + FLOAT_JS + FLOAT_DRAFT_JS + FOLD_JS + mirror_left_resize.JS + MORE_JS + CLOSE_JS + TB_JS + AWBTN_JS + PEND_JS + QUOTE_JS + WT_JS + ORT_JS + OW_JS + PLAN_JS)

# 导航桥保留原来的局部切换；提醒运行时由 remind 插件通过 page.inject 接入。
CSS += WL_CSS
JS = JS.replace("mount()})()</script>", "window.towerReminderNavigate=function(url){go(url,true,null)};mount()})()</script>")

from tower_app.features.web.chat.mirror_ui_a import CSS as A_CSS, JS as A_JS  # A 风格覆盖层放最后：CSS 盖旧规则，JS 里的 turns() 盖 mirror_ui_who 那个
CSS += A_CSS.replace("__COL__", COL) + mirror_tool_turn.CSS
JS = JS.replace("window.towerReminderNavigate=", A_JS + mirror_tool_turn.JS + "window.towerReminderNavigate=", 1)
from tower_app.features.web.chat.mirror_ui_cc import CSS as CC_CSS, JS as CC_JS  # 桌面端配色覆盖层放最后
CSS += CC_CSS.replace("__COL__", COL)
JS = JS.replace("window.towerReminderNavigate=", CC_JS + "window.towerReminderNavigate=", 1)

CSS += (".say textarea{min-width:0}"
        ".modelbar{display:flex;align-items:center;gap:14px;margin:6px __COL__ 0;padding:0 4px;"
        "font-size:var(--fz-xs);line-height:1.5;color:var(--mute);min-height:18px;box-sizing:border-box}"
        ".modelbar .mb-title{color:var(--faint)}"
        ".modelbar .mb-cell{display:inline-flex;align-items:baseline;gap:4px;min-width:0}"
        ".modelbar .mb-k{color:var(--faint)}"
        ".modelbar b{color:var(--fg);font-weight:600}.modelbar .mb-sep{color:var(--faint)}"
        ".modelbar .mb-unknown{color:var(--mute)}"
        "@media(max-width:900px){.modelbar{display:none}}")

CSS += ("/* 顶栏图标降噪（候选 A）：图标默认三级色，hover/展开回一级；状态色 .stop / .on 不动；"
        "bark 关闭态叠 .55 opacity，再降一级看不清，保持二级色。"
        ".head .foldbtn 一并纳入：#fdl 在 .acts 外、#fdr 在 .acts 内，不补齐两枚同形按钮默认色不一致；"
        ".foldbtn.off 的状态只靠 .foldbtn.off svg rect{fill:var(--sunk)}，不设 color，故颜色规则不影响它 */"
        ".head .acts>.pill:not(.stop):not(.on):not(.bark-btn),.head .acts .menu>summary,.head .foldbtn{color:var(--faint)}"
        ".head .acts>.pill:not(.stop):not(.on):hover,.head .acts .menu>summary:hover,.head .acts .menu[open]>summary,"
        ".head .foldbtn:hover{color:var(--fg)}"
        "/* 键盘焦点（候选 B）：outline 不参与布局，offset 2 落在 30/34px 盒外，不压 .rdot 红点 */"
        ".head .acts>.pill:focus-visible,.head .acts .menu>summary:focus-visible,"
        ".say button[type=submit]:focus-visible{outline:2px solid var(--acc);outline-offset:2px}"
        "/* 发送键 40px（候选 D）：只动发送键，加号键与圆环不变；行内多占 4px */"
        ".say button[type=submit]{width:40px;height:40px}")

from tower_app.features.web.chat.mirror_ui_peer import CSS as PEERMSG_CSS, JS as PEERMSG_JS  # 别的 agent 直发的一行折叠

from tower_app.features.web.chat.mirror_history_edit import EDIT_CSS, EDIT_JS
from tower_app.features.web.chat.mirror_ui_edit_menu import EDIT_MENU_CSS, EDIT_MENU_JS

CSS += EDIT_CSS + EDIT_MENU_CSS
JS = JS.replace("window.towerReminderNavigate=", EDIT_JS + EDIT_MENU_JS + "window.towerReminderNavigate=", 1)
CSS = CSS + PEERMSG_CSS.replace("__COL__", COL)
JS = JS.replace("window.towerReminderNavigate=", PEERMSG_JS + SIDE_JS + "window.towerReminderNavigate=", 1)  # 功能格最后装：它要包在整条 Esc 链的最外面
CSS = CSS.replace("__COL__", COL)
CSS += SIDE_CSS
CSS += ROW_CSS  # 会话列表：未读点、空闲折叠

CSS += ("@media(max-width:600px),(pointer:coarse) and (max-width:899px){"
        ".say.multi{flex:none;flex-wrap:wrap;gap:4px 8px;margin-block:2px;padding:2px 0 0}"
        ".say.multi::before{display:none}"
        ".say.multi textarea{flex:0 0 100%;width:100%;min-height:36px;max-height:calc(var(--composer-limit,40vh) - 47px);overflow-y:auto;box-sizing:border-box;padding:4px 2px}"
        ".say.multi button[type=submit]{margin-left:auto}"
        "body.kb .say.multi~.stbar{white-space:nowrap;overflow-x:auto;flex:none}"
        "body.kb .cw:has(~.say.multi){container:editing / size;overflow:clip}"
        "@container editing (max-height:100px){.cw>.wl-w.wlw-rec,.cw>.latest,.cw>.qj{display:none!important}.cw>.chat{padding-block:2px}}}"
        "@media(pointer:coarse) and (min-width:601px) and (max-width:899px) and (orientation:landscape){"
        "body.kb:has(.say.multi):has(.wrap>.side)>.bar{width:300px}"
        "body.kb .wrap>.side+.main:has(.say.multi){margin-top:-46px}"
        "body.kb .say.multi textarea{max-height:calc(var(--composer-limit,40vh) - 60px)}}")

from tower_app.features.web.chat.mirror_ui_composer import COMPOSER_CSS, COMPOSER_JS  # 双端统一 Alma 融合双层卡片输入框
CSS += COMPOSER_CSS.replace("__COL__", COL)
JS = JS.replace("window.towerReminderNavigate=", COMPOSER_JS + "window.towerReminderNavigate=", 1)

_CSS_HEAD, _CSS_TAIL = CSS.split("/*__CHAT_CSS_SLOT__*/", 1)
_JS_HEAD, _JS_TAIL = JS.split("/*__CHAT_JS_SLOT__*/", 1)
CSS = _CSS_HEAD + _CSS_TAIL
JS = _JS_HEAD + _JS_TAIL
_CSS_CACHE, _JS_CACHE = {}, {}  # 给不给访客 -> (已启用插件, 拼好的整段)


def _assemble(hook, cache, head, tail, guest):
    """核心加上已启用插件的片段；按已启用插件集合缓存，关掉插件后刷新立即消失；任一插件本次出错时不缓存。guest：去掉说明里写了 guest:false 的插件。"""
    from tower_app.features.web.core import mirror_plugins as plugins
    key = tuple(p.id for p in plugins.ALL if plugins.on(p))
    got = cache.get(guest)
    if got and got[0] == key:
        return got[1]
    rows, ok = plugins.collect(hook)
    skip = {p.id for p in plugins.ALL if not p.guest} if guest else ()
    out = head + "".join(s for pid, s in rows if s and pid not in skip) + tail
    if ok:
        cache[guest] = (key, out)
    return out


def page_css(guest=False):
    """含当前已启用插件 chat.css 片段的完整样式。"""
    return _assemble("chat.css", _CSS_CACHE, _CSS_HEAD, _CSS_TAIL, guest)


def page_js(guest=False):
    """含当前已启用插件 chat.js 片段的完整脚本。"""
    return _assemble("chat.js", _JS_CACHE, _JS_HEAD, _JS_TAIL, guest)
