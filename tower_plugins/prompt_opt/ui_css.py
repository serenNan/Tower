"""ui_css.py — 指令润色插件样式（方案 C：全输入框语音同款四色流光呼吸动效 + 星标自动开关点 + 高亮撤销胶囊）。"""

CSS = """@keyframes po-spin{to{transform:rotate(360deg)}}
@keyframes po-orbit{to{transform:rotate(1turn)}}
@keyframes po-breathe{0%,100%{opacity:.56}50%{opacity:.92}}
@keyframes po-done-bloom{0%{opacity:0;transform:scale(.993)}24%{opacity:.95;transform:scale(1)}100%{opacity:0;transform:scale(1.01)}}
@keyframes po-send-pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.78;transform:scale(.95)}}
.say .po-btn{position:relative;flex:none;order:3;display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;margin:0;padding:0;border:1px solid transparent;border-radius:var(--r-sm);background:transparent;color:var(--mute);cursor:pointer;transition:background-color .12s,color .12s,border-color .12s;align-self:center}
.say .po-btn svg{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
.say .po-btn:hover:not(:disabled){background:var(--sel);color:var(--fg)}
.say .po-btn:focus-visible{outline:2px solid var(--fg);outline-offset:1px}
.say .po-btn:disabled{opacity:.38;cursor:default}
.say .po-btn.auto-on::after{content:"";position:absolute;top:5px;right:5px;width:5px;height:5px;border-radius:50%;background:var(--ball-2,var(--acc));pointer-events:none;opacity:.85}
.say .po-btn.busy{background:var(--sunk);color:var(--fg);border-color:var(--line);cursor:pointer;opacity:1}
.say .po-btn.busy svg{animation:po-spin .9s linear infinite}
.say .po-undo{flex:none;order:3;display:inline-flex;align-items:center;justify-content:center;gap:4px;width:auto;height:30px;margin:0;padding:0 9px;border:1px solid color-mix(in srgb,var(--ball-2,var(--acc)) 45%,var(--line));border-radius:var(--r-sm);background:color-mix(in srgb,var(--ball-2,var(--acc)) 12%,var(--sunk));color:var(--fg);font:500 var(--fz-xs)/1 var(--sans);white-space:nowrap;cursor:pointer;align-self:center;transition:background-color .12s,border-color .12s}
.say .po-undo[hidden]{display:none!important}
.say .po-undo svg{width:13px;height:13px;flex:none;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.say .po-undo:hover{background:color-mix(in srgb,var(--ball-2,var(--acc)) 20%,var(--sunk))}
/* ---- 语音助手同款全输入框柔光呼吸/流动光晕（纯 GPU 合成层，零布局抖动） ---- */
#say.st-say-main :is(.po-halo,.po-ring,.po-btn,.po-undo){display:none!important}
#say:not(.st-say-main){position:relative}
#say:not(.st-say-main) .po-halo{position:absolute;inset:0;border-radius:16px;background:transparent;pointer-events:none;opacity:0;z-index:2;transition:opacity .26s ease;
  box-shadow:-10px 4px 26px color-mix(in srgb,var(--ball-3) 36%,transparent),
             10px -4px 28px color-mix(in srgb,var(--ball-2) 40%,transparent),
             0 0 22px color-mix(in srgb,var(--ball-1) 28%,transparent)}
#say:not(.st-say-main) .po-ring{position:absolute;inset:-1.5px;border-radius:17.5px;padding:2px;pointer-events:none;opacity:0;z-index:3;overflow:hidden;transition:opacity .24s ease;
  -webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;
  mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);mask-composite:exclude}
#say:not(.st-say-main) .po-ring::before{content:"";position:absolute;left:50%;top:50%;width:160%;aspect-ratio:1;margin-left:-80%;margin-top:-80%;
  background:conic-gradient(from 0deg,var(--ball-3),var(--ball-1),var(--ball-2),var(--ball-4),var(--ball-1),var(--ball-3))}
#say:not(.st-say-main).po-polishing,#say:not(.st-say-main).po-polishing:focus-within{border-color:transparent;box-shadow:0 4px 24px color-mix(in srgb,var(--ball-2) 22%,transparent),0 0 0 1px color-mix(in srgb,var(--ball-1) 24%,transparent)}
#say:not(.st-say-main).po-polishing .po-halo{opacity:.88;animation:po-breathe 2.2s ease-in-out infinite}
#say:not(.st-say-main).po-polishing .po-ring{opacity:1}
#say:not(.st-say-main).po-polishing .po-ring::before{animation:po-orbit 3.2s linear infinite}
#say:not(.st-say-main).po-done .po-halo{opacity:0;animation:po-done-bloom .85s ease-out forwards}
#say:not(.st-say-main).po-done .po-ring{opacity:0;animation:po-done-bloom .78s ease-out forwards}
#say:not(.st-say-main).po-done .po-ring::before{animation:po-orbit 3.2s linear infinite}
#say:not(.st-say-main).po-send-wait button[type=submit]{animation:po-send-pulse 1.1s ease-in-out infinite;box-shadow:0 0 0 2px color-mix(in srgb,var(--ball-2) 44%,transparent)}
#say:not(.st-say-main) .po-undo{order:4;align-self:center;height:28px;padding:0 9px;border-radius:8px;font-size:12px;border:1px solid color-mix(in srgb,var(--ball-2,var(--acc)) 45%,var(--line));background:color-mix(in srgb,var(--ball-2,var(--acc)) 12%,var(--sunk));color:var(--fg)}
#say:not(.st-say-main) .po-undo:hover{background:color-mix(in srgb,var(--ball-2,var(--acc)) 20%,var(--sunk))}
#say:not(.st-say-main) .po-btn{order:5;align-self:center;width:32px;height:32px;border-radius:8px;border:0;background:transparent;color:var(--mute)}
#say:not(.st-say-main) .po-btn:hover:not(:disabled){background:var(--sunk);color:var(--fg)}
#say:not(.st-say-main) .po-btn.busy{background:var(--sunk);color:var(--fg);border:1px solid var(--line);cursor:pointer;opacity:1}
@media (prefers-reduced-motion:reduce){
#say:not(.st-say-main) .po-ring::before,#say:not(.st-say-main).po-polishing .po-halo,#say:not(.st-say-main).po-done .po-halo,#say:not(.st-say-main).po-done .po-ring,#say:not(.st-say-main).po-send-wait button[type=submit]{animation:none!important}
#say:not(.st-say-main).po-polishing .po-halo{opacity:.55}}
@media (max-width:899px),(pointer:coarse){
.say .po-btn{width:40px;height:40px;border-radius:10px}
.say .po-btn svg{width:18px;height:18px}
.say .po-undo{height:40px;padding:0 11px;font-size:var(--fz-s);border-radius:10px}
.say .po-undo svg{width:14px;height:14px}
#say:not(.st-say-main) .po-btn{width:40px;height:40px;border-radius:10px}
#say:not(.st-say-main) .po-btn.auto-on::after{top:7px;right:7px}
#say:not(.st-say-main) .po-undo{order:-1;flex:0 0 100%;height:40px;justify-content:center;margin-bottom:2px;border-radius:10px;font-size:13px}
#say:not(.st-say-main) .po-ring{border-radius:23.5px}
#say:not(.st-say-main) .po-halo{border-radius:22px}}
.saymsg.po-wait-cancel{cursor:pointer}"""
