"""机器人对话里的来信：同一会话连着来的归拢成一行，在右侧展开来源会话并停到它发信的地方。

普通会话的来信不归这里管，仍是一行、点名字跳过去（chat/mirror_ui_peer.py）。"""
from datetime import datetime

from tower_app.features.web.chat import mirror_question_marks as marks
from tower_app.features.web.core import mirror_icons as icons
from . import snapshot

_NEEDLE = 40
_DEPTH = 2000  # 往回找多少条；首屏那份只有几十条，来信常常更早


def _time(value):
    try:
        got = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return got.timestamp()
    except ValueError:
        return None


def _flat(text):
    return "".join(str(text or "").split())


def _spot(items, text, at):
    """发信那边该停在哪条：正文里就有这句话的；没有就取发信以后它自己说的第一句（同一轮内），再没有取之前最近一句。"""
    needle = _flat(text)[:_NEEDLE]
    said = [(i, m) for i, m in enumerate(items) if m[0] == "ai" and m[2]]
    same = [i for i, m in said if needle and needle in _flat(m[2])]
    if same:
        return min(same, key=lambda i: abs((_time(items[i][3]) or 0) - (at or 0)))
    before = [i for i, m in enumerate(items) if at and (_time(m[3]) or 0) <= at]
    if not before:
        return None
    for i in range(before[-1] + 1, len(items)):
        if items[i][0] in ("me", "peer"):
            break
        if items[i][0] == "ai" and items[i][2]:
            return i
    return next((i for i, _ in reversed(said) if i <= before[-1]), None)


def origin(sender, mail_id, me):
    """来信编号 -> 发信会话里对应那条的编号；找不到返回空串，页面就停在最近。"""
    sessions = snapshot.sessions
    panes = {p["id"]: p for _, ps in sessions.sessions(stale_ok=True) or () for p in ps}
    if sender not in panes or me not in panes:
        return ""
    got = sessions._messages(sessions.transcript_path(panes[me]), _DEPTH) or []
    mail = next((m for m in got if m[0] == "peer" and marks.item_id(m, panes[me]) == mail_id), None)
    if not mail:
        return ""
    items = sessions._messages(sessions.transcript_path(panes[sender]), _DEPTH) or []
    i = _spot(items, mail[2], _time(mail[3]))
    return "" if i is None else marks.item_id(items[i], panes[sender])


CSS = """
.bt-pm svg{flex:none;width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
.bt-p{flex:none;padding:0 7px;border-radius:99px;background:var(--sunk);color:var(--mute);font:600 11.5px/18px var(--sans);font-style:normal;white-space:nowrap}
.bt-p.waiting{background:color-mix(in srgb,var(--wait) 16%,transparent);color:var(--wait)}.bt-p.running{background:color-mix(in srgb,var(--run) 14%,transparent);color:var(--run)}
.chat .b.peer.pline.bt-hid,.chat .b.peer.pline.bt-pm :is(.pp,.go){display:none}
.chat .b.peer.pline.bt-pm summary{height:36px;padding-right:4px}.chat .b.peer.pline.bt-pm.on summary{background:color-mix(in srgb,var(--acc) 10%,transparent)}
.chat .b.peer.pline.bt-pm .who{min-width:3em;max-width:40%}.chat .b.peer.pline.bt-pm .pt{margin-left:0}.chat .b.peer.pline.bt-pm summary::after{order:9}
.bt-n{flex:none;padding:0 8px;border-radius:99px;background:var(--sunk);color:var(--fg);font:600 12px/22px var(--sans)}
.bt-o{flex:none;display:inline-flex;align-items:center;gap:5px;height:28px;padding:0 9px;border:0;border-radius:var(--r-sm);background:color-mix(in srgb,var(--acc) 12%,transparent);color:var(--acc);font:600 12px var(--sans);cursor:pointer}
.bt-o:hover{background:color-mix(in srgb,var(--acc) 20%,transparent)}.bt-pm.on .bt-o{background:var(--acc);color:var(--acc-fg)}.bt-o:disabled{background:var(--sunk);color:var(--mute);cursor:default}
.chat .b.peer.pline.bt-pk .pmd>.in:not(.bt-ins){display:none}
.bt-ins>div{display:flex;gap:10px;padding:3px 0}.bt-ins time{flex:none;color:var(--faint);font:12px/1.9 var(--sans)}.bt-ins>div>span{min-width:0}
.bt-flash{outline:2px solid var(--acc);outline-offset:4px;border-radius:6px}
@media (max-width:899px),(pointer:coarse){
.chat .b.peer.pline.bt-pm summary{height:auto;min-height:40px;flex-wrap:wrap;gap:0 8px;padding-block:2px 6px}.chat .b.peer.pline.bt-pm summary::after{display:none}.chat .b.peer.pline.bt-pm .who{flex:0 1 auto;max-width:42%}
.chat .b.peer.pline.bt-pm .ps{order:3;flex:1 0 100%;padding-left:30px;box-sizing:border-box}.chat .b.peer.pline.bt-pm .pmd[open] .ps{display:none}.bt-o{height:40px;margin-left:auto}}
"""

