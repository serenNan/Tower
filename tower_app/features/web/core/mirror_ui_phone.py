"""mirror_ui_phone.py — 手机（<900px）的功能入口：底部五格 会话｜常用三个｜全部，「全部」从底部拉起一张浮层。

有没有生效只看 <html data-tabs="docs orders quota">（mirror_ui_dock 的 <head> 那段套用，常用放哪三个存本机 tn-tabs）。
和电脑的 data-dock 分开：那边的规则按左栏、右格算宽度，手机一条都不能吃到。
导航还是同一份 .tn：没摆出来的只是藏着；浮层本体和点击在 mirror_ui_dock，这里只有手机的样子和「返回」怎么算。
右上角的设置齿轮、右下角的机器圆点都收进「全部」；对话页没有底栏，从「···→全部功能」进。

window.tnLayer：手机上盖住整页的浮层（全部、对话里的额度卡片）占一条后退记录，右滑或按返回先关浮层，不离开这一页。
tnSwipe(盒子, 能不能, 关法)：往下一划就收。
push(关法) 开了一层（已经有一层就换成它，不再多记）；pop(之后做什么) 退掉那条记录。"""
from tower_app.features.web.core.mirror_ui_dock import KEYS

BAR = "calc(54px + env(safe-area-inset-bottom))"
_P = "html[data-tabs]:not(#_s):not(#_t)"  # 各主题给导航的底色带 !important，这里要压得过
_AWAY = ",".join(f'{_P}:not([data-tabs~="{k}"]) .tn:has(a[href="/{k}"][aria-current]) #tnAll' for k in KEYS)  # 现在这页没摆在外面：选中「全部」
CSS = ("".join(f'{_P}[data-tabs~="{k}"] .tn a[href="/{k}"]{{display:flex!important;order:var(--d-{k},9)}}' for k in KEYS)
       + f'{_P} .tn a[href="/s"]{{display:flex!important;order:0}}'
       + """
P_ .tn{gap:2px;align-items:center;padding-inline:max(6px,env(safe-area-inset-left)) max(6px,env(safe-area-inset-right))}
P_ .tn>:is(a,.tn-set),P_ .tn-perf>summary{display:none!important}P_ .tn-perf{display:block;width:0;height:0}
P_ .tn>:is(a,#tnAll){position:relative;flex:1 1 0;min-width:0;height:46px;margin:0;padding:0;border:0!important;border-radius:12px;background:none!important;box-shadow:none!important;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:var(--mute);font:600 11px var(--sans);cursor:pointer}
P_ .tn>#tnAll{display:flex;order:9}P_ .tn>:is(a,#tnAll) svg{color:inherit!important}P_ .tn>:is(a,#tnAll):focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
P_ .tn>:is(a[aria-current],#tnAll[aria-expanded=true]){background:var(--sel)!important;color:var(--fg)!important}
AWAY_{background:var(--sel)!important;color:var(--fg)!important}
P_ .tn:has(>#tnAll[aria-expanded=true])>a[aria-current]{background:none!important;color:var(--mute)!important}
html[data-tabs]:has(>body>:is(.ta-bg.on,.qc))>tower-voice{visibility:hidden}  /* 语音圆钮挂在 body 外面，会压住浮层里的格子：开着就收起来 */
.ta-bg{display:none}P_ .ta-bg.on{position:fixed;z-index:59;inset:0 0 BAR_;display:block;background:rgba(0,0,0,.45)}
P_ .tn-all.on{left:0;right:0;top:auto;bottom:BAR_;width:auto;max-height:calc(100dvh - env(safe-area-inset-top) - 24px - BAR_);border:0;border-top:1px solid var(--line);border-radius:var(--r-lg) var(--r-lg) 0 0;outline:0}
P_ .ta-bg.low{bottom:0}P_ .tn-all.low{bottom:0;padding-bottom:env(safe-area-inset-bottom);max-height:calc(100dvh - env(safe-area-inset-top) - 24px)}
P_ .tn-all::before{content:"";flex:none;width:36px;height:4px;margin:8px auto 2px;border-radius:2px;background:var(--line)}
P_ .tn-all :is(.ta-q,h4){display:none}
P_ .ta-l{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;padding:6px max(10px,env(safe-area-inset-right)) 10px max(10px,env(safe-area-inset-left))}P_ .ta-g{display:contents}
P_ .ta-c{height:70px}P_ .tn-all .ta-c svg{width:23px;height:23px}
P_ .ta-f{display:grid;grid-template-columns:1fr 1fr;gap:4px;padding:5px max(10px,env(safe-area-inset-right)) 5px max(10px,env(safe-area-inset-left))}
P_ .tn-all .ta-r{height:46px;justify-content:center;gap:8px;font-size:var(--fz)}P_ .ta-r small{margin-left:0}P_ .ta-r:last-child:nth-child(odd){grid-column:1/-1}
@media (min-width:600px){P_ .ta-l{grid-template-columns:repeat(6,1fr)}}
""").replace("AWAY_", _AWAY).replace("P_", _P).replace("BAR_", BAR)

JS = r"""<script>(function(){if(window.tnLayer)return;var now=null;
// 往下一划就收：can() 说这会儿算不算（里头还能往上滚的时候不算）
window.tnSwipe=function(box,can,shut){var y=null;box.addEventListener("touchstart",function(e){y=e.touches.length===1&&can()?e.touches[0].clientY:null},{passive:true});
box.addEventListener("touchend",function(e){if(y!==null&&e.changedTouches[0].clientY-y>60)shut();y=null},{passive:true})};
// 退记录要等浏览器回话（popstate）才算完：没退完又开一层就记在 next，等退完再开；没退完又关，不再多退一步
window.tnLayer={push:function(shut){if(now&&now.leaving){now.next=shut;return}if(!now)history.pushState({tnLayer:1},"");now={shut:shut}},
pop:function(then){var l=now;if(!l){if(then)then();return}l.shut=null;if(then)l.then=then;if(l.leaving){l.next=null;return}
if((history.state||{}).tnLayer){l.leaving=true;history.back()}else{now=null;if(then)then()}}};  // 开着的时候页面自己换过地址（提醒把人带走了）：那条记录已经不在最上面，不能退
window.addEventListener("popstate",function(e){var l=now;if(!l)return;now=null;if(l.shut)l.shut();if((e.state||{}).tnLayer)return;  // 是从别的地址退回到这条记录上：画面要跟着换，照常往下传
e.stopImmediatePropagation();if(l.then)l.then();if(l.next&&!now)tnLayer.push(l.next)},true);  // 会话页听到后退会重新载入，这一下不给它
if((history.state||{}).tnLayer){now={leaving:true};history.back()}})()</script>"""  # 开着浮层时刷新了页面：多出来的那条记录退掉
