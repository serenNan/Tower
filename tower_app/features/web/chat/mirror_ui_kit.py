"""mirror_ui_kit.py — 对话页待接功能的样式件（只有 CSS，行为另做）：手机会话抽屉、活动行、停止按钮与确认、
截图缩略图与全屏查看。HTML 骨架见 design-spec.md；class 名是约定，别改。"""

KIT_CSS = """.sw{display:none;flex:1;min-width:0;align-items:center;justify-content:flex-start;gap:6px;min-height:44px;padding:0 8px;border:0;background:none;font-size:15.5px;font-weight:600}
.sw .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.swt{display:flex;flex-direction:column;min-width:0;text-align:left;line-height:1.25}.swt .sub{font-size:11.5px;font-weight:400;color:var(--mute)}.swt .sub:empty{display:none}.sw::after{content:"";flex:none;width:7px;height:7px;margin:-4px 0 0 2px;border:solid var(--faint);border-width:0 1.6px 1.6px 0;transform:rotate(45deg)}
.scrim{position:fixed;inset:0;z-index:40;background:rgba(0,0,0,.25);opacity:0;pointer-events:none;transition:opacity .2s}
@media (orientation:portrait),(max-width:820px){
body.sheet .scrim{opacity:1;pointer-events:auto}
.side{display:block!important;position:fixed;left:0;right:0;bottom:0;z-index:41;width:auto;max-height:82dvh;padding:6px 14px calc(18px + env(safe-area-inset-bottom));
border:0;border-radius:16px 16px 0 0;box-shadow:0 -8px 32px rgba(0,0,0,.14);transform:translateY(105%);visibility:hidden;transition:transform .28s cubic-bezier(.2,.8,.2,1),visibility 0s .28s}
body.sheet .side{transform:none;visibility:visible;transition:transform .28s cubic-bezier(.2,.8,.2,1)}
.side::before{content:"";display:block;width:38px;height:5px;margin:4px auto 12px;border-radius:3px;background:var(--line)}
body.home .side{position:static;transform:none;visibility:visible;max-height:none;flex:1;border-radius:0;box-shadow:none;padding-top:8px;transition:none}body.home .side::before,body.home .hint,body.home .scrim,body.home .main,body.home .sw::after{display:none}body.home .side{width:auto;flex:1}body.home .sw{pointer-events:none}
.side a{min-height:48px}.sw{display:flex}}
.act{display:flex;align-items:center;gap:8px;min-height:24px;margin:0 __COL__;padding:0 2px 4px;color:var(--mute);font:12.5px var(--mono);white-space:nowrap}
.act[hidden]{display:none}.act .ak{flex:none;font-family:var(--sans);font-size:13px}.act .av{min-width:0;overflow:hidden;text-overflow:ellipsis;font:12.5px var(--mono);color:var(--fg);background:none;padding:0}
.spin{flex:none;width:8px;height:8px;border-radius:50%;background:var(--run);animation:pulse 1.2s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:.25;transform:scale(.8)}50%{opacity:1;transform:scale(1.15)}}
.pill.stop{justify-content:center;width:30px;padding:0;border-radius:50%;background:var(--acc);color:var(--acc-fg);gap:6px}.pill.stop[hidden]{display:none}.pill.stop:hover{background:var(--acc)}
.pill.stop i{width:10px;height:10px;border-radius:2px;background:currentColor}.pill.stop span{display:none}
@media (min-width:821px) and (orientation:landscape){.pill.stop{width:auto;padding:0 12px;border-radius:999px;font-weight:600}.pill.stop span{display:inline}}
.cfm{margin:8px __COL__ 0;padding:16px;background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--sh)}.cfm[hidden]{display:none}
.cfm p{margin:0 0 4px;font-weight:600}.cfm small{display:block;color:var(--mute);margin-bottom:10px}
.cfm .row{display:flex;gap:8px}.cfm .row .ab{margin:0;justify-content:center;text-align:center;border:1px solid var(--line);border-radius:999px}.ab.danger{background:var(--old);color:var(--old-fg,#fff);font-weight:600}
.shots{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.in>.shots:first-child{margin-top:0}
.shot{display:block;max-width:min(100%,320px);border-radius:10px;overflow:hidden;border:1px solid var(--line);background:var(--sunk);line-height:0}
.shot img{--mh:240px;display:block;max-width:100%;max-height:var(--mh);width:min(var(--iw)*1px,var(--mh)*var(--iw)/var(--ih));height:auto;aspect-ratio:auto var(--iw)/var(--ih);object-fit:contain}
.me .shot{border-color:transparent}
.agt{align-self:flex-start;max-width:min(94%,680px)}.agc{display:block;padding:8px 12px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--fg);text-decoration:none;font-size:13.5px;line-height:1.45;overflow-wrap:anywhere}
a.agc{padding-right:28px;position:relative}a.agc::after{content:"›";position:absolute;right:12px;top:50%;transform:translateY(-52%);color:var(--faint);font-size:18px}a.agc:active{background:var(--sunk)}
@media (max-width:600px){.head .acts{gap:2px}.head .pill.ico{width:30px}.sw{gap:4px;padding:0 4px;overflow:hidden}.sw .nm{min-width:2em}:where(html:not(.mac-browser-open)){.head #docdir,.head #matbtn{display:none}}}"""