JS = r"""
var btMail=(function(){
  var live=null,who="",LB={waiting:"等你",running:"在跑",online:"空闲",sleeping:"休眠"},OPEN='__OPEN__',watch=null;
  // 右侧展开着的会话里：外层告诉它停到哪封来信的原句
  function flash(el){el.scrollIntoView({block:el.offsetHeight>innerHeight*.6?"start":"center"});stick=false;el.classList.add("bt-flash");setTimeout(function(){el.classList.remove("bt-flash")},2600)}
  function seen(el){while(el&&!el.getClientRects().length)el=el.nextElementSibling;return el}
  window.tnLocate=function(from,mail){var p=P;fetch("/bots/origin?"+new URLSearchParams({pane:p,id:mail,from:from}),{credentials:"same-origin",cache:"no-store"}).then(function(r){return r.ok?r.json():{}}).catch(function(){return{}}).then(function(d){
    if(p!==P)return;if(!d.id){ltToast("没找到原句，停在最近");return}
    loadUntil(d.id,function(el){el=seen(el);if(el)flash(el);else ltToast("没找到原句，停在最近")})})};
  (function(){var q=new URLSearchParams(location.search);if(q.get("embed")==="1"&&q.get("mail"))setTimeout(function(){window.tnLocate(q.get("from")||"",q.get("mail"))},0)})();

  function paneOf(b){var x=b.querySelector(".pp"),w=b.querySelector(".who"),n=w?w.dataset.from:"";if(x&&x.textContent.trim())return x.textContent.trim();
    return Object.keys(live).filter(function(k){return live[k][0]===n})[0]||""}
  function info(b){var p=paneOf(b),l=live[p],w=b.querySelector(".who");return{pane:l?p:"",key:p||w&&w.dataset.from||"",name:l?l[0]:w?w.dataset.from:"",state:l?l[1]:""}}
  function pill(x){return '<i class="bt-p '+x.state+'">'+(LB[x.state]||"已关")+"</i>"}
  function at(){return window.tnSide&&window.tnSide.session?window.tnSide.session():""}
  function open(pane,mail){if(!window.tnSide)return;if(at()===pane&&(!mail||open.mail===mail)){window.tnSide.close(true);return}
    open.mail=mail;window.tnSide.open("/s/"+encodeURIComponent(pane)+"?embed=1&from="+encodeURIComponent(P)+(mail?"&mail="+encodeURIComponent(mail):""),live[pane][0])}
  function paint(){  // 只加标记和按钮，不搬动消息节点：翻历史、增量刷新照旧认得它们
    if(!c||!live||who!==P)return;
    var rows=[].slice.call(c.children),run=[],now=at();
    function flush(){if(!run.length)return;var last=run[run.length-1],x=info(last),n=run.length,d=last.querySelector("details"),s=last.querySelector("summary");
      run.forEach(function(b){b.classList.toggle("bt-hid",b!==last)});run=[];if(!d||!s)return;
      last.classList.add("bt-pm");last.classList.toggle("bt-pk",n>1);last.classList.toggle("on",!!x.pane&&x.pane===now);
      var sig=[x.pane,x.name,x.state,n,x.pane===now].join("|");if(last._bt===sig)return;last._bt=sig;
      var w=s.querySelector(".who");w.textContent=x.name;w.title=x.pane?"在右侧展开":"会话已关";
      s.querySelectorAll(".bt-p,.bt-n,.bt-o").forEach(function(e){e.remove()});
      w.insertAdjacentHTML("afterend",pill(x)+(n>1?'<span class="bt-n">'+n+" 封</span>":""));
      s.insertAdjacentHTML("beforeend",'<button type="button" class="bt-o"'+(x.pane?"":" disabled")+">"+(x.pane?OPEN+(x.pane===now?"已展开":"右侧展开"):"会话已关")+"</button>");
      var old=d.querySelector(".bt-ins");if(old)old.remove();
      // 藏起来的那几封，截图和「查看完整正文」也带过来
      if(n>1){var box=document.createElement("div");box.className="in bt-ins";last._run.forEach(function(b){var row=document.createElement("div"),t=document.createElement("time"),z=document.createElement("span"),i=b.querySelector(".in:not(.bt-ins)");
        t.textContent=(b.querySelector(".pt")||t).textContent;z.innerHTML=i?i.innerHTML:"";if(b!==last){var g=b.querySelector(".shots");if(g)z.appendChild(g.cloneNode(true));if(b.dataset.contentRef)z.dataset.contentRef=b.dataset.contentRef}row.append(t,z);box.appendChild(row)});d.appendChild(box);if(typeof fullDecorate==="function")fullDecorate(box)}}
    rows.forEach(function(b){if(!b.classList.contains("pline")){flush();return}
      var k=info(b).key;if(run.length&&info(run[0]).key!==k)flush();run.push(b);b._run=run.slice()});flush()}
  function clear(){live=null;who=""}
  document.addEventListener("click",function(e){var t=e.target.closest?e.target:null,b;if(!t||!live||who!==P)return;
    b=t.closest(".bt-o,.bt-pm .who");if(!b||!c||!c.contains(b))return;e.preventDefault();e.stopImmediatePropagation();var m=b.closest(".pline"),x=info(m);if(x.pane)open(x.pane,m.dataset.id)},true);
  document.addEventListener("tn-side",paint);
  mounts.push(function(){if(watch)watch.disconnect();if(who!==P)clear();if(!c)return;watch=new MutationObserver(paint);watch.observe(c,{childList:true});paint()});
  return function(p,d){if(p!==P||!d||!d.enabled||document.body.classList.contains("emb"))return clear();who=p;live=d.live||{};paint();btKids(d)}
})();
""".replace("__OPEN__", icons.svg("panel-right"))
