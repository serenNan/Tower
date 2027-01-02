"""额度页上的「派活分工」卡：个人/工作两组，每组组长、执行者各选 类型 / 模型 / 档位（下拉，末尾「自定义…」才出文本框）。
读写交 dispatch_roles，POST /quota/roles。

POST 两种形状，都远小于 mirror_req._json(256)：
  单字段 {scope, role, field, value}；换类型/同步/agy 家族+档位合成时整行 {scope, role, fields:{kind, model, effort}}（后端 save 一次原子写，不会写出半截错配）。"""
import html
import json
import os
import re
from pathlib import Path

from tower_plugins.hub.dispatch import dispatch_roles
from tower_app.features.sessions import claude_models, role_models

CUSTOM = "__custom__"
CODEX_POOL = "codex_pool"
POOL_PREFIX = "pool:"
FIELD_LABELS = (("kind", "类型"), ("model", "模型"), ("effort", "档位"))
_DS = dispatch_roles.LEGACY["ds"]

# (家族 ID, 显示名, 支持的档位元组, 切到此家族时的默认档位)。只在从没采到过 agy 自己的清单时兜底，平时用 role_models.agy()
AGY_FAMILIES = (
    ("gemini-4-neon", "Gemini 4 Neon", ("low", "medium", "high", "xhigh"), "medium"),
    ("gemini-3.8-flash", "Gemini 3.8 Flash", ("low", "medium", "high"), "medium"),
    ("gemini-4-argon", "Gemini 4 Argon", ("low", "medium", "high"), "medium"),
    ("gemini-4-hydrogen", "Gemini 4 Hydrogen", ("low", "medium", "high", "xhigh"), "medium"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5", ("low", "medium", "high"), "medium"),
    ("claude-opus-5-5", "Claude Opus 5.5", ("low", "medium", "high"), "medium"),
    ("gpt-oss-120b", "GPT-OSS 120B", ("medium",), "medium"),
    ("gemini-pro-orchestrator-neon", "Orchestrator (Neon)", (), ""),
    ("gemini-pro-orchestrator-g1-pro", "Orchestrator (Argon)", (), ""),
)

_EFF_DEFAULT = [["", "默认"], ["low", "low"], ["medium", "medium"], ["high", "high"], ["xhigh", "xhigh"]]
_EFF_CLAUDE = _EFF_DEFAULT + [["max", "max"]]
_EFF_CODEX = _EFF_CLAUDE + [["ultra", "ultra"]]   # 清单里没有的模型给全部档位；有的按它自己的来（codex_efforts）
_EFF_PI = [["", "默认"], ["off", "off"], ["minimal", "minimal"], ["low", "low"], ["medium", "medium"],
           ["high", "high"], ["xhigh", "xhigh"], ["max", "max"]]

PRESETS = {
    "kinds": [["claude", "Claude"], ["codex", "Codex 官方"], [CODEX_POOL, "Codex 号池"], ["pi", "DeepSeek (pi)"],
              ["agy", "Antigravity (agy)"]],
    "models": {
        "codex": [["gpt-6.2-sol", "GPT-6.2 Sol"], [dispatch_roles.LEGACY["codex"][1], "GPT-6.1 Sol"],
                  ["pool:gpt-6-astra", "号池 · GPT-6 Astra"], ["pool:gpt-6.2-astra", "号池 · GPT-6.2 Astra"],
                  ["pool:gpt-6-luna", "号池 · GPT-6 Luna"], ["gpt-6.3-astra", "GPT-6.3 Astra"],
                  ["pool:gpt-6.3-astra", "号池 · GPT-6.3 Astra"]],
        "pi": [[_DS[1], "DeepSeek V4.1 Flash"]],
        "agy": [[fid, label] for fid, label, _, _ in AGY_FAMILIES],
    },
    "efforts": _EFF_DEFAULT,
    "kind_efforts": {
        "claude": _EFF_CLAUDE,
        "codex": _EFF_CODEX,
        "pi": _EFF_PI,
    },
    "codex_efforts": {},
    "agy_efforts": {fid: list(effs) for fid, _, effs, _ in AGY_FAMILIES},
    "agy_default_effort": {fid: deff for fid, _, _, deff in AGY_FAMILIES},
    # 换类型时模型/档位一并写成该类型默认，避免 claude + deepseek 模型这种错配
    "defaults": {
        "claude": list(dispatch_roles.LEGACY["claude"][1:]),
        "codex": ["gpt-6.2-sol", "medium"],
        CODEX_POOL: ["pool:gpt-6.3-astra", "medium"],
        "pi": list(_DS[1:]),
        "agy": ["gemini-4-neon-medium", ""],
    },
    "no_effort": [],
    "herdr_kinds": list(dispatch_roles.HERDR_KINDS),
    "scope_labels": dict(dispatch_roles.LABELS),
}

CARD_SCOPES = ("work", "personal")
CODEX_SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@/+-]*")


