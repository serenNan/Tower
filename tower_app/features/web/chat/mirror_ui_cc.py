"""mirror_ui_cc.py — 会话页「Claude 桌面端」配色覆盖层（色值取自 Claude.app 的设计 token）。
只覆盖 ui_theme 的 CSS 变量和「在等你」卡片，接在 mirror_ui_a 之后；退回需删 mirror_sessions_ui 里的 3 行引入（import、CSS 拼接、JS 注入）。
橙（--you / --acc）= 要你动手的东西；绿（--run）= 正在跑；蓝（--done / --oth）= 链接、已完成。"""

CSS = """/*CC*/:root{--bg:#faf9f6;--card:#fffdf9;--sunk:#f0eee5;--fg:#141413;--mute:#3d3d3a;--faint:#55534b;--line:#e6e4da;
--acc:#98401f;--acc-fg:#fff;--acc-soft:#f8e9e2;--me:#f0eee5;--peer:#faf9f6;--sel:#f0eee5;--side:#f0eee5;--code:#f4f2e9;--codeh:#ebe9df;
--run:#459315;--done:#1b67b2;--old:#b53333;--wait:#c6613f;--oth:#1b67b2;--idle:#b0aea5;--waitbg:#f8e9e2;
--you:#c6613f;--yousoft:#fff;--youline:#e8d9d2;--hotline:#e8c4be;
--hk:#b4236c;--hs:#8a6a00;--hf:#3d7a0e;--hn:#6b46c1;--hc:#83827d;--hb:#1b67b2;
--add-bg:#e4f0d8;--add-fg:#2f6a0e;--del-bg:#f7e1de;--del-fg:#b53333;--add-em:#c9e3b2;--del-em:#f0c0ba;--hunk:#eef2f8}
@media (prefers-color-scheme:dark){:root{--bg:#262624;--card:#2f2e2c;--sunk:#2f2e2c;--fg:#faf9f5;--mute:#c2c0b6;--faint:#b0aea5;--line:#3d3c3a;
--acc:#e5926f;--acc-fg:#191818;--acc-soft:#3a2a24;--me:#2f2e2c;--peer:#262624;--sel:#343333;--side:#191818;--code:#191818;--codeh:#2f2e2c;
--run:#65bb30;--done:#74abe2;--old:#dd5353;--wait:#d97757;--oth:#74abe2;--idle:#6f6e69;--waitbg:#35291f;
--you:#d97757;--yousoft:#30302e;--youline:#4a3b33;--hotline:#5a3434;
--hk:#f77eb0;--hs:#e6c76e;--hf:#a6d86a;--hn:#b9a0f5;--hc:#8a8a80;--hb:#74abe2;
--add-bg:#25351f;--add-fg:#8fd460;--del-bg:#3b2323;--del-fg:#f08a8a;--add-em:#35552a;--del-em:#6a2e2e;--hunk:#2a3140}}
.aw{border:1px solid var(--line);border-left:3px solid var(--you);background:var(--card);gap:4px}
.tn a[aria-current]{background:var(--card);color:var(--you);box-shadow:0 0 0 1px var(--line)}
.act:not([hidden]){padding:6px 12px;margin:4px __COL__ 2px;border:1px solid color-mix(in srgb,var(--run) 35%,var(--line));border-left:3px solid var(--run);border-radius:8px;background:color-mix(in srgb,var(--run) 8%,var(--card));color:var(--fg)}
.act .spin{width:auto;height:auto;border-radius:0;background:none;color:var(--run);font-size:15px;line-height:1}.act .spin::before{content:"✻"}
.act .ak{color:var(--fg);font-weight:600}
.act .at{flex:none;color:var(--mute)}
/* 终端细节：你的消息前缀 ❯（和输入框一致）；改文件时「● 改了 文件 / ⎿ 加了 N 行，删了 M 行 / 红绿 diff」默认露出 */
.chat .b.me::before{content:"❯";color:var(--faint);font-weight:400}
.eb{margin:4px 0 6px;font:calc(var(--fz)*.93)/1.5 var(--mono)}.eh{color:var(--mute)}.eh::before{content:"● ";color:var(--faint)}.eh b{color:var(--fg);font-weight:600}
.es{padding-left:18px;color:var(--faint)}.es::before{content:"⎿  "}
.eb .md{display:block;margin:2px 0 0 18px}
.tdl{padding-left:18px;color:var(--mute)}.tdl::before{content:"⎿";position:absolute;margin-left:-18px;color:var(--faint)}.tdl{position:relative}
.td{display:flex;gap:8px}.td i{font-style:normal;flex:none;color:var(--faint)}
.td.completed{color:var(--faint);text-decoration:line-through}.td.completed i{color:var(--run);text-decoration:none}
.td.in_progress{color:var(--fg);font-weight:600}.td.in_progress i{color:var(--you)}
/* 工具行和改动块的字号贴近正文；diff 里的代码按语法着色（关键字 / 字符串 / 数字 / 注释 / 函数名），改动行只靠底色区分增删 */
.tsum{font-size:calc(var(--fz)*.93)}.md{font-size:calc(var(--fz)*.85)}
.md .r.p span,.md .r.m span{color:var(--fg)}.md .r b{font-weight:400}
.md .r b.hl-k{color:var(--hk)}.md .r b.hl-s{color:var(--hs)}.md .r b.hl-f{color:var(--hf)}.md .r b.hl-n{color:var(--hn)}.md .r b.hl-c{color:var(--hc);font-style:italic}.md .r b.hl-b{color:var(--hb)}
/* 选项仿终端的选择列表：竖排、等宽、编号，推荐项前面是橙色 ❯，最后一项「回复…」的笔形图标在 mirror_ui_awcard */
.awbtn-row{display:block!important}.awbtn-controls{display:flex!important;flex-direction:column;align-items:stretch;gap:0;margin:4px 0 2px}
.awbtn-controls button{min-height:0;padding:3px 6px;border:0;border-radius:6px;background:none;color:var(--mute);font:13.5px/1.5 var(--mono);text-align:left;white-space:normal}
.awbtn-controls button::before{content:"\\00a0\\00a0" attr(data-k);color:var(--faint);white-space:pre}
.awbtn-controls button.rec{color:var(--you)}.awbtn-controls button.rec::before{content:"❯ " attr(data-k);color:var(--you)}
.awbtn-controls button:hover:not(:disabled){background:var(--sunk);color:var(--fg)}
.awbtn-controls button.awbtn-other::before{content:"\\00a0\\00a0";color:var(--faint)}.awbtn-controls button.awbtn-other{color:var(--faint)}
@media(max-width:600px){.awbtn-controls button{padding:7px 6px}}
/* 终端底部状态行：「N 个后台命令」+ 在跑的子任务列表（● main / ○ 子任务 描述），取代原来的子任务胶囊 */
.bgf{margin:0 __COL__ 2px;font:calc(var(--fz)*.8) var(--mono);color:var(--faint)}.bgf[hidden],.sublist[hidden]{display:none}
.sublist{margin:0 __COL__ calc(8px + env(safe-area-inset-bottom));font:calc(var(--fz)*.85)/1.6 var(--mono);color:var(--mute)}
.stbar,.bgf,.sublist{margin-bottom:2px}
.stbar:last-child,.stbar:has(+ .bgf[hidden] + .sublist[hidden]),.bgf:has(+ .sublist[hidden]),.sublist:not([hidden]){margin-bottom:calc(8px + env(safe-area-inset-bottom))}
.sublist .sr{display:flex;gap:8px}.sublist .sr i{font-style:normal;color:var(--fg)}.sublist .sr b{color:var(--fg);font-weight:600}
.sublist a,.sublist .sa{display:flex;gap:8px;align-items:baseline;color:var(--mute);text-decoration:none}
.sublist .dot{width:auto;height:auto;background:none!important;border-radius:0;color:var(--faint)}.sublist .dot::before{content:"○"}
.sublist .dot.run{color:var(--run)}.sublist .dot.run::before{content:"●"}
/* 有 runtime 图标时用真图标（空闲灰、在跑绿），盖掉上面的空心圆兜底 */
.sublist .dot[data-k]{width:16px;height:16px;background:currentColor!important;border-radius:0;align-self:center;-webkit-mask-size:contain;mask-size:contain;-webkit-mask-position:center;mask-position:center;-webkit-mask-repeat:no-repeat;mask-repeat:no-repeat;color:var(--faint)}
.sublist a:has(.dot[data-k]),.sublist .sa:has(.dot[data-k]){align-items:center}
.sublist .dot[data-k]::before{content:none}
.sublist .dot[data-k].run{color:var(--run)}
.sublist .tx{display:flex;gap:10px;min-width:0;flex:1}.sublist .nm{color:var(--fg);white-space:nowrap}.sublist .sm,.sublist small{color:var(--faint);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#subs{display:none!important}
/* 玻璃雾色：桌面左栏和手机列表共用一份，只在 --glass-fog 里改色。
   --glass-fog 不透明，垫在 .wrap 当静态背景；--glass-fog-m 半透明，直接画在抽屉/列表自己身上（尺寸天然对齐，无额外背景层）。 */
body:not(.emb):not(.nofl){--glass-fog:
radial-gradient(58% 34% at 18% 12%, rgba(214,205,187,.85) 0%, rgba(214,205,187,0) 70%),
radial-gradient(52% 30% at 84% 34%, rgba(196,187,167,.7) 0%, rgba(196,187,167,0) 72%),
radial-gradient(70% 40% at 30% 86%, rgba(206,197,178,.75) 0%, rgba(206,197,178,0) 74%),
linear-gradient(172deg,#f1eee5 0%,#e9e5d9 30%,#ddd7c8 62%,#cfc8b6 100%);
--glass-fog-m:
radial-gradient(84% 30% at 16% 8%, rgba(255,252,242,.72) 0%, rgba(255,252,242,0) 72%),
radial-gradient(76% 28% at 88% 30%, rgba(240,232,212,.58) 0%, rgba(240,232,212,0) 74%),
radial-gradient(96% 34% at 30% 78%, rgba(246,239,222,.62) 0%, rgba(246,239,222,0) 76%),
linear-gradient(172deg,rgba(241,238,229,.66) 0%,rgba(233,229,217,.58) 42%,rgba(215,208,190,.52) 100%)}
@media (prefers-color-scheme:dark){body:not(.emb):not(.nofl){--glass-fog:
radial-gradient(58% 34% at 16% 10%, rgba(74,71,64,.9) 0%, rgba(74,71,64,0) 70%),
radial-gradient(52% 30% at 86% 36%, rgba(38,36,33,.9) 0%, rgba(38,36,33,0) 72%),
radial-gradient(70% 42% at 26% 88%, rgba(58,55,49,.8) 0%, rgba(58,55,49,0) 74%),
linear-gradient(172deg,#302f2c 0%,#272624 34%,#1f1e1c 66%,#171716 100%);
--glass-fog-m:
radial-gradient(84% 30% at 14% 8%, rgba(58,55,50,.62) 0%, rgba(58,55,50,0) 72%),
radial-gradient(76% 28% at 88% 32%, rgba(28,27,25,.66) 0%, rgba(28,27,25,0) 74%),
radial-gradient(96% 34% at 28% 80%, rgba(46,44,40,.60) 0%, rgba(46,44,40,0) 76%),
linear-gradient(172deg,rgba(48,47,44,.62) 0%,rgba(38,37,35,.56) 42%,rgba(23,23,22,.50) 100%)}}
/* 桌面侧栏玻璃：侧栏背后一层静态雾渐变（垫在 .wrap 上，尺寸与 .side 同宽）+ 侧栏自身单层 backdrop-filter。
   不新增 DOM、不做动画；雾层只铺左列，正文区仍走 body 底色。
   /s 的 body 是 home tn-pad，故这里不排除 .home；列表页 .main 是 display:none，左栏照样是 .wrap>ul.side。
   / 没有 .wrap:has(>.side)，命中不了，路由行为不变。
   所有玻璃选择器都带 :not(.emb):not(.nofl)：嵌入面板（EMBED_CSS 藏 .side）和用户折叠左栏（nofl）只是 display:none，
   :has(>.side) 照样成立，不排除就会在正文左侧留一条雾带。 */
@media (min-width:821px) and (orientation:landscape){
body:not(.emb):not(.nofl) .wrap:has(>.side){background-repeat:no-repeat;background-position:left top;background-size:var(--left-size,300px) 100%;
background-image:var(--glass-fog)}
body:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background:color-mix(in srgb,var(--side) 56%,transparent);
-webkit-backdrop-filter:blur(10px) saturate(118%);backdrop-filter:blur(10px) saturate(118%);
border-right:1px solid color-mix(in srgb,var(--fg) 10%,transparent);box-shadow:inset -1px 0 0 color-mix(in srgb,#fff 8%,transparent)}
/* 降级：减少透明度或不支持 backdrop-filter → 回实色（含边缘回原 var(--line)，不留半透明边），雾层一并撤掉。
   必须留在本断点内：写到断点外会无条件 box-shadow:none，把手机抽屉的抬升阴影一起削掉。 */
@media (prefers-reduced-transparency:reduce){
body:not(.emb):not(.nofl) .wrap:has(>.side){background-image:none}
body:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background:var(--side);-webkit-backdrop-filter:none;backdrop-filter:none;border-right:1px solid var(--line);box-shadow:none}}
@supports not ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){
body:not(.emb):not(.nofl) .wrap:has(>.side){background-image:none}
body:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background:var(--side);-webkit-backdrop-filter:none;backdrop-filter:none;border-right:1px solid var(--line);box-shadow:none}}
}
/* 手机玻璃：只在两处生效，其余状态一律不匹配，关闭态不留雾层也不加滤镜。
   ① body.sheet：会话抽屉打开态。半透明雾渐直接画在 .side 自己的背景上（不再往 .wrap 贴一层）：
      .side 手机是 position:fixed 且高度随内容变（max-height:82dvh），外挂背景层没法跟它对齐，画在自己身上则天然严丝合缝。
      ::before 手柄、scrim(z40)、drawer(z41) 都不动；滤镜只给 .side 一层，不给全屏容器，衬底内容不卡。
   ② body.home：/s 列表页（手机没有抽屉可开），同色系铺满，列表自身半透明。
      这里不加 backdrop-filter：home 态 .side 是铺满全屏的 static 元素，滤镜就等于给整页做一层，属于要避开的全屏卡顿源；
      半透明雾渐本身就能和实色分开，够用。
   降级块只回实色和清滤镜，不写 box-shadow —— 抽屉的抬升阴影在 mirror_ui_kit 里，不能被这里削掉。 */
@media (orientation:portrait),(max-width:820px){
body.sheet:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background-color:transparent;background-image:var(--glass-fog-m);
background-repeat:no-repeat;background-position:left bottom;background-size:100% 100%;
-webkit-backdrop-filter:blur(14px) saturate(120%);backdrop-filter:blur(14px) saturate(120%)}
body.home:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background-color:transparent;background-image:var(--glass-fog-m);
background-repeat:no-repeat;background-position:left top;background-size:100% 100%}
@media (prefers-reduced-transparency:reduce){
body.sheet:not(.emb):not(.nofl) .wrap:has(>.side)>.side,body.home:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background-color:var(--side);background-image:none;-webkit-backdrop-filter:none;backdrop-filter:none}}
@supports not ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){
body.sheet:not(.emb):not(.nofl) .wrap:has(>.side)>.side,body.home:not(.emb):not(.nofl) .wrap:has(>.side)>.side{background-color:var(--side);background-image:none;-webkit-backdrop-filter:none;backdrop-filter:none}}
}
/* 手机：Git 状态行、后台命令行、子任务列表都与输入区左右对齐；Git 行只占一行，长项目名、长分支名收成省略号，改动数总看得全。
   一行都没有时（不在 Git 里的会话），输入框自己离屏幕底边留一点。 */
@media(max-width:899px){html[data-tabs] body .say{margin-bottom:2px}
html[data-tabs] body .say:not(:has(~:is(.stbar,.bgf,.sublist):not([hidden]))){margin-bottom:calc(8px + env(safe-area-inset-bottom))}
html[data-tabs] body .stbar{display:flex;white-space:nowrap;overflow:hidden}html[data-tabs] body .stbar>*{flex:none}html[data-tabs] body .stbar>:is(.pj,.br){overflow:hidden;text-overflow:ellipsis}
html[data-tabs] body .stbar>.pj{max-width:30%;margin-right:1ch}html[data-tabs] body .stbar>.br{flex:0 1 auto;min-width:0}html[data-tabs] body .stbar>:is(.a,.x){margin-left:1ch}}
@media(max-width:600px),(pointer:coarse) and (max-width:899px){body.kb .sublist:not([hidden]){display:flex;flex-wrap:nowrap;gap:14px;overflow-x:auto;-webkit-overflow-scrolling:touch;white-space:nowrap;margin-bottom:2px}body.kb .sublist .sr{flex:none}body.kb .sublist a,body.kb .sublist .sa{flex:none;white-space:nowrap}body.kb .sublist .sm,body.kb .sublist small{display:none}}
"""

