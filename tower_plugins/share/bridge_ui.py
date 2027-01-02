"""bridge_ui.py — 访客页「连接我的电脑」：按钮、告知弹窗、选文件夹，以及在访客浏览器里执行 Agent 的只读请求。
只在访客页注入（guest_page.build）；所有动态文字走 textContent。文件夹句柄只在本页内存里，关页或断开即失效。
密钥类文件的过滤与 bridge_rules.SECRET 同源（由 SECRET 生成），服务器侧还会再核一次。"""
import json

from tower_app import local_config

from . import bridge_rules as rules


def helper_url():
    """访客助手下载页（.local/tower.env 的 TOWER_HELPER_DOWNLOAD）-> 可直接嵌进 <script> 的 JS 字符串字面量。"""
    url = local_config.get("TOWER_HELPER_DOWNLOAD", "").strip()
    return json.dumps(url if url.startswith("https://") else "").replace("<", "\\u003c")

CSS = """
#br-btn[hidden]{display:none!important}#br-btn.on{color:var(--run);border-color:var(--run)}
.br-ov{position:fixed;inset:0;z-index:2147482000;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.45)}
.br-box{width:min(480px,100%);max-height:calc(100dvh - 32px);overflow:auto;padding:16px 18px;border:1px solid var(--line);border-radius:14px;background:var(--bg);color:var(--fg);font-size:14px;line-height:1.6}
.br-box h3{margin:0 0 8px;font-size:16px}.br-box ul{margin:0 0 10px;padding-left:20px}.br-st{margin:8px 0;color:var(--mute);overflow-wrap:anywhere}.br-st.ok{color:var(--run)}.br-st.bad{color:var(--old)}
.br-acts{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px;margin-top:12px}
.br-acts button{min-height:36px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:inherit;cursor:pointer}
.br-acts .pri{background:var(--fg);color:var(--bg);border-color:var(--fg);font-weight:600}.br-acts button:disabled{opacity:.45;cursor:default}
.br-hp{margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}.br-hp h4{margin:0 0 4px;font-size:14px}.br-hp a{color:inherit}
.br-code{display:flex;align-items:center;gap:8px;margin-top:8px;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);font-size:12.5px}.br-code code{flex:1;overflow-wrap:anywhere;user-select:all}
.br-log{max-height:180px;overflow:auto;font-size:12.5px;color:var(--mute);border-top:1px solid var(--line);padding-top:8px}.br-log div{overflow-wrap:anywhere}
"""

# 在访客浏览器里执行的只读文件操作；依赖外层的 root（文件夹句柄）和 conn（当前连接号）
_FS = r"""
var L=__LIMITS__,SECRET=__SECRET__.map(function(p){return new RegExp('^'+p.replace(/[.]/g,'\\.').replace(/[*]/g,'.*')+'$')});
function secret(n){n=n.toLowerCase();return SECRET.some(function(r){return r.test(n)})}
function Fail(m){this.msg=m}
async function dirOf(path){var d=root;if(path==='.')return d;var s=path.split('/');for(var i=0;i<s.length;i++){if(secret(s[i]))throw new Fail('secret');d=await d.getDirectoryHandle(s[i])}return d}
async function fileOf(path){var i=path.lastIndexOf('/'),n=path.slice(i+1);if(secret(n))throw new Fail('secret');var d=await dirOf(i<0?'.':path.slice(0,i));return(await d.getFileHandle(n)).getFile()}
async function textOf(f){if(f.size>L.file)return null;var b=new Uint8Array(await f.arrayBuffer());
  var u16=b[0]===255&&b[1]===254?'utf-16le':b[0]===254&&b[1]===255?'utf-16be':'';if(u16)return new TextDecoder(u16).decode(b);  // Windows 记事本的「Unicode」
  if(b.indexOf(0)>=0)return null;
  try{return new TextDecoder('utf-8',{fatal:true}).decode(b)}catch(e){}try{return new TextDecoder('gb18030',{fatal:true}).decode(b)}catch(e){return null}}
async function list(a){var d=await dirOf(a.path),out=[],cut=false;for await(var h of d.values()){if(secret(h.name))continue;if(out.length>=L.list){cut=true;break}
  var z=0;if(h.kind==='file'){try{z=(await h.getFile()).size}catch(e){}}out.push({name:h.name,kind:h.kind==='directory'?'dir':'file',size:z})}
  out.sort(function(x,y){return x.name<y.name?-1:1});return{entries:out,truncated:cut}}
async function read(a){var f=await fileOf(a.path);if(f.size>L.file)throw new Fail('big');var t=await textOf(f);
  if(t===null)throw new Fail('binary');return{text:t}}
async function search(a,my){var hits=[],n=0,cut=false,q=a.query.toLowerCase(),end=Date.now()+L.ms,todo=[[await dirOf(a.path),a.path==='.'?'':a.path+'/']];
  while(todo.length&&!cut){var it=todo.shift();for await(var h of it[0].values()){
    if(my!==conn)throw new Fail('已断开');
    if(hits.length>=L.hits||n>=L.files||Date.now()>end){cut=true;break}
    if(secret(h.name))continue;var p=it[1]+h.name;
    if(h.kind==='directory'){if(h.name!=='node_modules'&&h.name!=='.git')todo.push([h,p+'/']);continue}
    n++;if(h.name.toLowerCase().indexOf(q)>=0)hits.push({path:p,line:0,text:''});
    var t=null;try{t=await textOf(await h.getFile())}catch(e){}if(t===null)continue;
    if(t.toLowerCase().indexOf(q)<0)continue;var ls=t.split('\n');
    for(var i=0;i<ls.length;i++)if(ls[i].toLowerCase().indexOf(q)>=0){if(hits.length>=L.hits){cut=true;break}hits.push({path:p,line:i+1,text:ls[i].trim().slice(0,L.line)})}}}
  return{hits:hits,truncated:cut}}
"""