def _codex_visible_models():
    """先用看板自动采集的清单；没采到过才读 Codex 自己的旧缓存（它可能很久不更新）。"""
    if got := role_models.codex():
        return got
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    try:
        data = json.loads((home / "models_cache.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("models") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    options = []
    for entry in items:
        if not isinstance(entry, dict) or entry.get("visibility") != "list":
            continue
        slug = entry.get("slug")
        if not isinstance(slug, str) or not slug or len(slug.encode("utf-8", "replace")) > dispatch_roles.MAX_LEN:
            continue
        if slug.startswith("pool:") or not CODEX_SLUG_RE.fullmatch(slug):
            continue
        name = entry.get("display_name")
        label = name.strip() if isinstance(name, str) and name.strip() else slug
        options.append((slug, label))
    return options


def _codex_channel_models(visible, pooled):
    options, seen = [], set()
    for slug, label in visible:
        if not pooled:
            if slug not in seen:
                seen.add(slug)
                options.append([slug, label])
        elif len(f"pool:{slug}".encode("utf-8", "replace")) <= dispatch_roles.MAX_LEN and slug not in seen:
            seen.add(slug)
            options.append([slug, label])
    for value, text in PRESETS["models"]["codex"]:
        is_pool = value.startswith(POOL_PREFIX)
        if is_pool != pooled:
            continue
        bare = value[len(POOL_PREFIX):] if is_pool else value
        label = text[len("号池 · "):] if is_pool and text.startswith("号池 · ") else text
        if bare not in seen:
            seen.add(bare)
            options.append([bare, label])
    return options


def _presets():
    """页面用的预设：模型每次现取（role_models），取不到的那一家用 PRESETS 里的内置清单。"""
    visible = _codex_visible_models()
    agy = role_models.agy() or AGY_FAMILIES
    pi = role_models.pi()
    pi += [m for m in PRESETS["models"]["pi"] if m[0] not in {v for v, _ in pi}]
    presets = dict(PRESETS, codex_efforts=role_models.codex_efforts(), agy_efforts={fid: list(effs) for fid, _, effs, _ in agy},
                   agy_default_effort={fid: deff for fid, _, _, deff in agy})
    presets["models"] = {"claude": role_models.claude(), "codex": _codex_channel_models(visible, False),
                         CODEX_POOL: _codex_channel_models(visible, True), "pi": pi,
                         "agy": [[fid, label] for fid, label, _, _ in agy]}
    if not _agy_split(PRESETS["defaults"]["agy"][0], presets["agy_efforts"])[2]:  # 内置默认没了：同家族换档，家族也没了就用清单里第一个
        fid, _, _, deff = next((x for x in agy if x[0] == AGY_FAMILIES[0][0]), agy[0])
        presets["defaults"] = dict(PRESETS["defaults"], agy=[f"{fid}-{deff}" if deff else fid, ""])
    return presets

CSS = """.dr{margin:6px 4px 12px;padding:13px 14px;border:1px solid var(--line);border-radius:12px;background:var(--card)}
.dr-hd{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 12px;margin-bottom:10px}
.dr-hd-l{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px}
.dr h2{font:600 var(--fz-h)/1.25 var(--sans);margin:0}
.dr-sub{font-size:var(--fz-xs);color:var(--mute)}
.dr-note{margin:0;font-size:var(--fz-xs);color:var(--mute);padding:3px 9px;border-radius:999px;background:var(--sunk);line-height:1.4;max-width:100%;overflow-wrap:anywhere}
.dr-note:empty{padding:0}
.dr-note.ok{background:var(--add-bg);color:var(--add-fg)}
.dr-note.bad{background:var(--del-bg);color:var(--del-fg)}
.dr-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.dr-scope{min-width:0;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);display:flex;flex-direction:column;gap:8px}
.dr-sh{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dr-sh h3{font:600 var(--fz-s)/1.2 var(--sans);margin:0}
.dr-mode{font-size:var(--fz-xs);padding:1px 8px;border-radius:999px;background:var(--sunk);color:var(--mute)}
.dr-mode.solo{background:var(--add-bg);color:var(--add-fg)}
.dr-sync{margin-left:auto;min-height:26px;padding:0 9px;border:1px solid var(--line);border-radius:999px;background:transparent;color:var(--mute);font:inherit;font-size:var(--fz-xs);cursor:pointer}
.dr-sync:hover{border-color:var(--acc);color:var(--fg)}
.dr-sync[hidden]{display:none}
.dr-row{display:flex;flex-direction:column;gap:6px;padding-top:8px;border-top:1px solid var(--line)}
.dr-meta{display:flex;align-items:center;justify-content:space-between;gap:6px 10px;flex-wrap:wrap}
.dr-role{font-size:var(--fz-xs);font-weight:600;color:var(--fg)}
.dr-q{display:inline-flex;align-items:center;gap:5px;font-size:var(--fz-xs);color:var(--mute);padding:1px 8px;border-radius:999px;background:var(--sunk);max-width:100%;overflow-wrap:anywhere}
.dr-q i{width:7px;height:7px;border-radius:50%;flex:none;background:var(--idle)}
.dr-q.g i{background:var(--run)}.dr-q.o i{background:var(--wait)}.dr-q.r i{background:var(--old)}
.dr-q.r{background:var(--del-bg);color:var(--del-fg)}
.dr-q.o{background:var(--waitbg);color:var(--you)}
.dr-q[hidden]{display:none}
.dr-fields{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr) minmax(0,.78fr);gap:8px;align-items:start}
.dr-fields.no-eff{grid-template-columns:minmax(0,1fr) minmax(0,1.6fr)}
.dr-f[hidden]{display:none}
.dr-f{min-width:0;display:flex;flex-direction:column;gap:3px;font-size:var(--fz-xs);color:var(--mute)}
.dr-f select,.dr-f input{width:100%;min-width:0;min-height:36px;padding:0 8px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s)}
.dr-f select:hover,.dr-f input:hover{border-color:var(--faint)}
.dr-f select:focus-visible,.dr-f input:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.dr-f input{margin-top:4px;font-family:var(--mono);font-size:var(--fz-xs)}
.dr-warn{font-size:var(--fz-xs);line-height:1.4;padding:5px 8px;border-radius:7px;background:var(--del-bg);color:var(--del-fg)}
.dr-warn[hidden]{display:none}
.dr-cmd{margin-top:10px;border-top:1px solid var(--line);padding-top:8px}
.dr-cmd summary{cursor:pointer;font-size:var(--fz-xs);color:var(--mute);user-select:none}
.dr-cmd summary:hover{color:var(--fg)}
.dr-cmd pre{margin:6px 0 0;padding:8px 10px;border-radius:8px;background:var(--code);font:var(--fz-xs)/1.55 var(--mono);color:var(--fg);white-space:pre-wrap;overflow-wrap:anywhere}
@media (max-width:860px){.dr-grid{grid-template-columns:minmax(0,1fr)}}
@media (max-width:520px){.dr{margin:6px 2px 10px;padding:11px 10px}.dr-scope{padding:9px 10px}
.dr-fields{grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr)}
.dr-fields .dr-f[data-f="model"]{grid-column:1 / -1;order:2}
.dr-fields .dr-f[data-f="kind"]{order:1}.dr-fields .dr-f[data-f="effort"]{order:1}
.dr-fields.no-eff{grid-template-columns:minmax(0,1fr)}
.dr-fields.no-eff .dr-f[data-f="model"]{order:2}}"""

JS = """<script>(function(){var box=document.getElementById("dr"),note=document.getElementById("drn");if(!box)return;
var TIP=note.textContent,P=JSON.parse(box.dataset.presets),ST=JSON.parse(box.dataset.roles),SUM=JSON.parse(box.dataset.summary||"{}");
var C="__custom__",HK=P.herdr_kinds||[],SL=P.scope_labels||{};
function say(t,cls){note.textContent=t;note.className="dr-note"+(cls?" "+cls:"")}
function esc(s){return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;")}
function hhmm(){var d=new Date();return String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0")}
function agySplit(m){
  m=String(m||"");
  if(P.agy_efforts&&Object.prototype.hasOwnProperty.call(P.agy_efforts,m))return{fam:m,eff:"",hit:true};
  var idx=m.lastIndexOf("-");
  if(idx>0){var fam=m.slice(0,idx),eff=m.slice(idx+1),es=P.agy_efforts&&P.agy_efforts[fam];
    if(es&&es.indexOf(eff)>=0)return{fam:fam,eff:eff,hit:true}}
  return{fam:m,eff:"",hit:false};
}
function agyGroup(m){
  m=String(m||"").toLowerCase();
  if(m.indexOf("argon")>=0||m.indexOf("g1-pro")>=0)return"argon";
  if(m.indexOf("claude")>=0||m.indexOf("gpt")>=0)return"claude_gpt";
  return"gemini";
}
function opts(list,val,allowCustom){
  var h="",hit=false;
  list.forEach(function(o){var s=o[0]===val;hit=hit||s;h+='<option value="'+esc(o[0])+'"'+(s?" selected":"")+">"+esc(o[1])+"</option>"});
  if(allowCustom!==false)h+='<option value="'+C+'"'+(hit?"":" selected")+">自定义…</option>";
  return{html:h,custom:!hit};
}
function quotaFor(r){
  if(!SUM||typeof SUM!=="object")return null;
  if(r.kind==="agy"){var ag=SUM.agy;return ag?ag[agyGroup(r.model)]||null:null}
  return SUM[shownKind(r)]||null;
}
function paintQuota(row,r){
  var qEl=row.querySelector(".dr-q"),wEl=row.querySelector(".dr-warn");
  var badKind=HK.length&&HK.indexOf(r.kind)<0;
  var q=quotaFor(r);
  if(qEl){
    if(badKind){qEl.className="dr-q r";qEl.innerHTML="<i></i>herdr 不支持该类型";qEl.hidden=false}
    else if(q&&q.text){qEl.className="dr-q"+(q.cls?" "+q.cls:"");qEl.innerHTML="<i></i>"+esc(q.text+(q.stale?" · 旧":""));qEl.hidden=false}
    else{qEl.hidden=true}
  }
  if(wEl){
    if(badKind){wEl.textContent="⚠ herdr 不支持类型「"+r.kind+"」，新开线会失败";wEl.hidden=false}
    else{wEl.textContent="";wEl.hidden=true}
  }
}
function fill(row,r){
  var kSel=row.querySelector('select[data-field="kind"]'),kInp=row.querySelector('input[data-field="kind"]');
  var mSel=row.querySelector('select[data-field="model"]'),mInp=row.querySelector('input[data-field="model"]');
  var eSel=row.querySelector('select[data-field="effort"]'),eInp=row.querySelector('input[data-field="effort"]');
  var efBox=row.querySelector('.dr-f[data-f="effort"]'),fieldsBox=row.querySelector(".dr-fields");
  var sk=shownKind(r),sm=shownModel(r);
  var ko=opts(P.kinds,sk,true);kSel.innerHTML=ko.html;kInp.hidden=!ko.custom;kInp.value=r.kind;
  if(r.kind==="agy"){
    var sp=agySplit(r.model),mo=opts(P.models.agy||[],sp.hit?sp.fam:r.model,true);
    mSel.innerHTML=mo.html;mInp.hidden=!mo.custom;mInp.value=r.model;
    var es=sp.hit?(P.agy_efforts[sp.fam]||[]):[];
    if(es.length){
      var eo=opts(es.map(function(x){return[x,x]}),sp.eff,false);
      eSel.innerHTML=eo.html;eInp.hidden=true;eInp.value=sp.eff;efBox.hidden=false;
    }else{efBox.hidden=true;eInp.hidden=true}
  }else{
    var mlist=sk==="codex_pool"?(P.models.codex_pool||[]):(P.models[r.kind]||[]);
    var mo2=opts(mlist,sm,true);
    mSel.innerHTML=mo2.html;mInp.hidden=!mo2.custom;mInp.value=sm;
    var hideEff=(P.no_effort||[]).indexOf(r.kind)>=0;
    var eList=effortsFor(r);
    var eo2=opts(eList,r.effort,true);
    eSel.innerHTML=eo2.html;eInp.hidden=!eo2.custom;eInp.value=r.effort;efBox.hidden=hideEff;
  }
  if(fieldsBox)fieldsBox.classList.toggle("no-eff",efBox.hidden);
  paintQuota(row,r);
}
function sameRole(a,b){return a.kind===b.kind&&a.model===b.model&&a.effort===b.effort}
function shownKind(r){return r.kind==="codex"&&String(r.model||"").indexOf("pool:")===0?"codex_pool":r.kind}
function shownModel(r){
  var m=String(r.model||""),f=r.kind==="claude"&&/^claude-([a-z]+)-\\d{1,2}(-\\d{1,2})?(-\\d{8})?$/.exec(m);
  if(f&&(P.models.claude||[]).some(function(o){return o[0]===f[1]}))return f[1];
  return shownKind(r)==="codex_pool"?m.slice(5):m;
}
function effortsFor(r){
  var own=r.kind==="codex"&&P.codex_efforts&&P.codex_efforts[shownModel(r)];
  return own?[["","默认"]].concat(own.map(function(x){return[x,x]})):(P.kind_efforts&&P.kind_efforts[r.kind])||P.efforts;
}
/* 换了 Codex 模型：新模型没有原来的档位就换成 medium，不留一个起不来的组合 */
function keepEffort(cur,model){
  if(cur.kind!=="codex"||!cur.effort)return cur.effort;
  var has=function(e,m){return effortsFor({kind:"codex",model:m}).some(function(o){return o[0]===e})};
  if(has(cur.effort,model)||!has(cur.effort,cur.model))return cur.effort;  /* 手填的档位不动 */
  return has("medium",model)?"medium":"";
}
function poolName(s){s=String(s||"");return s.indexOf("pool:")===0?s:"pool:"+s}
function nextRow(cur,target){
  if(target==="codex"||target==="codex_pool"){
    if(cur.kind==="codex"){var base=shownModel(cur);return{kind:"codex",model:target==="codex_pool"?poolName(base):base,effort:cur.effort}}
    var dp=P.defaults[target];return{kind:"codex",model:target==="codex_pool"?poolName(dp[0]):dp[0],effort:dp[1]};
  }
  var d=P.defaults[target];
  return d?{kind:target,model:d[0],effort:d[1]}:{kind:target};
}
function nextModel(cur,value){return cur.kind==="codex"?(shownKind(cur)==="codex_pool"?poolName(value):value):value}
function nextValue(cur,field,value){return field==="model"?nextModel(cur,value):value}
function shQuote(s){return /^[A-Za-z0-9_@%+=:,./-]+$/.test(s)?s:"'"+String(s).replace(/'/g,"'\\"'\\"'")+"'"}
function cmdLine(r){
  var a=[],k=r.kind,m=r.model,e=r.effort;
  if(k==="agy"){
    if(m)a.push("--model",m);
    if(e&&!agySplit(m).eff)a.push("--effort",e);
    a.push("--dangerously-skip-permissions");
  }else if(k==="codex"){
    if(m){
      if(m.indexOf("pool:")===0)a.push("-p","pool","-m",m.slice(5));
      else a.push("-m",m);
    }
    if(e)a.push("-c",'model_reasoning_effort="'+e+'"');
  }else{
    if(k==="claude")m=shownModel(r);
    if(m)a.push("--model",m);
    if(e)a.push(k==="pi"?"--thinking":"--effort",e);
  }
  return"herdr agent start --kind "+shQuote(k)+(a.length?" -- "+a.map(shQuote).join(" "):"")+"  --runtime "+shQuote(k);
}
function paintPreview(){
  var pre=document.getElementById("dr-pre");if(!pre)return;
  var lines=[];
  ["work","personal"].forEach(function(sc){
    var s=ST[sc];if(!s)return;
    lines.push("【"+(SL[sc]||sc)+"】"+(sameRole(s.lead,s.worker)?"（单人自干，不另起执行者）":""));
    ["lead","worker"].forEach(function(rl){lines.push("  "+(SL[rl]||rl)+"："+cmdLine(s[rl]))});
  });
  pre.textContent=lines.join("\\n");
}
function paintScope(scope){
  var sec=box.querySelector('.dr-scope[data-scope="'+scope+'"]');if(!sec)return;
  sec.querySelectorAll(".dr-row").forEach(function(row){fill(row,ST[scope][row.dataset.role])});
  var solo=sameRole(ST[scope].lead,ST[scope].worker);
  var badge=sec.querySelector(".dr-mode"),btn=sec.querySelector(".dr-sync");
  if(badge){badge.textContent=solo?"单人自干":"组长 + 执行者";badge.className="dr-mode"+(solo?" solo":"")}
  if(btn)btn.hidden=solo;
  var worker=sec.querySelector('[data-role="worker"]'),expand=sec.querySelector('.dr-expand');
  worker.hidden=solo;expand.hidden=!solo;expand.setAttribute('aria-expanded','false');
  expand.textContent='配置执行者';
  paintPreview();
}
function send(row,body,label){
  if(body.role==='lead'&&sameRole(ST[body.scope].lead,ST[body.scope].worker))body.role='both';
  say("保存中…");
  return fetch("/quota/roles",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify(body)})
  .then(function(r){return r.text().then(function(t){var j=null;try{j=JSON.parse(t)}catch(_){}if(!r.ok)throw Error((j&&j.error)||t||("HTTP "+r.status));return j})})
  .then(function(d){ST[body.scope]=d.roles;paintScope(body.scope);say("已保存 · "+(label||(SL[body.scope]||body.scope))+"（"+hhmm()+"，新开线生效）","ok")})
  .catch(function(err){paintScope(body.scope);say("保存失败："+(err&&err.message?err.message:"没有改动"),"bad")});
}
box.addEventListener("change",function(e){
  var t=e.target,row=t.closest(".dr-row");if(!row)return;
  var f=t.dataset.field,scope=row.dataset.scope,role=row.dataset.role,cur=ST[scope][role];
  var tag=(SL[scope]||scope)+(SL[role]||role);
  if(t.tagName==="SELECT"){
    if(t.value===C){
      var inp=row.querySelector('input[data-field="'+f+'"]');
      inp.hidden=false;inp.focus();inp.select();
      if(cur.kind==="agy"&&f==="model"){var eb=row.querySelector('.dr-f[data-f="effort"]');if(eb)eb.hidden=true;var fb=row.querySelector(".dr-fields");if(fb)fb.classList.add("no-eff")}
      say("自定义输入：按回车或点空白处保存");return;
    }
    if(f==="kind"){
      var sk=shownKind(cur);
      if(t.value===sk){fill(row,cur);return}
      var next=nextRow(cur,t.value);
      if(next.kind===cur.kind&&next.model===cur.model&&next.effort===cur.effort){fill(row,cur);return}
      return send(row,{scope:scope,role:role,fields:next},tag);
    }
    if(cur.kind==="agy"){
      var sp=agySplit(cur.model);
      if(f==="model"){
        var fam=t.value,es=P.agy_efforts[fam]||[],eff=es.indexOf(sp.eff)>=0?sp.eff:(P.agy_default_effort[fam]||"");
        var full=eff?(fam+"-"+eff):fam;
        if(full===cur.model&&cur.effort===""){fill(row,cur);return}
        return send(row,{scope:scope,role:role,fields:{kind:"agy",model:full,effort:""}},tag);
      }
      if(f==="effort"){
        var full2=t.value?(sp.fam+"-"+t.value):sp.fam;
        if(full2===cur.model&&cur.effort===""){fill(row,cur);return}
        return send(row,{scope:scope,role:role,fields:{kind:"agy",model:full2,effort:""}},tag);
      }
    }
    var nv=nextValue(cur,f,t.value);
    if(nv===cur[f]){fill(row,cur);return}
    var ke=f==="model"?keepEffort(cur,nv):cur.effort;
    if(ke!==cur.effort)return send(row,{scope:scope,role:role,fields:{kind:cur.kind,model:nv,effort:ke}},tag);
    return send(row,{scope:scope,role:role,field:f,value:nv},tag);
  }
  var nv=nextValue(cur,f,t.value);
  if(t.value!==cur[f]||nv!==cur[f])send(row,{scope:scope,role:role,field:f,value:nv},tag);
  else say(TIP);
});
box.addEventListener("keydown",function(e){
  var t=e.target;if(t.tagName!=="INPUT")return;
  if(e.key==="Enter"){t.blur()}
  else if(e.key==="Escape"){var row=t.closest(".dr-row");if(row){fill(row,ST[row.dataset.scope][row.dataset.role]);say(TIP)}}
});
box.addEventListener("click",function(e){
  var expand=e.target.closest('.dr-expand');
  if(expand){var worker=expand.closest('.dr-scope').querySelector('[data-role="worker"]');
    worker.hidden=!worker.hidden;expand.setAttribute('aria-expanded',String(!worker.hidden));
    expand.textContent=worker.hidden?'配置执行者':'收起执行者';return}
  var btn=e.target&&e.target.closest?e.target.closest(".dr-sync"):null;if(!btn)return;
  var scope=btn.dataset.scope,lead=ST[scope]&&ST[scope].lead;if(!lead)return;
  var row=box.querySelector('.dr-row[data-scope="'+scope+'"][data-role="worker"]');
  send(row,{scope:scope,role:"worker",fields:{kind:lead.kind,model:lead.model,effort:lead.effort}},(SL[scope]||scope)+"已同步为单人自干");
});
window.__tnQSum=function(s){if(!s||typeof s!=="object")return;SUM=s;["personal","work"].forEach(function(sc){
  box.querySelectorAll('.dr-row[data-scope="'+sc+'"]').forEach(function(row){paintQuota(row,ST[sc][row.dataset.role])});
})};
["work","personal"].forEach(paintScope);
})()</script>"""


def _agy_split(model, efforts=PRESETS["agy_efforts"]):
    """agy 完整模型 ID -> (家族 ID, 档位, 是否命中预设)；efforts 是 {家族: [档位]}。"""
    m = str(model or "")
    if m in efforts:
        return m, "", True
    if "-" in m:
        fam, eff = m.rsplit("-", 1)
        if eff in efforts.get(fam, ()):
            return fam, eff, True
    return m, "", False


def _opts(options, value, allow_custom=True):
    """-> (<option> 串, 值不在预设里)；不在预设里就选中「自定义…」。"""
    hit = any(v == value for v, _ in options)
    body = "".join(f'<option value="{html.escape(v, quote=True)}"{" selected" if v == value else ""}>{html.escape(lab)}</option>'
                   for v, lab in options)
    if allow_custom:
        body += f'<option value="{CUSTOM}"{"" if hit else " selected"}>自定义…</option>'
    return body, not hit


def _field(scope, role, field, label, r, presets=None):
    presets = presets or PRESETS
    name = f"{dispatch_roles.LABELS[scope]}{dispatch_roles.LABELS[role]}{label}"
    kind = r["kind"]
    hide = ""
    allow_custom = True
    if field == "kind":
        pooled_kind = kind == "codex" and r["model"].startswith(POOL_PREFIX)
        options, val, raw = presets["kinds"], (CODEX_POOL if pooled_kind else kind), kind
    elif kind == "agy":
        fam, eff, hit = _agy_split(r["model"], presets["agy_efforts"])
        if field == "model":
            options, val, raw = presets["models"]["agy"], (fam if hit else r["model"]), r["model"]
        else:
            effs = presets["agy_efforts"][fam] if hit else ()
            options, val, raw = [[e, e] for e in effs], eff, eff
            allow_custom = False
            if not effs:
                hide = " hidden"
    elif field == "model":
        if kind == "codex" and r["model"].startswith(POOL_PREFIX):
            bare = r["model"][len(POOL_PREFIX):]
            options, val, raw = presets["models"][CODEX_POOL], bare, bare
        elif kind == "claude":  # 存过完整编号的也落在它的家族上：起线本来就开同系列最新版
            options, val, raw = presets["models"]["claude"], claude_models.latest(r["model"]), r["model"]
        else:
            options, val, raw = presets["models"].get(kind, []), r["model"], r["model"]
    else:
        own = presets["codex_efforts"].get(r["model"].removeprefix(POOL_PREFIX)) if kind == "codex" else None
        options = [["", "默认"], *([e, e] for e in own)] if own else presets["kind_efforts"].get(kind, presets["efforts"])
        val, raw = r["effort"], r["effort"]
        if kind in presets["no_effort"]:
            hide = " hidden"
    body, custom = _opts(options, val, allow_custom=allow_custom)
    inp_hide = "" if (custom and allow_custom) else " hidden"
    return (f'<div class="dr-f" data-f="{field}"{hide}>{label}'
            f'<select data-field="{field}" aria-label="{name}">{body}</select>'
            f'<input data-field="{field}" value="{html.escape(raw, quote=True)}" maxlength="{dispatch_roles.MAX_LEN}" '
            f'placeholder="输入后回车保存" aria-label="{name}（自定义）" autocomplete="off" spellcheck="false"{inp_hide}></div>')


def _quota_info(r, summary):
    """-> (badge_html, warn_html)。只展示真实额度状态，不做额度偏紧换源建议；仅对非法 herdr kind 告警。"""
    kind = r["kind"]
    if kind not in dispatch_roles.HERDR_KINDS:
        return ('<span class="dr-q r"><i></i>herdr 不支持该类型</span>',
                f'<div class="dr-warn">⚠ herdr 不支持类型「{html.escape(kind)}」，新开线会失败</div>')
    q = None
    if isinstance(summary, dict):
        if kind == "agy":
            m = (r["model"] or "").lower()
            grp = "argon" if ("argon" in m or "g1-pro" in m) else ("claude_gpt" if ("claude" in m or "gpt" in m) else "gemini")
            q = (summary.get("agy") or {}).get(grp)
        else:
            q = summary.get(CODEX_POOL if kind == 'codex' and r['model'].startswith(POOL_PREFIX) else kind)
    if not isinstance(q, dict) or not q.get("text"):
        return '<span class="dr-q" hidden></span>', '<div class="dr-warn" hidden></div>'
    cls = html.escape(str(q.get("cls") or ""))
    txt = html.escape(str(q["text"]) + (" · 旧" if q.get("stale") else ""))
    badge = f'<span class="dr-q{(" " + cls) if cls else ""}"><i></i>{txt}</span>'
    return badge, '<div class="dr-warn" hidden></div>'


def _preview_text(allroles):
    lines = []
    for scope in CARD_SCOPES:
        lines.append(f"【{dispatch_roles.LABELS[scope]}】")
        lines.append(dispatch_roles.describe(allroles[scope]))
    return "\n".join(lines)


def card(summary=None):
    allroles = {s: dispatch_roles.load(s) for s in dispatch_roles.SCOPES}
    presets = _presets()
    attrs = " ".join(
        f'data-{k}="{html.escape(json.dumps(v, ensure_ascii=False), quote=True)}"'
        for k, v in (("presets", presets), ("roles", allroles), ("summary", summary or {}))
    )
    parts = [
        f'<section class="dr" id="dr" {attrs}>',
        '<div class="dr-hd"><div class="dr-hd-l"><h2>派活分工</h2>'
        '<span class="dr-sub">选完自动保存 · 只影响新开线</span></div>'
        '<p class="dr-note" id="drn" role="status"></p></div>',
        '<div class="dr-grid">',
    ]
    for scope in CARD_SCOPES:
        solo = allroles[scope]["lead"] == allroles[scope]["worker"]
        mode_cls = "dr-mode solo" if solo else "dr-mode"
        mode_txt = "单人自干" if solo else "组长 + 执行者"
        parts.append(
            f'<div class="dr-scope" data-scope="{scope}"><div class="dr-sh">'
            f'<h3>{dispatch_roles.LABELS[scope]}</h3>'
            f'<span class="{mode_cls}">{mode_txt}</span>'
            f'<button type="button" class="dr-sync" data-scope="{scope}"{" hidden" if solo else ""}>执行者同组长</button>'
            '<button type="button" class="dr-expand" hidden>配置执行者</button></div>'
        )
        for role in dispatch_roles.ROLES:
            r = allroles[scope][role]
            badge, warn = _quota_info(r, summary)
            fields = "".join(_field(scope, role, f, label, r, presets) for f, label in FIELD_LABELS)
            fam, _, hit = _agy_split(r["model"], presets["agy_efforts"])
            no_eff = r["kind"] in presets["no_effort"] or (r["kind"] == "agy" and not (hit and presets["agy_efforts"][fam]))
            f_cls = "dr-fields no-eff" if no_eff else "dr-fields"
            parts.append(
                f'<div class="dr-row" data-scope="{scope}" data-role="{role}">'
                f'<div class="dr-meta"><span class="dr-role">{dispatch_roles.LABELS[role]}</span>{badge}</div>'
                f'<div class="{f_cls}">{fields}</div>{warn}</div>'
            )
        parts.append('</div>')
    parts.append(
        '</div><details class="dr-cmd"><summary>查看启动命令</summary>'
        f'<pre id="dr-pre">{html.escape(_preview_text(allroles))}</pre></details></section>'
    )
    return "".join(parts)


def post(data):
    """-> (状态码, 正文)。单字段 {scope, role, field, value} 或整行 {scope, role, fields:{…}}，值都是 str；长度、控制字符、字段名交 dispatch_roles 校验。"""
    if not isinstance(data, dict):
        return 400, json.dumps({"error": "请求格式错误"}, ensure_ascii=False)
    keys, strs = set(data), lambda d: all(isinstance(v, str) for v in d.values())
    one = keys == {"scope", "role", "field", "value"} and strs(data)
    row = keys == {"scope", "role", "fields"} and isinstance(data["fields"], dict) and data["fields"] and strs(data["fields"]) \
        and isinstance(data["scope"], str) and isinstance(data["role"], str)
    if not (one or row):
        return 400, json.dumps({"error": "请求字段不合法"}, ensure_ascii=False)
    try:
        if data['role'] == 'both':
            fields = {data['field']: data['value']} if one else data['fields']
            roles = dispatch_roles.save(data['scope'], lead=fields, worker=fields, require_solo=True)
        elif one:
            roles = dispatch_roles.save_field(data["scope"], data["role"], data["field"], data["value"])
        elif data["role"] in dispatch_roles.ROLES:
            roles = dispatch_roles.save(data["scope"], **{data["role"]: data["fields"]})
        else:
            return 400, json.dumps({"error": "role 只能是 lead / worker"}, ensure_ascii=False)
    except (ValueError, TypeError) as e:
        return 400, json.dumps({"error": str(e) or "bad request"}, ensure_ascii=False)
    except OSError:
        return 500, json.dumps({"error": "保存文件失败"}, ensure_ascii=False)
    return 200, json.dumps({"roles": roles}, ensure_ascii=False)
