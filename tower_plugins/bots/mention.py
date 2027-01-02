"""任意会话里 @ 机器人直达投递（休眠自动唤醒、回复原位回显），以及机器人会话里 @ 同归属任务会话。"""
import re
import uuid

from tower_app.features.web.core import mirror_peer_envelope as say
from . import launch, memo, snapshot, store

_STATE_RANK = {"online": 0, "waiting": 1, "running": 2, "sleeping": 3, "offline": 4}
_PANE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def _asks(bot_id):
    """它提的、等用户点头的规矩；读不出来当没有，弹窗里会说明。"""
    try:
        return [{"n": r["n"], "text": r["text"]} for r in memo.read(bot_id)["asks"]]
    except ValueError:
        return []


def _bot_items(data, pane_id):
    """所有可 @ 的机器人（排除当前自己），按在线 > 休眠 > 未启动排序。"""
    bots = [b for b in (data or {}).get("bots") or () if not pane_id or b["pane"] != pane_id]
    bots.sort(key=lambda b: (_STATE_RANK.get(b["state"], 9), b["name"]))
    keys = ("id", "name", "state", "state_label", "role", "pane", "hub", "tone", "self_run")
    return [{**{k: b[k] for k in keys}, "can_call": bool(b["pane"])} for b in bots]


def mentions_for(pane_id):
    """-> {enabled, hub, tasks, bots, ...}：bots 对所有会话都给；enabled/tasks/asks/live 只对机器人会话开。"""
    pid = str(pane_id or "").strip()
    data = snapshot.snapshot() if pid else None
    bots = _bot_items(data, pid)
    bot = next((b for b in (data or {}).get("bots") or () if b["pane"] == pid), None)
    if not bot:
        return {"enabled": False, "hub": "", "tasks": [], "bots": bots}
    keys = ("id", "name", "urgent", "waiting", "state", "state_label", "wait_text", "summary",
            "group", "note", "plan", "mins", "mt", "key", "can_send")
    return {
        "enabled": True, "hub": bot["hub"], "bot": bot["name"], "id": bot["id"],
        "asks": _asks(bot["id"]), "boss": bot["boss"], "live": data["live"], "bots": bots,
        "tasks": [{k: t[k] for k in keys} for t in data["tasks"] if t["hub"] == bot["hub"]],
    }


def call_bot(sender_pane, bot_id, text):
    """从任意会话直达投递给指定机器人；休眠中的由 sessions.send 自动唤醒。"""
    pid = str(sender_pane or "").strip()
    bid = str(bot_id or "").strip()
    body = str(text or "").strip()
    if pid and not _PANE_RE.match(pid):
        raise ValueError("来源会话标识无效")
    if not bid:
        raise ValueError("请先选要呼叫的机器人")
    if not body:
        raise ValueError("请先写要发给它的内容")
    data = snapshot.snapshot()
    if data is None:
        raise launch.Refused("会话服务暂不可用，请稍后再试", 503)
    bot = next((b for b in data["bots"] if b["id"] == bid), None)
    if not bot:
        raise launch.Refused("没有这个机器人，刷新一下再试", 404)
    if pid and bot["pane"] == pid:
        raise launch.Refused("不能 @ 当前这个会话自己", 400)
    if not bot["pane"]:
        why = bot["self_run"] or f"「{bot['name']}」还没启动，请先在侧栏点它启动"
        raise launch.Refused(why, 409)
    live_sender = data["live"].get(pid) if pid else None
    reply_pane = pid if live_sender else ""
    sender_name = live_sender[0] if live_sender else "其他会话"
    wrapped = say.envelope(sender_name, body, reply_pane)
    max_say = getattr(snapshot.sessions, "MAX_SAY", 4000)
    if len(wrapped) > max_say:
        raise ValueError("消息太长，请精简一点再发")
    was_sleeping = bot["state"] == "sleeping"
    run_id = uuid.uuid4().hex[:8]
    status, detail = snapshot.sessions.send(bot["pane"], wrapped)
    if status not in (200, 202):
        store.log_event(run_id, "call", f"from={reply_pane or '-'} to={bot['id']} status={status}", ok=False)
        code = int(status) if isinstance(status, int) and 400 <= status < 600 else 502
        raise launch.Refused(str(detail or "没发出去，请稍后再试"), code)
    store.log_event(run_id, "call", f"from={reply_pane or '-'} to={bot['id']} woke={int(was_sleeping)} status={status}")
    snapshot.invalidate_cache()
    return {"ok": True, "id": bot["id"], "bot": bot["name"], "pane": bot["pane"], "woke": was_sleeping}


