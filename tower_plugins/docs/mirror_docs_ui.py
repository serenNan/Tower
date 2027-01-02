"""mirror_docs_ui.py — 讲解页目录（/docs）的样式；脚本在 mirror_docs_js。照 #8 设计稿 C2：第一层大卡 + 会话行 + 历史 + 资料柜，
点会话进阅读视图（手机全屏、iPad 横屏左列表右阅读区）。颜色全用 ui_theme token。"""
from tower_plugins.docs.mirror_annot import CSS as ANNOT_CSS, JS as ANNOT_JS
from tower_app.features.web.chat.mirror_decide import CSS as DECIDE_CSS, JS as DECIDE_JS
from tower_plugins.docs.mirror_docs_find import CSS as FIND_CSS
from tower_plugins.docs.mirror_docs_js import JS as DOCS_JS
from tower_app.features.sessions.launch.mirror_macbtn import CSS as MAC_CSS
from tower_app.features.web.core.mirror_nav import CSS as NAV_CSS
from tower_app.features.web.core.ui_theme import TOKENS

JS = ANNOT_JS + DECIDE_JS + DOCS_JS  # 给 mirror_docs_view 用：批注脚本先定义 window.Annot，阅读视图脚本在 iframe load 后调它
CSS = TOKENS + NAV_CSS + MAC_CSS + ANNOT_CSS + DECIDE_CSS + """html{overflow-x:hidden}body{overflow-x:clip}button{font:inherit;color:inherit;cursor:pointer}[hidden]{display:none!important}
.bar{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:4px;min-height:calc(52px + env(safe-area-inset-top));padding:env(safe-area-inset-top) 12px 0 16px;background:var(--bg);border-bottom:1px solid var(--line)}
.ttl{flex:1;font:600 18px/1 var(--sans)}.ibtn{display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;border:0;border-radius:50%;background:none;color:var(--mute)}.ibtn:active{background:var(--sunk)}
.wrap{display:block}.list{padding-bottom:24px}.rd{display:none}
.sum{padding:12px 16px 2px;font-size:13.5px;color:var(--mute)}.sum b{color:var(--fg)}.sum .r b{color:var(--old)}
.sec{display:flex;align-items:baseline;gap:6px;margin:16px 16px 6px;font-size:12px;font-weight:600;color:var(--faint);letter-spacing:.06em}.sec span{margin-left:auto;font-weight:400}.sec.you{color:var(--you)}
.picks{display:grid;gap:8px;padding:0 12px}.pick{display:block;padding:12px 14px;border-radius:var(--r-lg);background:var(--yousoft);border:1px solid var(--youline);cursor:pointer;min-width:0}
.pick.k-q1,.pick.k-block{background:var(--acc-soft);border-color:var(--hotline)}.pick.sel{box-shadow:0 0 0 2px var(--you)}.pick.k-q1.sel,.pick.k-block.sel{box-shadow:0 0 0 2px var(--old)}
.pick .ph{display:flex;align-items:center;gap:7px;font-size:12.5px;color:var(--mute);font-weight:600;min-width:0}.pick .ph .nm{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pick h3{display:flex;align-items:center;gap:7px;margin:7px 0 3px;font-size:17px;line-height:1.3}.pick p{margin:0;font-size:13.5px;color:var(--mute);line-height:1.45}
.pick .pf{display:flex;align-items:center;gap:6px;margin-top:8px;font-size:12px;color:var(--faint)}.pick .pf .pn{margin-left:auto;font-weight:700;color:var(--fg)}
.bd{margin-left:auto;flex:none;display:inline-flex;align-items:center;height:22px;padding:0 8px;border-radius:11px;font-size:12px;font-weight:600;white-space:nowrap;color:var(--you);border:1px solid var(--youline);background:var(--yousoft)}.bd.hot{background:var(--old);border-color:var(--old);color:var(--old-fg,#fff)}
.tg{flex:none;display:inline-flex;align-items:center;height:19px;padding:0 6px;border-radius:var(--r-sm);font-size:11px;font-weight:700;white-space:nowrap;border:1px solid var(--line);color:var(--mute);background:var(--card)}
.tg.x{color:var(--you);border-color:var(--youline);background:var(--yousoft)}.tg.a{color:var(--done);border-color:color-mix(in srgb,var(--done) 35%,transparent)}
.tg.q{color:var(--run);border-color:color-mix(in srgb,var(--run) 35%,transparent)}.tg.f{color:#7c3aed;border-color:color-mix(in srgb,#7c3aed 35%,transparent)}.tg.p{color:#0e7490;border-color:color-mix(in srgb,#0e7490 35%,transparent)}
.nd{flex:none;width:8px;height:8px;border-radius:50%;background:var(--old)}.tm{flex:none;font-size:12px;color:var(--faint);font-variant-numeric:tabular-nums;white-space:nowrap}
.row{position:relative;display:grid;grid-template-columns:14px minmax(0,1fr) auto;align-items:center;column-gap:10px;padding:10px 16px;cursor:pointer}.row::after{content:"";position:absolute;left:40px;right:0;bottom:0;border-bottom:1px solid var(--line)}
.row.sel{background:var(--sunk)}.sd{width:9px;height:9px;border-radius:50%;background:var(--idle)}.sd.k-q1,.sd.k-block{background:var(--old)}.sd.k-you{background:var(--you)}.sd.k-run{background:var(--run)}
.row .l1{display:flex;align-items:baseline;gap:6px;min-width:0}.row .l1 b{min-width:0;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.row .l1 small{flex:none;font-size:12px;color:var(--faint)}
.row .l2{display:flex;align-items:center;gap:6px;margin-top:3px;font-size:13.5px;min-width:0;color:var(--faint)}.row .l2 .tt{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.row .l2.un .tt{color:var(--fg);font-weight:700}
.cnt{display:inline-flex;align-items:center;height:22px;padding:0 8px;border-radius:11px;background:var(--sunk);color:var(--mute);font-size:12px;font-weight:700;white-space:nowrap}.cnt.has{background:var(--old);color:var(--old-fg,#fff)}
.more{margin:16px 16px 0;padding:12px 14px;border:1px solid var(--line);border-radius:var(--r-lg);display:flex;align-items:center;cursor:pointer;background:var(--card)}.more b{flex:1}.more small{color:var(--faint)}
.nodoc{margin:12px 16px 0;font-size:12.5px;color:var(--faint)}.cab{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:12px 16px 0;font-size:13px;color:var(--mute)}
.cab button{display:inline-flex;align-items:center;gap:5px;height:32px;padding:0 12px;border:0;border-radius:999px;background:var(--sunk);font-weight:600}.cab small{color:var(--faint);font-weight:500}
.hh{display:flex;align-items:center;gap:6px;min-height:48px;padding:0 8px;border-bottom:1px solid var(--line);font-weight:700}.hh .bk{margin-right:2px}
input.q{display:block;box-sizing:border-box;width:calc(100% - 24px);margin:10px 12px 0;min-height:38px;border:0;border-radius:var(--r);background:var(--sunk);padding:8px 12px;outline:0;font-size:16px;color:var(--fg)}
.hg{margin:14px 16px 6px;font-size:12px;font-weight:600;color:var(--faint)}.hl{list-style:none;margin:0 12px;padding:0;border:1px solid var(--line);border-radius:var(--r-lg);overflow:hidden}
.hl li{display:flex;align-items:center;gap:8px;padding:10px 12px;font-size:13.5px;cursor:pointer}.hl li+li{border-top:1px solid var(--line)}.hl .tt{flex:1;min-width:0;overflow-wrap:anywhere}
.none{padding:30px 16px;color:var(--mute);text-align:center}
.pick>small,.tt>small,.tab span>small,.sheet li b>small{display:block;font-weight:400;white-space:normal;overflow-wrap:anywhere}
.rbar{display:flex;align-items:center;gap:4px;height:46px;padding:0 6px;border-bottom:1px solid var(--line)}.rbar .rt{flex:1;min-width:0;font-size:14.5px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rbar>.ibtn,.rbar>.bk,.ih>.ibtn{flex:none}.rbar .tocb{white-space:nowrap}
.pos{flex:none;height:30px;padding:0 10px;border-radius:999px;border:1px solid var(--line);background:var(--card);font-size:12.5px;font-weight:700}
.ih,.tabs{display:none}.meta{display:flex;align-items:center;flex-wrap:wrap;gap:6px;padding:8px 16px;font-size:12.5px;color:var(--mute)}
.meta .rep{display:inline-flex;align-items:center;gap:4px;height:22px;padding:0 8px;border-radius:var(--r-sm);background:var(--sunk);font-size:12px}.meta .rep b{color:var(--fg)}
.fr{flex:1;min-height:0;width:100%;border:0;background:var(--bg)}.rcol{display:flex;flex-direction:column;flex:1;min-width:0;min-height:0}
.fr.ld{position:fixed;left:0;top:0;width:100%;height:100%;visibility:hidden;pointer-events:none}.rcol.ld::before{content:"";position:absolute;left:0;top:0;height:2px;width:40%;background:var(--you);animation:ldbar 1s var(--soft-wait) ease-in-out infinite backwards;z-index:3}.rcol{position:relative}@keyframes ldbar{0%{margin-left:-40%}100%{margin-left:100%}}
.toc{display:none}.toc a{display:block;padding:6px 8px;border-radius:var(--r-sm);color:var(--mute);font-size:13px;line-height:1.4;text-decoration:none;overflow-wrap:anywhere}.toc a.on{background:var(--sunk);color:var(--fg);font-weight:700}
.abar{display:flex;align-items:center;gap:6px;padding:8px 10px calc(8px + env(safe-area-inset-bottom));border-top:1px solid var(--line);background:var(--bg)}.abar .sp{flex:1}
.abar button,.abar a{display:inline-flex;align-items:center;justify-content:center;height:40px;padding:0 14px;border-radius:999px;border:1px solid var(--line);background:var(--card);font-size:14px;font-weight:600;text-decoration:none;color:var(--fg);white-space:nowrap}
.abar button:disabled{opacity:.35}.abar .nu{border-color:var(--you);color:var(--you);font-weight:700}.abar .decide,.ih .decide{border:0;background:var(--you);color:var(--you-fg,#fff);font-weight:800;padding:0 18px}.decide.hot{background:var(--old);color:var(--old-fg,#fff)}
.scrim{position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.36)}.sheet{position:fixed;left:0;right:0;bottom:0;z-index:51;max-height:78vh;overflow:auto;background:var(--bg);border-radius:18px 18px 0 0;padding:10px 0 calc(14px + env(safe-area-inset-bottom))}
.sheet h4{margin:0 16px 6px;font-size:15px}.sheet li{display:flex;align-items:center;gap:7px;padding:11px 16px;border-top:1px solid var(--line);list-style:none;cursor:pointer}.sheet li.cur{background:var(--sunk)}.sheet ul{margin:0;padding:0}.sheet li b{flex:1;min-width:0;font-size:14.5px}
body.reading .list,body.reading>.bar{display:none}body.reading .rd{display:flex;flex-direction:column;position:fixed;inset:0;z-index:20;background:var(--bg);padding-top:env(safe-area-inset-top)}body.reading .tn{display:none}body.reading{padding-bottom:0}
@media (min-width:900px){.wrap{display:grid;grid-template-columns:calc(var(--fz, 16px) * 19) minmax(0,1fr);height:calc(100dvh - 53px)}.list{overflow:auto;border-right:1px solid var(--line)}
.rd{display:flex;overflow:hidden;min-width:0}body.reading .list,body.reading>.bar{display:block}body.reading>.bar{display:flex}body.reading .rd{position:static;padding:0;inset:auto;flex-direction:row}body.reading .tn{display:flex}
.rbar,.abar{display:none}.hh .bk{display:inline-flex;min-width:34px;height:34px;border-radius:8px}.hh .bk:hover{background:var(--sunk)}
.ih{display:flex;align-items:center;gap:10px;padding:10px 18px;border-bottom:1px solid var(--line)}.ih>div{flex:1;min-width:0}.ih b{display:block;font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ih small{color:var(--mute);font-size:12.5px}
.ih a{display:inline-flex;align-items:center;height:34px;padding:0 14px;border-radius:999px;border:1px solid var(--line);background:var(--card);font-size:13.5px;font-weight:600;text-decoration:none;color:var(--fg)}
.tabs{display:flex;gap:2px;padding:0 12px;border-bottom:1px solid var(--line);overflow-x:auto;scrollbar-width:none}
.tab{flex:none;display:inline-flex;align-items:center;gap:6px;max-width:210px;min-height:42px;padding:4px 12px;border:0;border-bottom:2.5px solid transparent;background:none;font-size:13.5px;color:var(--mute)}
.tab span{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.tab.on{border-bottom-color:var(--fg);color:var(--fg);font-weight:700}.meta{padding:8px 24px}}
@media (min-width:1264px){.toc.on{display:flex;flex-direction:column;flex:none;order:2;width:210px;min-height:0;border-left:1px solid var(--line);padding:10px 6px}.tocb{display:none!important}
.rcol>.ih,.rcol>.tabs,.rcol>.meta,.rcol>.fr{max-width:860px;width:100%;margin-left:auto;margin-right:auto}
.toc.on.cl{width:42px;padding:10px 4px}.toc.cl .tcl,.toc.cl .tcx b,.toc.cl .tcx i{display:none}
.tcx{display:flex;align-items:center;gap:8px;width:100%;flex:none;margin-bottom:6px;padding:6px 8px;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);font:inherit;font-size:13px;font-weight:600;cursor:pointer}.tcx:hover{background:var(--sunk);color:var(--fg)}
.tcx svg{flex:none;width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round}.tcx b{flex:1;text-align:left;font-weight:600}.tcx i{font-style:normal;font-size:1.15em;line-height:1}.toc.cl .tcx{justify-content:center;padding:6px 0}
.tcl{flex:1;min-height:0;overflow:auto}.tcg{position:relative}.tcc{display:none}.tcg.open>.tcc{display:block}.tcg>.tcp{padding-left:24px}.tcr{font-weight:600;color:var(--fg)}
.tcw{position:absolute;left:0;top:3px;width:24px;height:28px;border:0;background:none;color:var(--faint);cursor:pointer;font-size:.8em;line-height:1;transition:transform .15s}.tcw:hover{color:var(--fg)}.tcg.open>.tcw{transform:rotate(90deg)}.toc .tcs{padding-left:34px;font-size:.93em}}"""

