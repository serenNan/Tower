"""mirror_ui_chatstyle.py — 设置里的「对话样式」：整行（默认，原样）/ 气泡靠右，只改自己发的消息怎么摆，按设备存 localStorage，不进服务端。
选了气泡才在 <html> 上写 data-chat-style="bubble"，下面的样式全挂在它后面，没选的人一条都不命中。
气泡：淡淡的主题色（访客是访客色，和整行样式同一套颜色）、靠右限宽，「谁 · 时间」挪到气泡外下方；回答照旧全宽。主人的会话页和分享页共用这一份。
管家（含「问记账 / 健康助手」弹窗）、写稿助手里嵌的对话另有自己的气泡（父页注入），不跟这个选项走。撤回的提问（.rwcut）照旧藏着。"""

MODES = (("row", "整行"), ("bubble", "气泡靠右"))
PANEL = ('<h4>对话样式</h4><div class="stg-lv stg-chatstyle" role="group" aria-label="对话样式">'
         + "".join(f'<button type="button" data-chat-style-set="{v}" aria-pressed="false">{n}</button>' for v, n in MODES) + "</div>")
PANEL_CSS = ".stg-lv.stg-chatstyle{grid-template-columns:repeat(2,1fr);margin-bottom:16px}"

JS = r'''(function(){
if(window.tnChatStyle)return;
var def=window.tnChatStyleDefault==='bubble'?'bubble':'row',key='tn-chat-style',value=def,root=document.documentElement;
function valid(v){return v==='bubble'||v==='row'?v:def}
function own(){try{var f=window.frameElement;return !!f&&(/^st-/.test(f.id)||!!f.stTopic||!!f.closest('.cr-chat'))}catch(e){return false}}
function mark(){document.querySelectorAll('[data-chat-style-set]').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.chatStyleSet===value?'true':'false')})}
function apply(){if(value==='bubble'&&!own())root.dataset.chatStyle=value;else delete root.dataset.chatStyle;mark()}
function set(v){value=valid(v);try{localStorage.setItem(key,value)}catch(e){}apply()}
try{value=valid(localStorage.getItem(key))}catch(e){}
window.tnChatStyle={set:set,apply:apply};
document.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('[data-chat-style-set]');if(b)set(b.dataset.chatStyleSet)});
document.addEventListener('DOMContentLoaded',mark,{once:true});
window.addEventListener('storage',function(e){if(e.key===key||e.key===null){value=valid(e.newValue);apply()}});
apply();
})()'''
HEAD = '<script id="mirror-chat-style">' + JS + '</script>'

# 三个 :not(#…) 只为抬优先级：会话页给 .b.me 的底色用了两个，各主题用一个，都带 !important
_G = 'html[data-chat-style="bubble"]:not(#_s):not(#_t):not(#_u) body .chat>'
CSS = "\n".join(_G + rule for rule in (
    ".b.me:not(.rwcut){display:flex!important;flex-flow:column nowrap!important;align-items:flex-end!important;align-self:flex-end!important;gap:4px;width:auto!important;max-width:80%!important;margin:22px 0 8px!important;padding:0!important;border:0!important;border-radius:0!important;background:none!important;box-shadow:none}",
    ".b.me:first-child{margin-top:0!important}",
    ".b.me>*{flex:none!important;order:1!important;max-width:100%!important;margin:0!important}",
    ".b.me>.in{order:0!important;width:auto!important;box-sizing:border-box;padding:10px 16px!important;border:1px solid color-mix(in srgb,var(--acc) 30%,var(--line));border-radius:var(--r-lg);background:color-mix(in srgb,var(--acc) 16%,var(--bg))!important}",
    ".b.me.guest>.in{border-color:color-mix(in srgb,var(--done) 30%,var(--line));background:color-mix(in srgb,var(--done) 14%,var(--bg))!important}",
    ".b.me>.wm{order:2!important;padding-left:0!important;font-size:var(--fz-xs)!important;font-weight:400!important}",
    ".b.me>.wm:has(.tn-edp){padding:0 0 0 29px!important}",  # 编辑钮挪到时间左边，时间才贴得到气泡右边
    ".b.me>.wm .tn-edp{right:auto;left:-5px}",
    ".b.me.pend.err>.in{border-color:var(--old);box-shadow:inset 0 0 0 1px var(--old)}",
    ".b.me.pend.queued{margin:6px 0 0!important}",
    ".b.me.pend.queued>.in{padding:7px 13px!important;border:1px dashed color-mix(in srgb,var(--acc) 60%,var(--line))!important;border-radius:12px!important;background:color-mix(in srgb,var(--card) 88%,var(--bg))!important;color:var(--mute)}",
    ".b.me.qhi{animation:none;content-visibility:visible!important}",
    ".b.me.qhi>.in{animation:qhi 1.5s ease-out}",
    ".b.done{margin-bottom:0!important;padding-bottom:0!important;border-bottom:0!important}",
))
