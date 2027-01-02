"""mirror_ui_small_model.py — 设置页「小模型」面板：全站与各插件共用的小模型地址、模型与钥匙。"""

PANEL = (
    '<h4>小模型设置</h4>'
    '<p class="sm-note">供实时进度、进度预测等插件共用。留空时按当前会话所用 AI 工具最便宜的模型运行；没给则不跑。</p>'
    '<div class="sm-form" id="smForm">'
    '<label class="sm-row"><span>接口地址</span><input type="url" id="smUrl" placeholder="http://127.0.0.1:3425/v1/chat/completions" autocomplete="off"></label>'
    '<label class="sm-row"><span>模型名称</span><input type="text" id="smModel" placeholder="例如 deepseek-chat" autocomplete="off"></label>'
    '<label class="sm-row"><span>API 钥匙</span><input type="password" id="smKey" placeholder="留空表示不修改；免鉴权代理可不填" autocomplete="new-password"></label>'
    '<div class="sm-acts"><span class="sm-msg" id="smMsg"></span>'
    '<button type="button" class="sm-btn sm-clr" id="smClearKey" hidden>清空钥匙</button>'
    '<button type="button" class="sm-btn sm-save" id="smSave">保存</button></div>'
    '</div>'
)

CSS = (
    ".sm-note{margin:0 0 12px;font-size:13px;line-height:1.5;color:var(--mute)}"
    ".sm-form{display:flex;flex-direction:column;gap:10px}"
    ".sm-row{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--fg)}"
    ".sm-row span{font-weight:600;color:var(--mute)}"
    ".sm-row input{height:36px;padding:0 10px;border:1px solid var(--line);border-radius:var(--r,10px);"
    "background:var(--sunk);color:var(--fg);font:14px var(--sans);box-sizing:border-box}"
    ".sm-row input:focus-visible{outline:2px solid var(--acc);outline-offset:1px}"
    ".sm-acts{display:flex;align-items:center;justify-content:flex-end;gap:8px;margin-top:4px}"
    ".sm-msg{margin-right:auto;font-size:12px;color:var(--mute)}"
    ".sm-btn{height:32px;padding:0 14px;border-radius:var(--r,10px);font:600 13px var(--sans);cursor:pointer;border:1px solid var(--line);background:var(--sunk);color:var(--fg)}"
    ".sm-btn:hover{background:var(--line)}"
    ".sm-btn.sm-save{border-color:transparent;background:var(--btn);color:var(--acc-fg)}"
    ".sm-btn.sm-save:hover{opacity:.92}"
    "@media(max-width:600px){.sm-btn{min-height:40px}}"
)

JS = "<script>" + r"""
(function(){
var f=document.getElementById("smForm");if(!f)return;
var u=document.getElementById("smUrl"),m=document.getElementById("smModel"),k=document.getElementById("smKey"),
    msg=document.getElementById("smMsg"),save=document.getElementById("smSave"),clr=document.getElementById("smClearKey"),loaded=false;
function hint(t){if(msg)msg.textContent=t||""}
function apply(d){if(!d)return;u.value=d.url||"";m.value=d.model||"";k.value="";
  k.placeholder=d.has_key?"已保存钥匙（留空保持不变）":"免鉴权代理可不填";if(clr)clr.hidden=!d.has_key}
function load(){if(loaded)return;loaded=true;
  fetch("/small-model",{credentials:"same-origin"}).then(function(r){return r.ok?r.json():null}).then(apply).catch(function(){loaded=false})}
function submit(clearKey){
  var tok=document.body.dataset.csrf||"";
  var body={url:u.value.trim(),model:m.value.trim()};
  if(clearKey)body.key="";else if(k.value.trim())body.key=k.value.trim();
  save.disabled=true;hint("保存中…");
  fetch("/small-model",{method:"POST",credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify(body)})
    .then(function(r){return r.text().then(function(t){return{ok:r.ok,t:t}})})
    .then(function(res){save.disabled=false;if(!res.ok){hint(res.t||"保存失败");return}
      try{apply(JSON.parse(res.t))}catch(e){}hint("已保存")})
    .catch(function(){save.disabled=false;hint("保存失败")})}
if(save)save.addEventListener("click",function(){submit(false)});
if(clr)clr.addEventListener("click",function(){submit(true)});
document.addEventListener("click",function(e){if(e.target&&e.target.closest&&e.target.closest('.stg-tab[data-cat="small_model"]'))load()});
})();
""" + "</script>"
