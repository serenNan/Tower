"""mirror_ui_tools.py — 对话页执行过程的一行摘要 / 工具明细 / 小 diff 样式，
展开状态按 data-k 存 sessionStorage（长轮询重绘后不收起）、feed 里 data-v 变了就整块替换、顶部任务胶囊、输入框上方改动胶囊。
TOOLS_JS 并进 mirror_sessions_ui.JS 的闭包（共用 $ / c / P / hooks / mounts / restore / down）；无外部资源。"""

TOOLS_CSS = r""".ic{flex:none;width:18px;height:18px;color:var(--mute)}
.b.tg{align-self:stretch;padding:0 2px;margin:4px 0}
.chat>.b+.b.tg,.chat>.b.tg+.b{margin-top:-10px}
.tl{display:flex;align-items:center;gap:10px;width:100%;min-height:40px;padding:8px 12px;border:0;background:none;text-align:left;font:14px/1.4 var(--sans);color:var(--fg)}
.tl .v{color:var(--mute);flex:none}.tl .o{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500}
.tl .m{flex:none;font-size:12.5px;color:var(--faint);font-variant-numeric:tabular-nums}.tl .m.run{color:var(--run)}.tl .m.wait{color:var(--wait);font-weight:600}
.tl .chev,.tbar .chev,.tsum .chev{flex:none;width:7px;height:7px;border:solid var(--faint);border-width:0 1.6px 1.6px 0;transform:rotate(-45deg);transition:transform .18s;margin:0 4px 0 2px}
.open>.tl .chev,.open>.tsum .chev{transform:rotate(45deg)}
.tl[data-tog]:active{background:var(--sunk)}
.t.err .tl .m{color:var(--old);font-weight:600}.t.err .ic{color:var(--old)}
.num{font-variant-numeric:tabular-nums;font-weight:600}.num .a{color:var(--add-fg)}.num .d{color:var(--del-fg);margin-left:4px}
.tc{min-width:0}
.tsum{display:flex;align-items:center;gap:6px;width:100%;min-width:0;padding:0;border:0;background:none;color:var(--mute);font:400 calc(var(--fz,15px)*.87)/1.4 var(--sans);text-align:left;cursor:pointer}
.tsum .chev{border-color:currentColor}.tsum .sumi{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tsum .phase{flex:none;font-size:.9em;white-space:nowrap}
.grp.err>.tsum{color:var(--old)}
.grp .body{display:none;padding:4px 0}.grp.open>.body{display:block}
.grp .body .t+.t{border-top:1px solid var(--line)}
.det{display:none;margin:0 12px 10px;border-radius:10px;background:var(--code);border:1px solid var(--line);overflow:hidden}.t.open>.det{display:block}
.det pre{margin:0;padding:8px 12px;font:12px/1.55 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere;color:var(--fg)}
.det pre.f,.det.all pre.s{display:none}.det.all pre.f{display:block}
.det .ft{display:flex;justify-content:space-between;align-items:center;padding:6px 12px;border-top:1px solid var(--line);font-size:12px;color:var(--mute)}
.det .ft button{border:0;background:none;font-size:12px;font-weight:600;padding:8px 0 8px 12px}
.det .cmd{padding:8px 12px 0;font:12px/1.5 var(--mono);color:var(--mute);overflow-wrap:anywhere}.det .cmd b{color:var(--fg);font-weight:500}
.t.err .det pre{color:var(--old)}
.md{display:none;margin:0 12px 10px;border-radius:10px;border:1px solid var(--line);overflow:hidden;font:12px/1.55 var(--mono)}.t.open>.md{display:block}
.md .r,.hk .r{display:flex;min-width:0}.md .r i,.hk .r i{flex:none;width:30px;padding-right:6px;text-align:right;color:var(--faint);font-style:normal;user-select:none}
.md .r s,.hk .r s{flex:none;width:14px;text-decoration:none;color:var(--faint)}
.md .r span{flex:1;min-width:0;white-space:pre-wrap;overflow-wrap:anywhere;padding-right:8px}
.r em{font-style:normal;border-radius:3px;-webkit-box-decoration-break:clone;box-decoration-break:clone}.r.p em{background:var(--add-em)}.r.m em{background:var(--del-em)}
.r.p{background:var(--add-bg)}.r.p s,.r.p span{color:var(--add-fg)}.r.m{background:var(--del-bg)}.r.m s,.r.m span{color:var(--del-fg)}
.md .dmore{display:block;width:100%;border:0;border-top:1px solid var(--line);background:var(--sunk);color:var(--mute);font:12px var(--sans);padding:10px 6px}
.todo{position:relative;z-index:5;margin:8px __COL__ 0}.todo[hidden]{display:none}
.tbar{display:flex;align-items:center;gap:10px;width:100%;min-height:40px;padding:6px 12px;border:1px solid var(--line);border-radius:999px;background:var(--card);box-shadow:var(--sh);font-size:13.5px;text-align:left}
.tbar .o{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tbar .n{color:var(--mute);font-variant-numeric:tabular-nums}
.ring{flex:none;width:18px;height:18px;border-radius:50%;background:conic-gradient(var(--run) calc(var(--p)*1%),var(--line) 0);-webkit-mask:radial-gradient(circle,transparent 5px,#000 5.5px);mask:radial-gradient(circle,transparent 5px,#000 5.5px)}
.tbar .chev{transform:rotate(45deg);margin:-3px 4px 0}.todo.open .tbar .chev{transform:rotate(-135deg)}
.tlist{display:none;position:absolute;left:0;right:0;top:46px;max-height:60vh;overflow-y:auto;padding:6px;border:1px solid var(--line);border-radius:16px;background:var(--card);box-shadow:0 8px 28px rgba(0,0,0,.14)}.todo.open .tlist{display:block}
.chg{align-self:center;display:inline-flex;align-items:center;gap:8px;margin:0 auto 6px;min-height:34px;padding:0 14px;border:1px solid var(--line);border-radius:999px;background:var(--card);font-size:13px;box-shadow:var(--sh)}
.chg[hidden]{display:none}.chg .ic{width:15px;height:15px}"""

