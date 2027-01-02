"""机器人对话里 @ 同归属的任务会话：工作、个人分开，输入 @ 出名单，上下键选、回车插入。"""
from . import memo, snapshot


def _asks(bot_id):
    """它提的、等用户点头的规矩；读不出来当没有，弹窗里会说明。"""
    try:
        return [{"n": r["n"], "text": r["text"]} for r in memo.read(bot_id)["asks"]]
    except ValueError:
        return []


def mentions_for(pane_id):
    """-> {enabled, hub, tasks, boss, live}：只对机器人开；live 是现在开着的会话 {pane: [名字, 状态]}，来信据此写明来源。"""
    off = {"enabled": False, "hub": "", "tasks": []}
    pid = str(pane_id or "").strip()
    data = snapshot.snapshot() if pid else None
    bot = next((b for b in (data or {}).get("bots") or () if b["pane"] == pid), None)
    if not bot:
        return off
    keys = ("id", "name", "urgent", "waiting", "state", "state_label", "wait_text", "summary",
            "group", "note", "plan", "mins", "mt", "key", "can_send")
    return {"enabled": True, "hub": bot["hub"], "bot": bot["name"], "id": bot["id"], "asks": _asks(bot["id"]), "boss": bot["boss"], "live": data["live"],
            "tasks": [{k: t[k] for k in keys} for t in data["tasks"] if t["hub"] == bot["hub"]]}


CSS = """
#btAtPop[hidden]{display:none!important}
#btAtPop{position:fixed;z-index:60;max-height:240px;overflow:auto;padding:6px;border:1px solid color-mix(in srgb,var(--acc) 55%,var(--line));border-radius:12px;background:var(--card);color:var(--fg);box-shadow:0 -10px 30px rgba(0,0,0,.32)}
.btat-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 8px 6px;margin-bottom:4px;border-bottom:1px solid var(--line);font-size:11px;color:var(--mute)}
.btat-it{display:flex;align-items:center;gap:8px;width:100%;min-height:34px;padding:6px 9px;border:0;border-radius:8px;background:transparent;color:var(--fg);font:inherit;font-size:12.5px;text-align:left;cursor:pointer}
.btat-it:hover,.btat-it.act{background:var(--sel)}
.btat-it b{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:550}
.btat-it small{flex:none;font-size:11px;color:var(--mute)}
.btat-u{flex:none;font-size:10.5px;padding:1px 5px;border-radius:4px;background:color-mix(in srgb,var(--old) 18%,var(--card));color:var(--old);font-weight:700}
@media(max-width:720px){.btat-it{min-height:42px;font-size:13.5px}}
"""

