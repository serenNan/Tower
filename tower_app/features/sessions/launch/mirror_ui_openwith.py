"""会话页顶栏「用 App 打开」分体按钮（原「在 Finder 里显示讲解页」的方框箭头钮）：主钮图标随「打开方式」配置变（App 图标 / 阅读器 / 浏览器 / Finder 图标），没选过 App 时点一下按配置打开这条线最新的讲解页；
右侧 ∨ 展开本机已装 App 清单（图标 + 名字），选中即设为默认并立刻打开。
清单来自 GET /open-apps，图标来自 GET /open-app-icon/<id>.png（取自 .app 包，见 mirror_open_apps）；打开走 POST /open {"reveal": 讲解页 key, "app": id}。
默认 App 存 localStorage（按设备，读写都 try/catch，坏数据回 Finder）。按钮属于顶栏图标定制（mirror_ui_toolbar）：右键/长按可隐藏，隐藏的收进「···」菜单。
窄屏（≤600px）仍由 mirror_ui_kit 的规则整枚藏掉，手机不出这枚钮。样式沿用顶栏 .pill 造型，图标是真 App 图标，不自绘。"""
import html

CHEV = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'


def button(body, hidden=False):
    """body 是 {"reveal": key} 的 JSON 串（讲解页 hook 会更新它）；没讲解页时 hidden=True，同其它顶栏钮。"""
    return (f'<div class="ow" id="docdir" data-body="{html.escape(body)}"{" hidden" if hidden else ""}>'
            '<button type="button" class="pill ow-b ow-main" title="打开这条线的讲解页" aria-label="打开讲解页">'
            '</button>'
            f'<button type="button" class="pill ow-b ow-more" aria-haspopup="menu" aria-expanded="false" aria-label="选择打开方式" title="选择打开方式">{CHEV}</button>'
            '<div class="ow-pop" role="menu" hidden></div></div>')


CSS = """.ow{position:relative;display:inline-flex;align-items:center;flex:none}.ow[hidden]{display:none}
.head .acts .ow .ow-b{color:var(--faint)}.head .acts .ow .ow-b:hover,.head .acts .ow[data-open] .ow-more{color:var(--fg);background:var(--sunk)}
.ow .ow-main{width:34px;padding:0;justify-content:center;border-radius:8px 0 0 8px}
.ow .ow-more{width:17px;padding:0;justify-content:center;border-radius:0 8px 8px 0}
.head .acts .ow .ow-more svg{width:12px;height:12px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;transition:transform .18s ease}
.ow[data-open] .ow-more svg{transform:rotate(180deg)}
.ow-ico{display:block;width:21px;height:21px;object-fit:contain;pointer-events:none}svg.ow-ico{fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.ow.mb-ok .ow-main{transform:scale(.92)}.ow.mb-err .ow-main{box-shadow:inset 0 0 0 1px #d33}
.ow-pop{position:absolute;right:0;top:calc(100% + 8px);z-index:20;min-width:216px;padding:6px;background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:0 4px 20px rgba(0,0,0,.12)}
.ow-pop[hidden]{display:none}.ow-th{padding:4px 10px 6px;font-size:12px;color:var(--faint)}
.ow-it{display:flex;align-items:center;gap:10px;width:100%;min-height:36px;padding:0 10px;border:0;border-radius:8px;background:none;color:var(--fg);font-size:14px;text-align:left;white-space:nowrap}
.ow-it:hover{background:var(--sunk)}.ow-it .ow-ico{width:22px;height:22px;flex:none}.ow-it .ck{margin-left:auto;padding-left:12px;color:var(--faint);font-size:13px}
.tbg .mi>.ow-ico{width:18px;height:18px;flex:none;border-radius:4px}
@media (prefers-reduced-motion:reduce){.head .acts .ow .ow-more svg{transition:none}}"""

