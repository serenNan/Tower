"""mirror_ui_attach.py — 对话页输入栏的附件：「+」按钮选文件、在输入框粘贴或拖进来、输入框上方的附件小卡片、图片 canvas 压缩、逐个上传。
ATT_JS 并进 mirror_sessions_ui.JS 的闭包（共用 $ / P / f / t / mounts / note / ready）；发送流程在 mirror_ui_chat.post 里调 up()。"""

from tower_app.features.web.chat.mirror_ui_attach_import import IMPORT_JS
from tower_app.features.web.chat.mirror_ui_attach_recovery import RECOVERY_JS

ATT_CSS = """.say .plus{width:44px;height:44px;margin:0;background:none;color:var(--mute)}.say .plus:active{background:var(--sunk)}.say .plus svg{width:22px;height:22px}
.say{padding-left:4px}.say .plus+textarea{padding-left:2px}
@media(pointer:coarse){.say .plus{position:relative}.say .plus::after{content:"";position:absolute;inset:-2px}}
.atts{display:flex;gap:8px;margin:4px __COL__ 0;padding:2px 0 4px;overflow-x:auto;-webkit-overflow-scrolling:touch}.atts[hidden]{display:none}
.att{position:relative;flex:none;display:flex;align-items:center;gap:8px;max-width:220px;min-height:52px;padding:4px 10px 4px 4px;background:var(--card);border:1px solid var(--line);border-radius:12px}
.att .th{flex:none;display:grid;place-items:center;width:44px;height:44px;border-radius:8px;background:var(--sunk);color:var(--mute);font:600 11px var(--mono);overflow:hidden}
.att .th img{width:100%;height:100%;object-fit:cover}.att .tx{min-width:0;display:flex;flex-direction:column;font-size:13px;line-height:1.35}
.att .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.att .sm{color:var(--mute);font-size:12px}
.att .x{position:absolute;top:-8px;right:-8px;width:22px;height:22px;padding:0;border:1px solid var(--line);border-radius:50%;background:var(--card);color:var(--mute);font-size:11px;line-height:1}
.att .x::before{content:"";position:absolute;inset:-12px}
.pf{margin-top:4px;font-size:13px;color:var(--mute);overflow-wrap:anywhere}"""