TOOLS_JS = r"""
var TK="mirror-tool",TD=null,CG=null;
function esc(s){return String(s).replace(/[&<>"]/g,function(ch){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]})}
function RAIL(){return window.matchMedia&&matchMedia("(min-width:1100px) and (orientation:landscape)").matches}
function tkey(k){return P+":"+k}  // 展开状态按会话分开存，旧的不带会话的 key 读不到就当默认
function tget(){try{return JSON.parse(sessionStorage.getItem(TK)||"{}")}catch(e){return{}}}
function tset(k,on){try{var o=tget(),ks=Object.keys(o);if(ks.length>400)delete o[ks[0]];o[tkey(k)]=on?1:0;sessionStorage.setItem(TK,JSON.stringify(o))}catch(e){}}
function tapply(root){var o=tget();root.querySelectorAll("[data-k]").forEach(function(e){var v=o[tkey(e.dataset.k)];if(v!==undefined)e.classList.toggle("open",!!v)})}
var _restore=restore;restore=function(r){_restore(r);tapply(r)};
function upd(x,m){if(m.v&&x.dataset.v===m.v)return;var d=document.createElement("div");d.innerHTML=m.html;var n=d.firstChild;if(n&&n.dataset&&n.dataset.v&&x.dataset.v!==n.dataset.v){x.replaceWith(n);restore(c)}}
function num(a,d){return'<span class="num"><span class="a">+'+a+"</span>"+(d?'<span class="d">−'+d+"</span>":"")+"</span>"}
// 旧的「任务清单 x/y」挂件停用：清单只在对话流末尾那张卡（#tpw）里出，任何宽度都不再显示这份，
// 免得窄屏/手机上两份清单并排。DOM（TODO_BOX）和样式留着，要恢复把下面这行换回原来那版即可。
function todo(t){TD=t;var b=$("todo");if(b)b.hidden=true}
function chgBtn(g){CG=g;var b=$("chg");if(!b)return;b.hidden=!g||RAIL();if(g)b.innerHTML='<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3h8l4 4v14H6z M9 13h6 M12 10v6"/></svg>改动 '+g.n+" 个文件 "+num(g.add,g.del)}
hooks.push(function(d){var w=gap()<=80;RD1=true;todo(d.todo||null);sigChg(d.chg||null);if(RAIL_EXT.onFeed)RAIL_EXT.onFeed(d);if(RP)rail();if(w)down(false)});
window.addEventListener("resize",function(){todo(TD);chgBtn(CG)});
mounts.push(function(){TD=null;CG=null;if(!c)return;c.addEventListener("click",function(e){var t=e.target.closest&&e.target.closest("[data-tog],[data-all],.dmore");if(!t)return;
if(t.hasAttribute("data-tog")){var p=t.parentNode;p.classList.toggle("open");tset(p.dataset.k,p.classList.contains("open"))}
else if(t.hasAttribute("data-all")){var d=t.closest(".det");d.classList.toggle("all");t.textContent=d.classList.contains("all")?"收起":"显示全部"}
else openDiff(t.dataset.f)});
var g=$("chg");if(g)g.addEventListener("click",function(){if(RAIL_EXT.showFiles)RAIL_EXT.showFiles()})});"""

from tower_app.features.web.chat.mirror_turn_changes import CSS as TURN_CHANGES_CSS

TOOLS_CSS += TURN_CHANGES_CSS