# 并进 mirror_sessions_ui.JS 的闭包（用 mounts：切会话换顶栏后重新同步图标）；依赖 mirror_ui_openrt 的 window.tnOpen（配置、打开动作都在那里，不在这里另写一套）
JS = r"""
/* 「用 App 打开」顶栏分体钮：没选过 App 时按「打开方式」配置打开这份讲解页（图标随规则变）；在下拉里选了 App 就记到 localStorage tower-openwith 并以它为准 */
(function(){if(window.__tnOw)return;window.__tnOw=1;
var K="tower-openwith";
function pref(){try{return localStorage.getItem(K)||""}catch(e){return""}}
function setPref(v){try{if(v)localStorage.setItem(K,v);else localStorage.removeItem(K)}catch(e){}}
function key(b){try{return JSON.parse(b.dataset.body||"{}").reveal||""}catch(e){return""}}
function eff(b){var p=pref(),O=window.tnOpen;if(p&&O.app(p))return p==="finder"?{how:"finder"}:{how:"app",app:p};return O.rule(O.ext(key(b)))}
function sync(){var O=window.tnOpen;if(!O)return;document.querySelectorAll(".ow").forEach(function(b){var m=b.querySelector(".ow-main");if(!m)return;
var r=eff(b),sig=JSON.stringify(r);if(m.dataset.sig!==sig){m.dataset.sig=sig;m.innerHTML=O.icon(r)}var t=O.label(r)+"这条线的讲解页";m.title=t;m.setAttribute("aria-label",t);
if(window.MutationObserver&&!b.dataset.owObs){b.dataset.owObs="1";new MutationObserver(sync).observe(b,{attributes:true,attributeFilter:["data-body"]})}})}
function close(){document.querySelectorAll(".ow[data-open]").forEach(function(b){b.removeAttribute("data-open");var p=b.querySelector(".ow-pop"),m=b.querySelector(".ow-more");if(p)p.hidden=true;if(m)m.setAttribute("aria-expanded","false")})}
function item(id,icon,text,on){var x=document.createElement("button");x.type="button";x.className="ow-it";x.setAttribute("role","menuitem");x.dataset.app=id;x.insertAdjacentHTML("afterbegin",icon);
var s=document.createElement("span");s.textContent=text;x.appendChild(s);if(on){var k=document.createElement("span");k.className="ck";k.textContent="✓";x.appendChild(k)}return x}
function fill(b){var p=b.querySelector(".ow-pop"),O=window.tnOpen;if(!p)return;p.textContent="";var h=document.createElement("div");h.className="ow-th";h.textContent="打开方式";p.appendChild(h);var c=pref(),d=O.rule(O.ext(key(b)));
p.appendChild(item("",O.icon(d),"按「打开方式」设置（"+O.label(d).replace(/^用 /,"").replace(/ 打开$/,"")+"）",!c));
O.apps().forEach(function(a){p.appendChild(item(a.id,O.icon(a.id==="finder"?{how:"finder"}:{how:"app",app:a.id}),a.name,a.id===c))})}
function go(b,id){var O=window.tnOpen,k=key(b);if(!k)return;if(id)O.open({open:k},id==="finder"?"finder":"app",id==="finder"?null:id,b);else O.open({open:k},null,null,b)}
document.addEventListener("click",function(e){var t=e.target,b=t.closest&&t.closest(".ow");if(!b){close();return}var O=window.tnOpen;if(!O)return;
if(t.closest(".ow-main")){close();O.load(function(){go(b,pref()&&O.app(pref())?pref():"")});return}
if(t.closest(".ow-more")){if(b.hasAttribute("data-open")){close();return}close();O.load(function(){fill(b);b.setAttribute("data-open","");b.querySelector(".ow-pop").hidden=false;b.querySelector(".ow-more").setAttribute("aria-expanded","true")});return}
var it=t.closest(".ow-it");if(it){var id=it.dataset.app;setPref(id);close();sync();go(b,id)}});
document.addEventListener("keydown",function(e){if(e.key==="Escape")close()});
window.addEventListener("blur",close);
mounts.push(function(){sync();if(window.tnOpen)window.tnOpen.load(sync)});
})();
"""