CSS = """
#btAtPop[hidden],#btAtBar[hidden]{display:none!important}
#btAtPop{position:fixed;z-index:65;max-height:280px;overflow:auto;padding:6px;border:1px solid color-mix(in srgb,var(--acc) 55%,var(--line));border-radius:12px;background:var(--card);color:var(--fg);box-shadow:0 -10px 30px rgba(0,0,0,.32)}
.btat-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 8px 6px;margin-bottom:4px;border-bottom:1px solid var(--line);font-size:11px;color:var(--mute)}
.btat-sec{padding:5px 8px 2px;font-size:11px;font-weight:600;color:var(--faint)}
.btat-it{display:flex;align-items:center;gap:8px;width:100%;min-height:36px;padding:6px 9px;border:0;border-radius:8px;background:transparent;color:var(--fg);font:inherit;font-size:12.5px;text-align:left;cursor:pointer}
.btat-it:hover,.btat-it.act{background:var(--sel)}
.btat-it.dis{opacity:.58}
.btat-it .btat-m{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
.btat-it b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.btat-it .btat-r{font-size:11.5px;color:var(--mute);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.btat-it small{flex:none;font-size:11px;color:var(--mute);white-space:nowrap}
.btat-it small.slp{color:var(--wait);font-weight:600}.btat-it small.run{color:var(--run);font-weight:600}
.btat-u{flex:none;font-size:10.5px;padding:1px 5px;border-radius:4px;background:color-mix(in srgb,var(--old) 18%,var(--card));color:var(--old);font-weight:700}
.btat-bar{display:flex;align-items:center;gap:8px;margin:4px var(--col) 4px;padding:6px 10px 6px 12px;border:1px solid color-mix(in srgb,var(--acc) 36%,var(--line));border-radius:11px;background:color-mix(in srgb,var(--acc) 9%,var(--card));color:var(--fg);font:12.5px/1.4 var(--sans);box-sizing:border-box;flex-wrap:wrap}
.btat-chip{display:inline-flex;align-items:center;gap:5px;padding:2px 6px 2px 9px;border-radius:99px;background:var(--card);border:1px solid color-mix(in srgb,var(--acc) 42%,var(--line));color:var(--acc);font-weight:600;white-space:nowrap}
.btat-chip button{width:18px;height:18px;padding:0;border:0;border-radius:50%;background:none;color:var(--mute);font:700 13px/1 var(--sans);cursor:pointer;display:grid;place-items:center}
.btat-chip button:hover{background:var(--sel);color:var(--fg)}
.btat-note{flex:1;min-width:120px;color:var(--mute);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.btat-note.wake{color:var(--wait);font-weight:500}.btat-note.err{color:var(--old);font-weight:500}
.btat-sw{flex:none;height:26px;padding:0 9px;border:1px solid var(--line);border-radius:7px;background:var(--card);color:var(--fg);font:500 12px/1 var(--sans);cursor:pointer}
.btat-sw:hover{background:var(--sel)}
#say.bt-at-on{border-color:color-mix(in srgb,var(--acc) 72%,var(--line))!important;box-shadow:0 0 0 2px color-mix(in srgb,var(--acc) 16%,transparent)!important}
#say.bt-at-on button[type=submit]{width:auto!important;min-width:40px;padding:0 12px!important;border-radius:99px!important;background:var(--acc)!important;color:var(--acc-fg,#fff)!important;display:inline-flex;align-items:center;justify-content:center;font:600 12.5px/1 var(--sans)}
#say.bt-at-on button[type=submit] svg{display:none}
#say.bt-at-on button[type=submit]::after{content:attr(data-bt-send);white-space:nowrap}
.btat-rc{margin:8px 0;padding:9px 12px;border:1px solid color-mix(in srgb,var(--acc) 32%,var(--line));border-radius:12px;background:color-mix(in srgb,var(--acc) 6%,var(--card));font:13px/1.5 var(--sans);color:var(--fg)}
.btat-rc-h{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--mute)}
.btat-rc-h b{color:var(--acc);font-weight:600}
.btat-rc-b{margin-top:4px;white-space:pre-wrap;overflow-wrap:anywhere}
.btat-rc-go{margin-left:auto;height:26px;padding:0 9px;border:0;border-radius:7px;background:color-mix(in srgb,var(--acc) 14%,transparent);color:var(--acc);font:600 12px/1 var(--sans);cursor:pointer}
.btat-rc-go:hover{background:color-mix(in srgb,var(--acc) 22%,transparent)}
@media(max-width:899px),(pointer:coarse){.btat-it{min-height:44px;font-size:13.5px}.btat-sw,.btat-rc-go{min-height:40px}.btat-chip button{position:relative;width:28px;height:28px}.btat-chip button::after{content:"";position:absolute;inset:-6px}}
"""