# 宽屏（>=900px）字号阶梯，和看板/公司页同一套：--fz 随视口 15px 到 17px（再乘 --ui），标题 1.25 / 卡片主标题 1.1 / 正文 1 / 次要 .85 / 小字 .78；手机不动
WIDE = """@media (min-width:900px){
body{font-size:var(--fz)}.bar{min-height:calc(var(--fz) * 3.4)}.ttl{font-size:calc(var(--fz) * 1.25)}
.wrap{grid-template-columns:calc(var(--fz) * 19) minmax(0,1fr);height:calc(100dvh - var(--fz) * 3.4 - 1px)}
.sum{padding:14px 18px 2px;font-size:var(--fz)}.sec{margin:18px 18px 8px;font-size:calc(var(--fz) * .85)}.picks{padding:0 14px;gap:10px}
.pick{padding:14px 16px}.pick .ph{font-size:calc(var(--fz) * .85)}.pick h3{margin:8px 0 4px;font-size:calc(var(--fz) * 1.1)}.pick p{font-size:var(--fz)}.pick .pf{margin-top:10px;font-size:calc(var(--fz) * .85)}
.bd{height:auto;padding:2px 9px;font-size:calc(var(--fz) * .85)}.tg{height:auto;padding:1px 7px;font-size:calc(var(--fz) * .78)}.tm{font-size:calc(var(--fz) * .85)}
.row{padding:11px 18px}.row .l1 b{font-size:var(--fz)}.row .l1 small{font-size:calc(var(--fz) * .85)}.row .l2{font-size:calc(var(--fz) * .85)}.cnt{height:auto;padding:2px 9px;font-size:calc(var(--fz) * .85)}
.nodoc{font-size:calc(var(--fz) * .85)}.cab{font-size:calc(var(--fz) * .85)}.hg{font-size:calc(var(--fz) * .85)}.hl li{font-size:var(--fz)}input.q{font-size:var(--fz)}
.ih{padding:12px 24px}.ih b{font-size:calc(var(--fz) * 1.1)}.ih small{font-size:calc(var(--fz) * .85)}.ih a{height:auto;padding:6px 16px;font-size:calc(var(--fz) * .85)}
.tab{min-height:calc(var(--fz) * 2.8);font-size:var(--fz)}.meta{font-size:calc(var(--fz) * .85)}.meta .rep{height:auto;font-size:calc(var(--fz) * .78)}
.toc a,.tcx{font-size:calc(var(--fz) * .85)}.dc-card,.dc-q b,.dc-full{font-size:var(--fz)}.dc-hd b{font-size:var(--fz)}.dc-sm,.dc-hd em{font-size:calc(var(--fz) * .85)}.dc-st{font-size:calc(var(--fz) * .78)}.dc-o,.dc-re{font-size:calc(var(--fz) * .9)}}"""
CSS += WIDE

