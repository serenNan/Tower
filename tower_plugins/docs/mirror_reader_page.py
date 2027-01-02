"""mirror_reader_page.py — 注入每个 /f/ 讲解页的阅读小件（样式 + 脚本，由 mirror_live.inject 拼进页面；md 和 html 讲解页都有）：
「要你拍的事」卡里每一项一个复制按钮；代码块包一层带复制按钮、横向滚动不折行；diff 代码块（language-diff / 带 @@ 或 ---/+++ 头）的 +/- 行着色。
复制先走 navigator.clipboard，不可用或被拒就退回临时 textarea + execCommand('copy')。颜色用页面已有 token，没有就退到半透明灰，两种页面都能看。"""

CSS = """<style>.pw{position:relative;margin:0 0 8px}.pw>pre{margin:0;padding-top:34px;white-space:pre;word-break:normal;overflow-x:auto}
.cpb{font:600 12px/1 -apple-system,"PingFang SC",sans-serif;padding:5px 9px;border:1px solid var(--line,rgba(127,127,127,.4));border-radius:7px;background:var(--card,rgba(127,127,127,.14));color:var(--mute,inherit);cursor:pointer;opacity:.9}
.pw>.cpb{position:absolute;top:6px;right:6px}.ask li>.cpb{float:right;margin:0 0 4px 8px}.ask>.cpb{display:block;margin:6px 0 0 auto}
@media (pointer:coarse){.cpb{min-height:32px;padding:0 12px}}
.dl{display:block;width:max-content;min-width:100%}.dl:empty::before{content:" "}
.dl.a{background:rgba(46,160,67,.22)}.dl.d{background:rgba(248,81,73,.22)}.dl.h{color:#0969da;background:rgba(56,139,253,.12)}.dl.m{opacity:.65}
@media (prefers-color-scheme:dark){.dl.h{color:#79c0ff}}</style>"""

JS = r"""<script>(function(){try{
function copy(t,b){var o=b.textContent,ok=function(){b.textContent="已复制 ✓";setTimeout(function(){b.textContent=o},1200)},
fb=function(){var a=document.createElement("textarea");a.value=t;a.style.cssText="position:fixed;left:-999px;top:0";document.body.appendChild(a);a.select();var r=false;try{r=document.execCommand("copy")}catch(e){}a.remove();if(r)ok()};
if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t).then(ok,fb);else fb()}
function btn(t){var b=document.createElement("button");b.type="button";b.className="cpb";b.textContent="复制";b.addEventListener("click",function(e){e.preventDefault();e.stopPropagation();copy(t,b)});return b}
[].forEach.call(document.querySelectorAll(".ask"),function(s){var li=s.querySelectorAll(":scope>ol>li,:scope>ul>li");
if(li.length)[].forEach.call(li,function(x){if(!x.querySelector(".decide"))x.insertBefore(btn(x.innerText.trim()),x.firstChild)});
else{var h=s.querySelector("h2");if(h)s.appendChild(btn(s.innerText.replace(h.innerText,"").trim()))}});  // 没有列表：整节一个复制钮挂在节末，不进 h2（免得标题变成「要你拍的事复制」）
function isDiff(c,t){return /(^|\s)language-(diff|patch)(\s|$)/.test(c.className)||/^@@ .*@@/m.test(t)||(/^--- /m.test(t)&&/^\+\+\+ /m.test(t))}
function cls(l){return/^(\+\+\+|---|diff |index )/.test(l)?"m":l[0]==="+"?"a":l[0]==="-"?"d":l.slice(0,2)==="@@"?"h":""}
[].forEach.call(document.querySelectorAll("pre"),function(p){if(p.parentNode.classList.contains("pw"))return;var c=p.querySelector("code")||p,t=c.textContent,w=document.createElement("div");w.className="pw";
p.parentNode.insertBefore(w,p);w.appendChild(p);w.appendChild(btn(t.replace(/\n$/,"")));
var ls=t.replace(/\n$/,"").split("\n");if(ls.length<=5000&&isDiff(c,t)){c.textContent="";ls.forEach(function(l){var s=document.createElement("span");s.className="dl "+cls(l);s.textContent=l;c.appendChild(s)})}})
}catch(e){}})();</script>"""
