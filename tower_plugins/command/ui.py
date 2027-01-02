"""指挥页的骨架和样式：一条聊天，底下是排队条和输入框。"""
from tower_app.features.web.core import mirror_icons as icons

BODY = (
    '<main id="cmd">'
    '<header class="cc-top"><div class="cc-ttl"><h1>总指挥</h1><span id="cc-meta"></span></div>'
    '<div class="cc-seg" id="cc-scope" role="group" aria-label="看哪些会话">'
    '<button type="button" data-scope="all">全部</button><button type="button" data-scope="personal">个人</button>'
    '<button type="button" data-scope="work">工作</button></div>'
    f'<button type="button" class="cc-b cc-ic" id="cc-clear" title="清空聊天" aria-label="清空聊天">{icons.svg("eraser")}</button></header>'
    '<div id="cc-thread" class="cc-thread" role="log" aria-label="聊天"></div>'
    '<footer class="cc-foot"><p id="cc-error" role="alert" hidden></p>'
    '<section id="cc-queue" class="cc-queue" aria-label="排队的指令" hidden></section>'
    '<div class="cc-quick"><button type="button" class="cc-b" data-show="wait">谁在等我决定</button>'
    '<button type="button" class="cc-b" data-show="all">汇总全部进度</button></div>'
    f'<div id="cc-focus" class="cc-focus" hidden><span></span><button type="button" class="cc-b cc-ic" aria-label="不追问了">{icons.svg("x")}</button></div>'
    '<form id="cc-form"><textarea id="cc-input" rows="1" maxlength="4000" aria-label="告诉总指挥" placeholder="直接说要办的事，不用选会话"></textarea>'
    f'<button type="submit" class="cc-b cc-main cc-send" aria-label="发送">{icons.svg("arrow-up")}</button></form></footer></main>'
)