# 运行中那行（输入框上方）末尾补「已 N 分钟」：从你最后一条消息的时刻（气泡只有 HH:MM）算起，满 1 分钟才显示
JS = r"""hooks.push(function(d){var a=$("act");if(!a||a.hidden)return;var e=a.querySelector(".at");if(!e){e=document.createElement("span");e.className="at";a.appendChild(e)}
var m=c?c.querySelectorAll(".b.me[data-t]"):[],r=m.length&&/^(\d\d):(\d\d)$/.exec(m[m.length-1].dataset.t),n=new Date(),s=r?n.getHours()*60+n.getMinutes()-(+r[1]*60+ +r[2]):0;if(r&&s<0)s+=1440;
e.textContent=s>=1?"· 已 "+s+" 分钟":""});
hooks.push(function(d){var s=$("stbar");if(!s)return;var f=$("bgf"),l=$("sublist");
if(!f){f=document.createElement("div");f.id="bgf";f.className="bgf";l=document.createElement("div");l.id="sublist";l.className="sublist";s.after(f);f.after(l)}
var b=d.bgfoot,p=[];if(b&&b.shells)p.push(b.shells+" 个后台命令");
f.hidden=!p.length;f.textContent=p.join(" · ");var on=d.subs&&d.subs.list;l.hidden=!on;if(on)l.innerHTML='<div class="sr"><i>●</i><b>main</b></div>'+d.subs.list});
"""