# 阅读器小修：手机阅读态把浮着的番茄钟 / 待你指示圆钮下移到顶栏下面，免得压住顶栏右侧的「目录」「查找」；新版提示条；手机把修改时间并进副行
READER = """@media (max-width:899px){body.reading .tn-pomo[data-host="float"],body.reading .wlg[data-at="float"]{top:calc(env(safe-area-inset-top) + 50px)!important}}
@media (max-width:899px){body.reading:has(#fnd:not([hidden])) :is(.tn-pomo,.wlg){display:none!important}}
.nv{display:flex;align-items:center;gap:8px;padding:7px 16px;border-bottom:1px solid var(--youline);background:var(--yousoft);font-size:13px}.nv b{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.nv button{flex:none;margin-left:auto;height:30px;padding:0 12px;border:0;border-radius:999px;background:var(--you);color:var(--you-fg,#fff);font-weight:700}
.pinl li.sel{background:var(--sunk);box-shadow:inset 3px 0 0 var(--you)}.nonew{margin:8px 16px 4px;color:var(--mute);font-size:13px}.dyarch{display:block;width:calc(100% - 24px);margin:16px 12px;padding:12px 14px;border:1px solid var(--line);border-radius:var(--r);background:var(--card,transparent);color:var(--fg);font:inherit;font-size:14px;font-weight:600;text-align:left;cursor:pointer}.dyarch:hover{background:var(--sunk)}.pin-empty{margin:8px 12px 4px;padding:16px 14px;border:1px dashed var(--line);border-radius:var(--r-lg);color:var(--mute);font-size:13px;line-height:1.5}
.miss{flex:none;display:inline-flex;align-items:center;height:19px;padding:0 6px;border-radius:5px;font-size:11px;font-weight:700;color:var(--old);border:1px solid var(--hotline);background:var(--acc-soft)}
.unpin{flex:none;height:26px;padding:0 8px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--mute);font-size:12px;font-weight:600;transition:opacity .12s}
.unpin:hover,.unpin.arm{border-color:var(--old);color:var(--old)}.unpin.arm{background:var(--acc-soft);font-weight:700}
@media (hover:hover){.pinl li .unpin{opacity:0}.pinl li:hover .unpin,.pinl li:focus-within .unpin,.pinl li .unpin.arm{opacity:1}}
.dytog{margin-left:auto;border:0;background:none;padding:2px 6px;border-radius:6px;color:var(--you);font-size:12px;font-weight:600}.dytog:hover{background:var(--yousoft)}
@media(pointer:coarse){.unpin,.dytog{position:relative}.unpin:after,.dytog:after{content:"";position:absolute;inset:-8px -4px}}
@media (min-width:900px){.meta .st{display:none}}"""
CSS += READER + FIND_CSS