CSS = """
body.tn-pad{height:100dvh;overflow:hidden;box-sizing:border-box;padding-top:env(safe-area-inset-top);background:var(--bg);color:var(--fg);font:400 var(--fz)/1.6 var(--sans)}
#cmd{display:flex;flex-direction:column;height:100%;min-width:0}#cmd *{box-sizing:border-box}#cmd [hidden]{display:none!important}
#cmd :is(button,textarea){font:inherit;color:inherit}#cmd p{margin:0}
.cc-top,.cc-thread>*,.cc-foot>*{width:100%;max-width:820px;margin-inline:auto}
.cc-top{flex:none;display:flex;align-items:center;gap:8px;min-height:56px;padding:8px 20px}
.cc-ttl{flex:1;min-width:0;display:flex;align-items:baseline;gap:10px}.cc-ttl h1{margin:0;font-size:var(--fz-h);font-weight:650;white-space:nowrap}
.cc-ttl span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute);font-size:var(--fz-s)}
.cc-seg{flex:none;display:flex;gap:2px;padding:2px;border-radius:var(--r);background:var(--sunk)}
#cmd .cc-seg button{height:28px;padding:0 11px;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);font-size:var(--fz-s);cursor:pointer}
#cmd .cc-seg button:hover{color:var(--fg)}#cmd .cc-seg button[aria-pressed=true]{background:var(--bg);color:var(--fg);font-weight:600}
#cmd .cc-b{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-height:32px;max-width:100%;padding:5px 13px;border:0;border-radius:var(--r-sm);background:color-mix(in srgb,var(--fg) 7%,transparent);color:var(--fg);font-size:var(--fz-s);font-weight:500;line-height:1.35;text-align:left;text-decoration:none;overflow-wrap:anywhere;cursor:pointer}
#cmd .cc-b:hover:not(:disabled){background:color-mix(in srgb,var(--fg) 13%,transparent)}#cmd .cc-b:disabled{opacity:.45;cursor:default}
#cmd .cc-main{background:var(--btn);color:var(--acc-fg);font-weight:600}#cmd .cc-main:hover:not(:disabled){background:color-mix(in srgb,var(--btn) 86%,var(--bg))}
#cmd .cc-b[aria-pressed=true]{box-shadow:inset 0 0 0 1.5px var(--fg);font-weight:600}
#cmd .cc-ic{flex:none;width:32px;padding:0;background:none;color:var(--mute)}#cmd .cc-ic:hover{color:var(--fg)}
#cmd svg{flex:none;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
#cmd :is(button,a,textarea,summary):focus-visible{outline:2px solid var(--fg);outline-offset:1px}#cmd #cc-input:focus-visible{outline:0}
.cc-thread{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding:12px 20px 24px}
.cc-thread>*{margin-top:20px}.cc-thread>:first-child{margin-top:0}
.cc-me{display:flex;flex-direction:column;align-items:flex-end;gap:3px}.cc-me>div{max-width:min(86%,600px);padding:9px 15px;border-radius:var(--r-lg);background:var(--me);white-space:pre-wrap;overflow-wrap:anywhere}
.cc-to{color:var(--mute);font-size:var(--fz-xs)}
.cc-say{white-space:pre-wrap;overflow-wrap:anywhere}.cc-dim{color:var(--mute)}
.cc-cards{display:flex;flex-direction:column;gap:10px;margin-top:10px}.cc-cards:first-child{margin-top:0}
.cc-card{padding:13px 16px;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card)}
.cc-hd{display:flex;align-items:center;gap:8px;min-width:0}.cc-hd b{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.cc-hd time{margin-left:auto;flex:none;color:var(--mute);font-size:var(--fz-xs)}
.cc-tag{flex:none;display:inline-flex;align-items:center;gap:5px;color:var(--mute);font-size:var(--fz-xs)}.cc-tag::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--idle)}
.cc-tag.wait{color:var(--wait)}.cc-tag.wait::before{background:var(--wait)}.cc-tag.run{color:var(--run)}.cc-tag.run::before{background:var(--run)}.cc-tag.done::before{background:var(--done)}.cc-tag.bad{color:var(--old)}.cc-tag.bad::before{background:var(--old)}
.cc-brief{margin-top:5px!important;overflow-wrap:anywhere}.cc-card .cc-brief{color:var(--mute);font-size:var(--fz-s)}.cc-card .cc-brief.strong{color:var(--fg);font-size:inherit}
.cc-q{margin-top:10px}.cc-q p{overflow-wrap:anywhere}.cc-q .cc-note{color:var(--mute);font-size:var(--fz-s)}
.cc-row{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:10px}.cc-row.end{justify-content:flex-end}.cc-row .cc-gap{flex:1;min-width:0;color:var(--mute);font-size:var(--fz-s)}
.cc-ops{display:flex;flex-wrap:wrap;gap:6px;margin-left:auto}.cc-row:has(.cc-main:last-child) .cc-ops{margin-left:0}
.cc-full{margin-top:12px;padding-top:12px;border-top:1px solid var(--line);font-size:var(--fz-s);overflow-wrap:anywhere}
.cc-full dl{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:0 0 12px}.cc-full dt{color:var(--mute)}.cc-full dd{margin:0}
.cc-text{max-height:420px;overflow:auto}.cc-text :is(h1,h2,h3,h4){margin:12px 0 4px;font-size:inherit}.cc-text :is(ul,ol){margin:4px 0;padding-left:20px}.cc-text pre{overflow:auto;padding:10px 12px;border-radius:var(--r);background:var(--code);white-space:pre-wrap}
.cc-text code{font-family:var(--mono);font-size:.92em}.cc-text table{display:block;overflow:auto;border-collapse:collapse}.cc-text :is(td,th){padding:4px 10px;border:1px solid var(--line);text-align:left}.cc-text a{color:var(--done)}.cc-text p+p{margin-top:8px}
.cc-item{padding:12px 0;border-top:1px solid var(--line)}.cc-item:first-child{padding-top:0;border-top:0}
.cc-item textarea{display:block;width:100%;margin-top:6px;padding:8px 11px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--bg);resize:none;overflow:auto;max-height:220px;line-height:1.5}
.cc-item .cc-hd .cc-ic{margin:-4px -8px -4px 0}.cc-item .cc-hd .cc-tag{margin-left:auto}
.cc-item.off{opacity:.5}
.cc-more{margin-top:10px}
.cc-empty{padding:min(16vh,130px) 0 0;text-align:center;color:var(--mute)}.cc-empty b{display:block;margin-bottom:6px;color:var(--fg);font-size:var(--fz-t);font-weight:650}
.cc-foot{flex:none;padding:6px 20px 16px}.cc-foot>*+*{margin-top:8px}
#cmd #cc-error{padding:8px 14px;border-radius:var(--r);background:var(--waitbg);color:var(--wait);font-size:var(--fz-s)}
.cc-queue{border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card);font-size:var(--fz-s)}
.cc-queue summary{display:flex;align-items:center;gap:8px;min-height:38px;padding:6px 12px 6px 16px;cursor:pointer;list-style:none}.cc-queue summary::-webkit-details-marker{display:none}
.cc-queue summary b{font-weight:600}.cc-queue summary span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute)}.cc-queue summary svg{transform:rotate(180deg);color:var(--mute)}.cc-queue [open] summary svg{transform:none}
.cc-ql{max-height:min(36vh,300px);overflow-y:auto;padding:0 16px}.cc-ql>div{padding:10px 0;border-top:1px solid var(--line)}.cc-ql p{margin-top:3px;white-space:pre-wrap;overflow-wrap:anywhere}
#cmd .cc-why{color:var(--old)}
.cc-quick{display:flex;gap:6px}
.cc-focus{display:flex;align-items:center;gap:8px;min-height:36px;padding:2px 4px 2px 16px;border-radius:var(--r);background:var(--sunk);font-size:var(--fz-s)}.cc-focus span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#cc-form{display:flex;align-items:flex-end;gap:8px;padding:8px 8px 8px 18px;border:1px solid var(--line);border-radius:24px;background:var(--card);box-shadow:var(--sh)}#cc-form:focus-within{border-color:var(--faint)}
#cmd #cc-input{flex:1;min-width:0;max-height:160px;padding:5px 0;border:0;background:none;resize:none;outline:0;line-height:1.5}#cc-input::placeholder{color:var(--mute);opacity:1}
#cmd .cc-send{width:36px;height:36px;padding:0;border-radius:50%}
.cc-dots{display:inline-flex;gap:5px;padding:8px 0}.cc-dots i{width:7px;height:7px;border-radius:50%;background:var(--faint);animation:cc-dot 1.2s infinite}.cc-dots i:nth-child(2){animation-delay:.15s}.cc-dots i:nth-child(3){animation-delay:.3s}
@keyframes cc-dot{0%,60%,100%{opacity:.3}30%{opacity:1}}@media(prefers-reduced-motion:reduce){.cc-dots i{animation:none}}
@media(min-width:900px){.cc-top{max-width:none;padding-right:152px}body:has(>.tn-wl:not([hidden])) .cc-top{margin-bottom:50px}}
@media(max-width:899px){.cc-top{flex-wrap:wrap;gap:6px;padding:6px 14px}.cc-ttl{flex:1 1 100%;min-height:40px;align-items:center;padding-right:96px}.cc-seg{flex:1}#cmd .cc-seg button{flex:1;height:40px}
#cmd .cc-b{min-height:40px}#cmd .cc-ic{width:40px}.cc-thread{padding:8px 14px 20px}.cc-foot{padding:6px 14px 10px}#cmd .cc-send{width:40px;height:40px}#cmd textarea{font-size:16px}.cc-quick{padding-right:52px}
.cc-queue summary{min-height:44px}body:has(>.tn-wl:not([hidden])) .cc-ttl{margin-bottom:52px}}
"""