ATT_JS = """
var atts=[],BIGF=256*1048576;
var parkedAttachments=new Map(),attachmentScope=null;
function switchAttachments(){
  resetDropAccess();resetDropImport();
  if(attachmentScope&&atts.length){
    for(var item of atts)item.dropAccess=null;
    parkedAttachments.set(attachmentScope.pane,{key:attachmentScope.key,files:atts})
  }
  attachmentScope=P&&$("say")&&typeof dk==="function"?{pane:P,key:dk()}:null;
  var saved=attachmentScope&&parkedAttachments.get(P);
  atts=[];
  if(saved){
    parkedAttachments.delete(P);
    if(saved.key===attachmentScope.key)atts=saved.files;
    else for(var stale of saved.files)if(stale.url)URL.revokeObjectURL(stale.url)
  }
  document.hasParkedAttachments=parkedAttachments.size>0;
  cards()
}
function sz(n){return n<1024?n+" B":n<1048576?Math.round(n/1024)+" KB":(n/1048576).toFixed(1)+" MB"}
function ext(n){var m=/\\.([A-Za-z0-9]{1,4})$/.exec(n);return m?m[1].toUpperCase():"文件"}
function cards(){var box=$("atts");if(!box)return;box.textContent="";box.hidden=!atts.length;
atts.slice().reverse().forEach(function(a){var d=document.createElement("div"),th=document.createElement("span"),tx=document.createElement("span"),x=document.createElement("button");
d.className="att";th.className="th";tx.className="tx";x.type="button";x.className="x";x.textContent="\\u2715";x.setAttribute("aria-label","移除 "+a.f.name);
if(a.url){var im=document.createElement("img");im.alt="";im.onerror=function(){im.remove();th.textContent=ext(a.f.name)};im.src=a.url;th.appendChild(im)}else th.textContent=ext(a.f.name);
tx.innerHTML='<span class="nm"></span><span class="sm"></span>';tx.firstChild.textContent=a.f.name;tx.lastChild.textContent=a.reading?"读取中…":a.importPending?"正在读取文件…":a.accessPending?"等待系统确认文件":a.bad?(a.accessNote||"读取失败，请重新选择文件"):(a.accessNote||sz(a.importSize||a.f.size));
x.onclick=function(){cancelDropAccess(a);cancelDropImport(a);atts.splice(atts.indexOf(a),1);if(a.url)URL.revokeObjectURL(a.url);cards();ready()};
d.appendChild(th);d.appendChild(tx);if(a.bad&&!a.accessPending){var pick=document.createElement("button");pick.type="button";pick.className="retry";pick.textContent="重新选";pick.onclick=function(){cancelDropImport(a);chooseDropAccess(a)};d.appendChild(pick)}d.appendChild(x);box.appendChild(d)});ready()}
function attBuffer(x,errors){var p;try{p=x.arrayBuffer()}catch(e){p=Promise.reject(e)}
return Promise.resolve(p).catch(function(e){errors.push({stage:"arrayBuffer",name:e.name||"Error",message:e.message||""});if(typeof FileReader==="undefined")throw e;
return new Promise(function(ok,no){var r=new FileReader();r.onload=function(){ok(r.result)};r.onerror=function(){no(r.error||e)};r.onabort=function(){no(r.error||e)};r.readAsArrayBuffer(x)})})}
function attCopy(x,errors){if(x.size>BIGF)return Promise.resolve(x);return attBuffer(x,errors).then(function(b){
if(b.byteLength!==x.size)throw new Error("文件内容未读取完整");return new File([b],x.name,{type:x.type,lastModified:x.lastModified})})}
function readAtt(a){var rev=a.rev=(a.rev||0)+1,errors=[];a.bad=0;a.readError=null;a.reading=a.f.size<=BIGF;
// 保留 drop 事件内取得的 entry；原 File 失效时只重新获取一次，不假定失败原因。
var p=attCopy(a.f,errors).catch(function(e){if(!a.entry)throw e;return new Promise(function(ok,no){a.entry.file(ok,no)}).then(function(x){return attCopy(x,errors)})});
a.rd=p.then(function(x){if(a.rev!==rev)return;a.f=x;a.reading=false;if(a.accessRecovered)a.accessNote="已恢复附件，请再次发送";cards()},function(e){if(a.rev!==rev)return;
a.bad=1;a.reading=false;a.readError={name:e.name||"Error",message:e.message||"",stage:"read",causes:errors};a.accessRecovered=false;a.accessNote="";
// 读取失败先试原生导入（旧 App 无能力标记会立即返回 false，走下一行原回退）。
if(requestDropImport(a))return;requestDropAccess(a);cards()});return a.rd}
function addFiles(list,entries,batch){if(f&&f.dataset.codex==="1"&&f.dataset.canAttach!=="1")return;Array.prototype.forEach.call(list,function(x,i){var img=/^image\\//i.test(x.type),entry=entries&&entries[i];
var a={f:x,dropAccess:batch?{batch:batch,index:i}:null,entry:entry&&entry.isFile&&(!entry.name||entry.name===x.name)?entry:null,url:img?URL.createObjectURL(x):""};atts.push(a);readAtt(a)});cards()}
function dropped(dt){var entries=[];Array.prototype.forEach.call(dt.items||[],function(it){if(it.kind!=="file")return;var entry=null;
try{if(it.webkitGetAsEntry)entry=it.webkitGetAsEntry()}catch(e){}entries.push(entry)});
addFiles(dt.files,entries.length===dt.files.length?entries:null,dropAccessBatch(dt.files.length))}
function fixAtt(s,a,it,again,chosen){var w=document.createElement("span");w.className="fixatt";
var r=document.createElement("button");r.type="button";r.className="retry";r.textContent="重新选「"+a.f.name+"」";
var i=document.createElement("input");i.type="file";i.hidden=true;i.onchange=function(){var x=i.files[0];if(!x)return;
// 换文件前先把旧导入停掉：否则旧 job 会等到超时才收口，回包 rev 不符时还会把已选新文件弹回系统授权。
cancelDropImport(a);cancelDropAccess(a);a.path="";a.uploading=null;a.uploadScope=null;a.entry=null;a.f=x;readAtt(a);cards();if(chosen)chosen(it)};
r.onclick=function(){i.click()};var d=document.createElement("button");d.type="button";d.className="retry";d.textContent="去掉它再发";
d.onclick=function(){again(it.filter(function(y){return y!==a}))};w.appendChild(r);w.appendChild(d);w.appendChild(i);s.appendChild(w)}
function take(){var it=atts;atts=[];it.forEach(function(a){if(a.url)URL.revokeObjectURL(a.url)});cards();return it}
function up(it,s,p0,tok,verify){verify=verify||accessFence(it);var out=[],i=0;function next(){verify();if(i>=it.length)return Promise.resolve(out);var a=it[i++];
if(a.path){out.push(a.path);return next()}s.textContent="上传中 "+i+"/"+it.length+"…";
var job=a.uploading,rev=a.rev;if(job&&a.uploadScope&&(a.uploadScope.pane!==p0||a.uploadScope.token!==tok)){var err=new Error("附件正在另一发送请求中上传，请稍后重试");err.att=a;return Promise.reject(err)}
// 拖完立刻发送：原生导入已把同一个 Promise 接在 a.uploading 上，直接复用（等同一 job，不另发消息）。
if(!job&&a.importPending)job=dropImportWait(a);
if(!job&&a.importPending){var pend=new Error("文件还在读取中，请稍等再发送");pend.att=a;return Promise.reject(pend)}
if(!job){job=Promise.resolve(a.rd).then(function(){verify();if(rev!==a.rev)throw new Error("文件已更换，请重试");if(a.bad){var rd=readAtt(a);rev=a.rev;return rd}if(a.reading)return a.rd}).then(function(){verify();if(rev!==a.rev)throw new Error("文件已更换，请重试");if(a.bad)throw new Error("「"+a.f.name+"」读取失败（"+(a.readError&&a.readError.name||"Error")+"），请重新选文件，无需另存桌面");var file=a.f;return fetch("/s/"+encodeURIComponent(p0)+"/upload",{method:"POST",credentials:"same-origin",
headers:{"Content-Type":"application/octet-stream","X-Board-Token":tok,"X-Filename":encodeURIComponent(file.name)},body:file})})
.then(function(r){return r.text().then(function(x){if(!r.ok)throw new Error(x||"上传失败");if(rev!==a.rev)throw new Error("文件已更换，请重试");a.path=JSON.parse(x).path;return a.path})});
a.uploading=job;a.uploadScope={pane:p0,token:tok};function clear(){if(a.uploading===job){a.uploading=null;a.uploadScope=null}}job.then(clear,clear)}
return job.then(function(path){out.push(path);return next()}).catch(function(e){if(!e.att)e.att=a;throw e})}
return Promise.resolve().then(next)}
mounts.push(function(){switchAttachments();var pl=$("plus"),fi=$("fil");if(!pl||!fi)return;
pl.addEventListener("click",function(){fi.click()});fi.addEventListener("change",function(){addFiles(fi.files);fi.value=""});
var tx=$("txt"),fm=$("say");if(tx)tx.addEventListener("paste",function(e){var fs=pasted(e.clipboardData);if(fs.length){e.preventDefault();addFiles(fs)}});
});  // 拖放由 mirror_ui_a 的整页拖入层处理
window.tnSendAnnotated=function(file,text){
if(!file||!window.tnSendAnnotated.can())return false;
var hadDraft=!!((t.value||"").trim()||atts.length||(typeof pdCount==="function"&&pdCount()>0));
addFiles([file]);
var msg=String(text||"").trim();
if(msg){t.value=t.value?(t.value.replace(/\\s+$/,"")+"\\n\\n"+msg):msg;if(typeof inFire==="function")inFire();else if(typeof grow==="function")grow()}
ready();
if(!hadDraft&&!(typeof esBusy!=="undefined"&&esBusy)){
  var last=atts[atts.length-1];
  Promise.resolve(last&&last.rd).then(function(){if(f&&f.isConnected&&atts.indexOf(last)>=0)f.requestSubmit()});
}else if(t.focus){t.focus()}
return true};
window.tnSendAnnotated.can=function(){return !!(f&&f.isConnected&&t&&t.isConnected&&f.dataset.canSend!=="0"&&!(f.dataset.codex==="1"&&f.dataset.canAttach!=="1"))};
function pasted(cd){var out=[],n=0,ts=new Date().toTimeString().slice(0,8).replace(/:/g,"");if(!cd)return out;
Array.prototype.forEach.call(cd.items||[],function(it){if(it.kind!=="file")return;var x=it.getAsFile();if(!x)return;
if(/^image\//i.test(x.type)&&/^image\.\w+$/i.test(x.name||"image.png"))x=new File([x],"粘贴-"+ts+(n++?"-"+n:"")+"."+(x.type.split("/")[1]||"png").replace("jpeg","jpg"),{type:x.type});out.push(x)});return out}""" + RECOVERY_JS + IMPORT_JS