JS = r"""
;(function(){
  function cur(){return P}  // 会话是原地换的，不能只认打开那一刻的
  var got="";
  var tasks=[],enabled=false,loaded=false,hub="",open=false,idx=0,atStart=-1,query="";
  var pop=document.createElement("div");
  pop.id="btAtPop";pop.hidden=true;pop.setAttribute("role","listbox");
  document.body.appendChild(pop);

  function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
  function box(){return document.getElementById("txt")}
  function close(){open=false;atStart=-1;pop.hidden=true}
  function filtered(){
    var q=query.trim().toLowerCase();
    return tasks.filter(function(t){return !q||(t.name+" "+(t.summary||"")).toLowerCase().indexOf(q)>=0});
  }
  function place(){
    var el=box();if(!el)return;
    var r=el.getBoundingClientRect();
    var w=Math.min(540,Math.max(260,r.width));
    pop.style.width=w+"px";
    pop.style.left=Math.max(8,Math.min(window.innerWidth-w-8,r.left))+"px";
    pop.style.bottom=Math.max(12,window.innerHeight-r.top+8)+"px";
  }
  function insertText(tag){
    var el=box();if(!el||atStart<0)return;
    var cur=el.value||"",pos=typeof el.selectionStart==="number"?el.selectionStart:cur.length,next=atStart+tag.length;
    el.value=cur.slice(0,atStart)+tag+cur.slice(pos);
    el.setSelectionRange(next,next);
    close();
    el.dispatchEvent(new Event("input",{bubbles:true}));
    el.focus();
  }
  function render(){
    var list=filtered();
    if(!open||!enabled||!list.length){pop.hidden=true;return}
    if(idx>=list.length)idx=0;
    var hubCn=hub==="personal"?"个人":"工作";
    pop.innerHTML='<div class="btat-hd"><span>艾特'+hubCn+'会话（'+list.length+'）</span><span>↑↓ 选择 · 回车插入</span></div>'
      +list.map(function(t,i){
        var st=t.waiting?(t.state_label+(t.wait_text?" · "+t.wait_text:"")):t.state_label;
        return '<button type="button" class="btat-it'+(i===idx?" act":"")+'" data-at-i="'+i+'">'
          +(t.urgent?'<span class="btat-u">急</span>':'')+'<b>'+esc(t.name)+'</b><small>'+esc(st)+'</small></button>';
      }).join("");
    place();
    pop.hidden=false;
    var actEl=pop.querySelector(".btat-it.act");
    if(actEl&&actEl.scrollIntoView)actEl.scrollIntoView({block:"nearest"});
  }
  function checkInput(){
    var el=box();if(!el||!enabled)return;
    var pos=typeof el.selectionStart==="number"?el.selectionStart:el.value.length;
    var before=el.value.slice(0,pos);
    var hit=before.match(/(?:^|\s)@([^\s@]*)$/);
    if(hit){query=hit[1]||"";atStart=pos-query.length-1;open=true;idx=0;render()}
    else close();
  }
  function load(){
    var p=cur();if(p!==got){got=p;loaded=enabled=false;tasks=[];close()}
    if(!p)return;
    fetch("/bots/mentions?pane="+encodeURIComponent(p),{cache:"no-store",credentials:"same-origin"})
      .then(function(r){return r.ok?r.json():null})
      .then(function(d){if(!d||p!==cur())return;loaded=true;enabled=!!d.enabled;hub=d.hub||"";tasks=d.tasks||[];checkInput();btMemoAsk(p,d);btMail(p,d)})
      .catch(function(){});
  }

  document.addEventListener("input",function(e){
    if(!e.target||e.target.id!=="txt")return;
    if(!loaded||got!==cur()){load();return}
    if(!enabled)return;
    checkInput();
  });
  document.addEventListener("keydown",function(e){
    if(!open||!e.target||e.target.id!=="txt"||e.isComposing||e.keyCode===229)return;
    var list=filtered();if(!list.length)return;
    if(e.key==="ArrowDown"){e.preventDefault();e.stopImmediatePropagation();idx=(idx+1)%list.length;render()}
    else if(e.key==="ArrowUp"){e.preventDefault();e.stopImmediatePropagation();idx=(idx-1+list.length)%list.length;render()}
    else if(e.key==="Enter"||e.key==="Tab"){e.preventDefault();e.stopImmediatePropagation();if(list[idx])insertText("@"+list[idx].name+" ")}
    else if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();close()}
  },true);
  pop.addEventListener("mousedown",function(e){
    var b=e.target.closest&&e.target.closest(".btat-it[data-at-i]");
    if(!b)return;
    e.preventDefault();
    var list=filtered(),it=list[parseInt(b.dataset.atI,10)];
    if(it)insertText("@"+it.name+" ");
  });
  document.addEventListener("click",function(e){if(open&&!e.target.closest("#btAtPop,#txt"))close()});
  document.addEventListener("tower-painted",function(){close();if(got!==cur())load()});  // 换了会话：上一条的弹窗收掉，名单换成这条的
  document.addEventListener("bt-stale",load);  // 右栏刚给会话发了话：别等下一轮，早点看到它开跑
  load();
  setInterval(function(){if(!document.hidden&&(enabled||got!==cur()))load()},15000);
})();
"""


def chat_js():
    return JS