_JS = r"""
(function(){
var B=location.pathname.replace(/\/+$/,''),helper=null,hnote='',pcode='',copied=false,HELPER=window.__shareInit&&window.__shareInit.helper||'',enabled=!!(window.__shareInit&&window.__shareInit.bridge),root=null,conn='',note='',bad=false,ov=null,timer=0,unlock=null,busy=false;
var can=typeof window.showDirectoryPicker==='function';
function el(t,c,x){var e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}
function post(act,body,keep){return fetch(B+'/bridge/'+act,{method:'POST',keepalive:!!keep,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  .then(function(r){return r.json().catch(function(){return{}}).then(function(d){return{ok:r.ok,status:r.status,d:d}})})}
__FS__async function run(job,my){var out;try{var f={list:list,read:read,search:search}[job.op];if(!f)throw new Fail('op');out={ok:true,data:await f(job.args,my)}}
  catch(e){out={ok:false,error:e instanceof Fail?e.msg:e&&e.name==='NotFoundError'?'missing':e&&e.name==='TypeMismatchError'?'kind':e&&e.name==='NotAllowedError'?'denied':'failed'}}
  if(my!==conn)return;try{await post('result',{conn:my,id:job.id,payload:out})}catch(e){}refresh()}
async function loop(my){var miss=0;while(my===conn){var r=null;try{r=await post('poll',{conn:my})}catch(e){}
  if(my!==conn)return;
  if(r&&r.ok){miss=0;if(r.d.job)run(r.d.job,my);continue}
  if(r&&r.status<500||++miss>5){drop(r&&r.d.error||'连接已断开，需要时请重新连接',true);return}
  await new Promise(function(f){setTimeout(f,2000)})}}
function drop(m,isBad){conn='';root=null;note=m||'';bad=!!isBad;if(unlock){unlock();unlock=null}paint()}
function bye(m){var c=conn;if(!c)return;drop(m||'已断开');post('disconnect',{conn:c},true).catch(function(){}).then(refresh)}
async function pick(){if(busy)return;busy=true;note='';bad=false;paint();try{
  var h=await window.showDirectoryPicker({mode:'read'});var r=await post('connect',{folder:h.name});
  if(!r.ok){note=r.d.error||'连接失败';bad=true}else{root=h;conn=r.d.conn;
    if(navigator.locks)navigator.locks.request('tower-bridge-'+conn,function(){return new Promise(function(f){unlock=f})}).catch(function(){});
    loop(conn);refresh()}}
  catch(e){if(!(e&&e.name==='AbortError')){note='没能打开文件夹，请换一个文件夹或重试';bad=true}}
  busy=false;paint()}
function btn(){var host=document.querySelector('.head .acts'),b=document.getElementById('br-btn');if(!host)return;
  if(!b){b=el('button','pill');b.type='button';b.id='br-btn';b.onclick=open}
  if(b.parentNode!==host)host.insertBefore(b,host.firstChild);b.hidden=!enabled;b.textContent=conn||helper?'已连接':'连电脑';b.classList.toggle('on',!!(conn||helper))}
async function pair(){if(busy)return;busy=true;hnote='';pcode='';copied=false;paint();try{var r=await post('pair',{});
  if(!r.ok){hnote=r.d.error||'没能生成连接码';return}
  pcode=r.d.code||'';
  location.href='tower-visitor://pair?host='+encodeURIComponent(location.host)+'&code='+encodeURIComponent(pcode);
  hnote='已尝试打开「Tower 访客助手」。如使用免安装便携版，请复制下方配对码粘贴到便携版窗口（2 分钟内有效）。'}
  catch(e){hnote='网络出错，请重试'}finally{busy=false;paint()}}
function copyCode(){if(!pcode)return;var ok=function(){copied=true;paint();setTimeout(function(){copied=false;paint()},2000)};
  if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(pcode).then(ok).catch(function(){});}
function q(n){return ov&&ov.querySelector('[data-br='+n+']')}
function paint(){btn();if(!ov)return;var s=q('st');s.className='br-st '+(conn?'ok':bad?'bad':'');
  s.textContent=conn?'已连接，只开放文件夹「'+root.name+'」。请保持这个页面打开。':note||(can?'':'当前浏览器不支持，请用电脑版 Chrome 或 Edge 打开这个链接。');
  if(helper){pcode='';s.className='br-st ok';s.textContent='已通过访客助手连接（'+helper.folder+'）。要断开或停止，请在访客助手里操作。'}
  q('go').hidden=!!(conn||helper);q('go').disabled=!can||busy;q('off').hidden=!conn;
  q('hp').hidden=!!(conn||helper);q('hgo').disabled=busy;q('hst').textContent=hnote;q('dl').hidden=!HELPER;
  var cb=q('cbox');if(cb){cb.hidden=!pcode||!!(conn||helper);q('cval').textContent=pcode;q('ccopy').textContent=copied?'已复制':'复制配对码'}}
var OPS={connect:'连接',disconnect:'断开',list:'列目录',read:'读取',search:'搜索',other:'其他请求'};
function refresh(){if(!ov)return;fetch(B+'/bridge/state',{cache:'no-store'}).then(function(r){return r.ok?r.json():null}).then(function(d){var g=q('log');if(!d||!g)return;var c=d.connected,h=c&&c.kind==='helper'?c:null;
  if(!!h!==!!helper||(h&&helper&&h.folder!==helper.folder)){helper=h;paint()}g.textContent='';
  (d.log||[]).forEach(function(x){g.appendChild(el('div','',new Date(x.ts*1000).toLocaleTimeString()+' '+(OPS[x.op]||x.op)+' '+x.target+(x.ok?'':'（未成功）')))});g.hidden=!g.childNodes.length}).catch(function(){})}
function close(){if(ov)ov.remove();ov=null;clearInterval(timer)}
function open(){close();ov=el('div','br-ov');ov.setAttribute('role','dialog');ov.setAttribute('aria-modal','true');ov.setAttribute('aria-label','连接我的电脑');
  var x=el('div','br-box'),u=el('ul');x.appendChild(el('h3','','让这个会话的 AI 读取你电脑上的一个文件夹'));
  ['只读：只能查看你选的这个文件夹，不能修改，也碰不到其他位置。','读过的内容会留在管理员的会话里，也会发给 AI 服务商，断开后收不回。请不要选含隐私或密码的文件夹。','连接后，这个链接只能在你这台电脑的这个浏览器里打开。','点「断开」或关掉页面就停止。'].forEach(function(t){u.appendChild(el('li','',t))});x.appendChild(u);
  var s=el('div','br-st'),g=el('div','br-log'),a=el('div','br-acts'),c=el('button','','关闭'),o=el('button','','断开'),p=el('button','pri','选择文件夹并连接');
  s.dataset.br='st';s.setAttribute('role','status');g.dataset.br='log';g.hidden=true;o.dataset.br='off';p.dataset.br='go';[c,o,p].forEach(function(b){b.type='button';a.appendChild(b)});
  var hp=el('div','br-hp'),hg=el('button','','用访客助手连接'),hs=el('div','br-st'),dl=el('a','','还没装？下载 Tower 访客助手（含免安装便携版）'),ha=el('div','br-acts');
  var cbox=el('div','br-code'),cval=el('code','',''),ccopy=el('button','','复制配对码');
  cbox.dataset.br='cbox';cbox.hidden=true;cval.dataset.br='cval';ccopy.dataset.br='ccopy';ccopy.type='button';ccopy.onclick=copyCode;cbox.appendChild(cval);cbox.appendChild(ccopy);
  hp.dataset.br='hp';hg.dataset.br='hgo';hs.dataset.br='hst';dl.dataset.br='dl';hg.type='button';hg.onclick=pair;dl.href=HELPER;dl.target='_blank';dl.rel='noopener';
  hp.appendChild(el('h4','','需要它改文件、运行命令或操作软件？'));
  hp.appendChild(el('div','br-st','装上「Tower 访客助手」或运行免安装便携版再连接：由你选择开放的文件夹和能力，改文件、运行命令、打开或操作软件前都会在你电脑上弹框，由你点允许。'));
  ha.appendChild(hg);[dl,hs,cbox,ha].forEach(function(e){hp.appendChild(e)});
  c.onclick=close;o.onclick=function(){bye()};p.onclick=pick;[s,g,a,hp].forEach(function(e){x.appendChild(e)});ov.appendChild(x);ov.onclick=function(e){if(e.target===ov)close()};
  document.body.appendChild(ov);paint();refresh();timer=setInterval(function(){if(!document.hidden)refresh()},5000);c.focus()}
document.addEventListener('keydown',function(e){if(ov&&e.key==='Escape')close()});
window.addEventListener('pagehide',function(){bye()});
window.addEventListener('sh-share',function(e){enabled=!!(e.detail&&e.detail.bridge);if(!enabled&&conn)bye('管理员关闭了连接');btn()});
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',btn);else btn();
})();
"""

FS_JS = (_FS.replace("__LIMITS__", json.dumps({"file": rules.MAX_FILE, "list": rules.MAX_LIST, "hits": rules.MAX_HITS, "line": rules.MAX_LINE, "files": 2000, "ms": 25000}))
      .replace("__SECRET__", json.dumps(rules.SECRET)))
JS = _JS.replace("__FS__", FS_JS)