JS = r"""
;(function(){
  function cur(){return P}  // 会话是原地换的，不能只认打开那一刻的
  var got="",bots=[],tasks=[],enabled=false,loaded=false,hub="",open=false,idx=0,atStart=-1,query="";
  var target=null,busy=false,errMsg="",ime=false;
  var pop=document.createElement("div");
  pop.id="btAtPop";pop.hidden=true;pop.setAttribute("role","listbox");
  document.body.appendChild(pop);

  function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
  function box(){return document.getElementById("txt")}
  function form(){return document.getElementById("say")}
  function bar(){
    var f=form(),el=document.getElementById("btAtBar");
    if(!f||!f.parentNode)return null;
    if(!el){el=document.createElement("div");el.id="btAtBar";el.className="btat-bar";el.hidden=true;f.parentNode.insertBefore(el,f)}
    return el;
  }
  function close(){open=false;atStart=-1;pop.hidden=true}
  function clearTarget(){
    target=null;errMsg="";
    var el=document.getElementById("btAtBar"),f=form();
    if(el){el.hidden=true;el.innerHTML=""}
    if(f){f.classList.remove("bt-at-on");var s=f.querySelector("button[type=submit]");if(s)s.removeAttribute("data-bt-send")}
  }
  function paintBar(){
    var el=bar(),f=form();if(!el||!f)return;
    if(!target){clearTarget();return}
    var wake=target.state==="sleeping";
    var note=errMsg?errMsg:(wake?"它正在休眠，发送将自动唤醒并投递":"直达投递给它，不打扰当前会话");
    var ncls=errMsg?" err":wake?" wake":"";
    el.innerHTML='<span class="btat-chip">@'+esc(target.name)+'<button type="button" data-btat="clear" aria-label="取消 @">×</button></span>'
      +'<span class="btat-note'+ncls+'">'+esc(note)+"</span>"
      +'<button type="button" class="btat-sw" data-btat="quote" title="改回正文引用，发给当前会话">仅引用</button>';
    el.hidden=false;
    f.classList.add("bt-at-on");
    var s=f.querySelector("button[type=submit]");
    if(s)s.setAttribute("data-bt-send",busy?"发送中…":wake?"唤醒并发送":"发给 "+target.name);
  }
  function items(){
    var q=query.trim().toLowerCase(),out=[];
    bots.forEach(function(b){
      if(!q||(b.name+" "+(b.role||"")).toLowerCase().indexOf(q)>=0)out.push({kind:"bot",it:b});
    });
    if(enabled){
      tasks.forEach(function(t){
        if(!q||(t.name+" "+(t.summary||"")).toLowerCase().indexOf(q)>=0)out.push({kind:"task",it:t});
      });
    }
    return out;
  }
  function place(){
    var el=box();if(!el)return;
    var r=el.getBoundingClientRect();
    var w=Math.min(540,Math.max(260,r.width));
    pop.style.width=w+"px";
    pop.style.left=Math.max(8,Math.min(window.innerWidth-w-8,r.left))+"px";
    pop.style.bottom=Math.max(12,window.innerHeight-r.top+8)+"px";
  }
  function removeAtToken(){
    var el=box();if(!el||atStart<0)return;
    var v=el.value||"",pos=typeof el.selectionStart==="number"?el.selectionStart:v.length;
    el.value=v.slice(0,atStart)+v.slice(pos);
    el.setSelectionRange(atStart,atStart);
    el.dispatchEvent(new Event("input",{bubbles:true}));
  }
  function insertText(tag){
    var el=box();if(!el||atStart<0)return;
    var v=el.value||"",pos=typeof el.selectionStart==="number"?el.selectionStart:v.length,next=atStart+tag.length;
    el.value=v.slice(0,atStart)+tag+v.slice(pos);
    el.setSelectionRange(next,next);
    close();
    el.dispatchEvent(new Event("input",{bubbles:true}));
    el.focus();
  }
  function pick(entry){
    if(!entry)return;
    if(entry.kind==="task"){insertText("@"+entry.it.name+" ");return}
    var b=entry.it;
    if(!b.can_call){
      close();
      if(typeof ltToast==="function")ltToast(b.self_run||("「"+b.name+"」还没启动，请先在侧栏点它启动"));
      return;
    }
    removeAtToken();
    close();
    var haExit=document.querySelector("#haTbar button");if(haExit)haExit.click();  // 与总管「下属在问」接管互斥
    target=b;errMsg="";
    paintBar();
    var el=box();if(el)el.focus();
  }
  function render(){
    var list=items();
    if(!open||!list.length){pop.hidden=true;return}
    var slp=document.getElementById("slp");if(slp&&!slp.hidden)slp.hidden=true;
    if(idx>=list.length)idx=0;
    var html='<div class="btat-hd"><span>@ 机器人'+(enabled?" / 会话":"")+"（"+list.length+'）</span><span>↑↓ 选择 · 回车确认</span></div>';
    var hasBot=list.some(function(x){return x.kind==="bot"}),hasTask=list.some(function(x){return x.kind==="task"});
    var sec="";
    list.forEach(function(entry,i){
      if(hasBot&&hasTask&&entry.kind!==sec){
        sec=entry.kind;
        html+='<div class="btat-sec">'+(sec==="bot"?"机器人（直达投递）":"同归属"+(hub==="personal"?"个人":"工作")+"会话（插入引用）")+"</div>";
      }
      if(entry.kind==="bot"){
        var b=entry.it,scls=b.state==="sleeping"?" slp":b.state==="running"?" run":"";
        var st=b.state==="sleeping"?"休眠 · 自动唤醒":b.state_label;
        html+='<button type="button" class="btat-it'+(i===idx?" act":"")+(b.can_call?"":" dis")+'" data-at-i="'+i+'">'
          +'<span class="btat-m"><b>'+esc(b.name)+'</b>'+(b.role?'<span class="btat-r">'+esc(b.role)+"</span>":"")+"</span>"
          +'<small class="'+scls+'">'+esc(st)+"</small></button>";
      }else{
        var t=entry.it,st=t.waiting?(t.state_label+(t.wait_text?" · "+t.wait_text:"")):t.state_label;
        html+='<button type="button" class="btat-it'+(i===idx?" act":"")+'" data-at-i="'+i+'">'
          +(t.urgent?'<span class="btat-u">急</span>':"")+'<span class="btat-m"><b>'+esc(t.name)+'</b></span><small>'+esc(st)+"</small></button>";
      }
    });
    pop.innerHTML=html;
    place();
    pop.hidden=false;
    var actEl=pop.querySelector(".btat-it.act");
    if(actEl&&actEl.scrollIntoView)actEl.scrollIntoView({block:"nearest"});
  }
  function checkInput(){
    if(ime)return;
    var el=box();if(!el)return;
    var v=el.value||"";
    if(/^[/、]/.test(v)){close();return}  // 开头打 / 或顿号是常用词/指令，绝不抢占
    var pos=typeof el.selectionStart==="number"?el.selectionStart:v.length;
    var before=v.slice(0,pos);
    var hit=before.match(/(?:^|\s)[@＠]([^\s@＠]*)$/);
    if(hit&&(bots.length||(enabled&&tasks.length))){query=hit[1]||"";atStart=pos-query.length-1;open=true;idx=0;render()}
    else close();
  }
  function appendReceipt(res,text){
    if(typeof c==="undefined"||!c)return;
    var row=document.createElement("div");row.className="btat-rc";
    var sideBtn=window.tnSide&&res.pane?'<button type="button" class="btat-rc-go" data-btat-open="'+esc(res.pane)+'" data-btat-nm="'+esc(res.bot)+'">右侧展开</button>':"";
    row.innerHTML='<div class="btat-rc-h"><b>已发给 @'+esc(res.bot)+"</b><span>"+(res.woke?"已自动唤醒并送达":"已送达 · 未打扰当前会话")+"</span>"+sideBtn+"</div>"
      +'<div class="btat-rc-b">'+esc(text)+"</div>";
    c.appendChild(row);
    if(typeof down==="function")down(false);
  }
  function load(){
    var p=cur();if(p!==got){got=p;loaded=enabled=false;bots=[];tasks=[];close();clearTarget()}
    if(!p)return;
    fetch("/bots/mentions?pane="+encodeURIComponent(p),{cache:"no-store",credentials:"same-origin"})
      .then(function(r){return r.ok?r.json():null})
      .then(function(d){
        if(!d||p!==cur())return;
        loaded=true;enabled=!!d.enabled;hub=d.hub||"";bots=d.bots||[];tasks=d.tasks||[];
        if(target){
          var fresh=bots.find(function(x){return x.id===target.id});
          if(!fresh||!fresh.can_call){var gone=target.name;clearTarget();if(typeof ltToast==="function")ltToast("「"+gone+"」已下线或不可呼叫")}
          else{target=fresh;paintBar()}
        }
        checkInput();
        if(typeof btMemoAsk==="function")btMemoAsk(p,d);
        if(typeof btMail==="function")btMail(p,d);
      })
      .catch(function(){});
  }

  document.addEventListener("compositionstart",function(e){if(e.target&&e.target.id==="txt")ime=true});
  document.addEventListener("compositionend",function(e){if(e.target&&e.target.id==="txt"){ime=false;setTimeout(checkInput,0)}});
  document.addEventListener("input",function(e){
    if(!e.target||e.target.id!=="txt")return;
    if(!loaded||got!==cur()){load();return}
    checkInput();
  });
  document.addEventListener("keydown",function(e){
    if(!e.target||e.target.id!=="txt"||e.isComposing||e.keyCode===229||ime)return;
    if(open){
      var list=items();if(!list.length)return;
      if(e.key==="ArrowDown"){e.preventDefault();e.stopImmediatePropagation();idx=(idx+1)%list.length;render()}
      else if(e.key==="ArrowUp"){e.preventDefault();e.stopImmediatePropagation();idx=(idx-1+list.length)%list.length;render()}
      else if(e.key==="Enter"||e.key==="Tab"){e.preventDefault();e.stopImmediatePropagation();if(list[idx])pick(list[idx])}
      else if(e.key==="Escape"){
        if(document.querySelector("dialog[open],#cfm:not([hidden]),#bt-card-veil:not([hidden])"))return;
        e.preventDefault();e.stopImmediatePropagation();close();
      }
      return;
    }
    if(e.key==="Backspace"&&target&&!e.target.value){clearTarget()}
  },true);
  document.addEventListener("submit",function(e){
    var f=form();if(!f||e.target!==f||!target)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(busy)return;
    var el=box(),text=(el&&el.value||"").trim();
    if(!text){errMsg="请先写要发给它的内容";paintBar();if(el)el.focus();return}
    var who=target,p0=cur();
    busy=true;errMsg="";paintBar();
    fetch("/bots/call",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify({pane:p0,bot_id:who.id,text:text})})
      .then(function(r){return r.json().catch(function(){return{}}).then(function(d){return{ok:r.ok&&d.ok!==false,d:d}})},function(){return{ok:false,d:{error:"网络断了，不确定发出去没有"}}})
      .then(function(res){
        busy=false;
        if(p0!==cur())return;
        if(!res.ok){errMsg=res.d.error||"没发出去，请重试";paintBar();return}
        if(el){el.value="";el.dispatchEvent(new Event("input",{bubbles:true}))}
        clearTarget();
        appendReceipt(res.d,text);
        if(typeof ltToast==="function")ltToast(res.d.woke?"已唤醒并发送给 "+res.d.bot:"已发送给 "+res.d.bot);
        document.dispatchEvent(new Event("bt-stale"));
      });
  },true);
  pop.addEventListener("mousedown",function(e){
    var b=e.target.closest&&e.target.closest(".btat-it[data-at-i]");
    if(!b)return;
    e.preventDefault();
    var list=items(),entry=list[parseInt(b.dataset.atI,10)];
    if(entry)pick(entry);
  });
  window.addEventListener("keydown",function(e){
    if(!open||e.isComposing||e.keyCode===229||ime||e.key!=="Escape")return;
    if(document.querySelector("dialog[open],#cfm:not([hidden]),#bt-card-veil:not([hidden])"))return;
    e.preventDefault();e.stopImmediatePropagation();close();
  },true);
  var prevEsc=window.tnEsc;
  window.tnEsc=function(e){if(open){close();e.preventDefault();e.stopImmediatePropagation();return true}return prevEsc?prevEsc(e):false};
  document.addEventListener("click",function(e){
    if(target&&e.target.closest&&e.target.closest(".ha-q.can-wr"))clearTarget();  // 用户点下属答题接管主框时，自动让出 @ 接管
  },true);
  document.addEventListener("click",function(e){
    var act=e.target.closest&&e.target.closest("[data-btat]");
    if(act){
      var k=act.dataset.btat;
      if(k==="clear"){clearTarget();var el=box();if(el)el.focus();return}
      if(k==="quote"&&target){
        var el=box(),tag="@"+target.name+" ";
        clearTarget();
        if(el){el.value=tag+(el.value||"");el.setSelectionRange(tag.length,tag.length);el.dispatchEvent(new Event("input",{bubbles:true}));el.focus()}
        return;
      }
    }
    var go=e.target.closest&&e.target.closest("[data-btat-open]");
    if(go&&window.tnSide){window.tnSide.open("/s/"+encodeURIComponent(go.dataset.btatOpen)+"?embed=1&from="+encodeURIComponent(cur()),go.dataset.btatNm||"");return}
    if(open&&!e.target.closest("#btAtPop,#txt"))close();
  });
  document.addEventListener("tower-painted",function(){close();clearTarget();if(got!==cur())load()});
  document.addEventListener("bt-stale",load);
  load();
  setInterval(function(){if(!document.hidden&&cur())load()},15000);
})();
"""


def chat_js():
    return JS
