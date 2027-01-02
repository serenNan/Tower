"""头像的样式，和挑头像的界面：「头像风格」弹窗、编辑弹窗里的头像那一栏。片段并进 side_ui 的脚本，用那边的 state / toast / arrange / press。"""
from tower_app.features.web.core import mirror_icons as icons
from . import avatars

FIELD = ('<div class="bt-field"><span class="bt-fl">头像</span><div class="bt-look"><span id="bf-face"></span><div class="bt-tpl" id="bf-look" role="group" aria-label="头像风格">'
         '<button type="button" data-look="">跟整套</button>' + "".join(f'<button type="button" data-look="{k}">{n}</button>' for k, n, _ in avatars.STYLES)
         + '<button type="button" data-look="img">上传图片</button></div></div>'
         '<div class="bt-icon-grid" id="bf-icons" role="group" aria-label="挑一个"></div>'
         '<div class="bt-up" id="bf-up" hidden><button type="button" class="bt-btn" id="bf-file">选一张图片</button><small>自动裁成圆形小图</small></div></div>')

HTML = f'''
<dialog id="bt-looks" class="bt-dlg" aria-labelledby="bt-looks-title">
  <div class="bt-dlg-h"><strong id="bt-looks-title">机器人头像风格</strong><button type="button" class="bt-icon-btn" data-bt-shut aria-label="关闭">{icons.svg("x", "bt-ic")}</button></div>
  <div class="bt-dlg-b"><p class="bt-fl">点一下整套马上换，手机和电脑一起变。单独换过头像的不受影响。</p>
    <div class="bt-cards" id="bl-cards" role="group" aria-label="头像风格"></div>
    <label class="bt-check"><input type="checkbox" id="bl-motion"><span>在跑的轻轻动<small>休眠和没启动的一直不动</small></span></label></div>
</dialog>'''

CSS = """
:root{--bq-p:light-dark(color-mix(in srgb,var(--violet) 82%,var(--fg)),color-mix(in srgb,var(--violet) 82%,var(--fg)));--bq-b:light-dark(color-mix(in srgb,var(--done) 86%,#fff),var(--done));--bq-g:light-dark(color-mix(in srgb,var(--run) 88%,#fff),var(--run));--bq-o:light-dark(color-mix(in srgb,var(--wait) 45%,#ffab3d),var(--wait));--bq-k:light-dark(color-mix(in srgb,var(--pink) 88%,#7a0f4a),var(--pink));--bq-c:light-dark(color-mix(in srgb,var(--teal) 78%,#00524c),var(--teal))}
.bt-av .bt-art{display:block;width:100%;height:100%;stroke:none;stroke-width:0;overflow:visible}.bt-av.k-img img.bt-art{border-radius:50%;clip-path:circle(50%);object-fit:cover}
.bt-av:is(.k-bubble,.k-planet,.k-img){width:46px;height:46px}.bt-av:is(.k-bubble,.k-planet,.k-img):is(.s-slp,.s-off){border:0;background:none;opacity:1}.bt-av:is(.k-bubble,.k-planet){background:none}.bt-av.k-planet{isolation:isolate}.bt-moon{position:absolute;left:37%;top:37%;width:26%;height:26%;transform:translate(150%,-120%)}
.bt-av:is(.s-slp,.s-off)>.bt-art{filter:grayscale(1);opacity:.5}.bt-av .n{z-index:1}
.bt-av:is(.k-bubble,.k-planet,.k-img) .n{top:-3px;right:-5px;min-width:18px;height:18px;padding:0 4px;border:0;color:#14121f;font:800 11px/18px var(--sans);background:radial-gradient(circle at 34% 24%,color-mix(in srgb,var(--bq-o) 30%,#fff),var(--bq-o) 58%,color-mix(in srgb,var(--bq-o) 74%,#14121f));box-shadow:0 0 0 1px color-mix(in srgb,#14121f 45%,transparent),0 0 9px color-mix(in srgb,var(--bq-o) 55%,transparent)}
.bt-av.k-bubble .n{border-radius:9px 9px 9px 3px}
.bt-av.s-run.k-planet::before{content:none}.bt-av.s-run.k-bubble::before{inset:auto 0 1px auto;width:10px;height:10px;border:0;background:radial-gradient(circle at 34% 28%,color-mix(in srgb,var(--run) 35%,#fff),var(--run) 62%);box-shadow:0 0 7px var(--run);z-index:1}
@media (prefers-reduced-motion:no-preference){.bots[data-live="1"] .bt-av.s-run.k-bubble>.bt-art{animation:bt-nod 1.1s ease-in-out infinite}.bots[data-live="1"] .bt-moon{animation:bt-orbit 4.8s linear infinite,bt-behind 4.8s step-end infinite}
@keyframes bt-nod{0%,100%{transform:none}30%{transform:translateY(-3px) rotate(-3deg)}70%{transform:translateY(-1px) rotate(3deg)}}
@keyframes bt-orbit{0%,100%{transform:translate(-190%,60%) scale(.9)}25%{transform:translate(0,50%) scale(1.12)}50%{transform:translate(190%,-60%) scale(.9)}75%{transform:translate(0,-50%) scale(.68)}}@keyframes bt-behind{50%{z-index:-1}}}
p.bt-fl{margin:0}.bt-look{display:flex;align-items:center;gap:14px}#bf-face .bt-av{width:60px;height:60px}#bf-face .bt-av.k-line svg{width:26px;height:26px}
.bt-dlg .bt-ip{height:52px;border-color:transparent;background:none}.bt-dlg .bt-ip .bt-av{width:40px;height:40px}.bt-up{display:flex;align-items:center;gap:10px;padding:12px;border:1px dashed var(--line);border-radius:var(--r)}.bt-up small{color:var(--mute);font-size:12.5px}
.bt-cards{display:grid;gap:8px}.bt-cards button{display:flex;align-items:center;gap:14px;padding:12px;border:1px solid var(--line);border-radius:var(--r);background:var(--bg);color:var(--fg);text-align:left;cursor:pointer}.bt-cards button:hover{background:var(--sel)}.bt-cards button[aria-pressed=true]{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 12%,var(--card))}
.bt-cards .row{display:flex;gap:8px}.bt-cards .bt-av{width:40px;height:40px}.bt-cards b{display:block;font-size:14px}.bt-cards small{color:var(--mute);font-size:12.5px;line-height:1.45}
.bt-big .bt-av:is(.k-bubble,.k-planet,.k-img){width:40px;height:40px}
@media (max-width:899px),(pointer:coarse){.bt-av:is(.k-bubble,.k-planet,.k-img),.bt-big .bt-av:is(.k-bubble,.k-planet,.k-img){width:50px;height:50px}}
@media (max-width:480px){.bt-icon-grid{grid-template-columns:repeat(6,minmax(0,1fr));gap:4px}.bt-dlg .bt-ip .bt-av{width:36px;height:36px}.bt-cards button{flex-direction:column;align-items:flex-start;gap:8px}}
"""

JS = r"""
/* ---- 头像 ---- */
let looks=null,uid=0,look="",photo="",photoUrl="";
async function loadLooks(){if(!looks)try{const r=await fetch("/bots/avatars",{credentials:"same-origin"});if(r.ok)looks=await r.json()}catch(e){}return looks}
function drawn(use,key,url){const i=(state.icons||[]).find(x=>x.key===key)||{},art=looks&&looks.art&&looks.art[use]&&looks.art[use][key];
  if(use==="img"&&url)return'<span class="bt-av k-img"><img class="bt-art" alt="" src="'+esc(url)+'"></span>';
  return art?'<span class="bt-av k-'+use+'">'+art.replaceAll("QID","bqd"+ ++uid)+"</span>":'<span class="bt-av k-line t-p"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+esc(i.path||"")+'"/></svg></span>'}
function drawLook(){const own=look==="img",use=own?"img":look||state.style;press($("bf-look"),b=>b.dataset.look===look);$("bf-up").hidden=!own;$("bf-icons").hidden=own;$("bf-face").innerHTML=drawn(own&&!photoUrl?state.style:use,icon,photoUrl);
  if(own)return;const at=document.activeElement&&document.activeElement.dataset.icon;$("bf-icons").innerHTML=(state.icons||[]).map(i=>'<button type="button" class="bt-ip" data-icon="'+esc(i.key)+'" title="'+esc(i.name)+'" aria-label="'+esc(i.name)+'" aria-pressed="'+(i.key===icon)+'">'+drawn(use,i.key)+"</button>").join("");
  if(at){const k=$("bf-icons").querySelector('[data-icon="'+at+'"]');if(k)k.focus()}}
function setIcon(k){icon=k;drawLook()}
function startLook(b){const v=b&&b.avatar||"",img=v.startsWith("img:");look=img?"img":v;photo="";photoUrl=img?"/bots/avatar?f="+encodeURIComponent(v.slice(4)):"";setIcon(b?b.icon:"bot");loadLooks().then(drawLook)}
function lookBody(){return look!=="img"?{avatar:look}:photo?{avatar_image:photo}:{}}  // 选了上传却没给图，就不带，服务端留着原来的
$("bf-look").onclick=e=>{const k=e.target.closest("[data-look]");if(k){look=k.dataset.look;drawLook()}};
const picker=document.createElement("input");picker.type="file";picker.accept="image/*";picker.id="bf-pick";picker.hidden=true;$("bf-up").append(picker);$("bf-file").onclick=()=>picker.click();
picker.onchange=()=>{const f=picker.files[0];picker.value="";if(!f)return;const url=URL.createObjectURL(f),im=new Image(),who=editing;
  im.onload=()=>{URL.revokeObjectURL(url);if(who!==editing)return;const n=Math.min(im.width,im.height),c=document.createElement("canvas"),g=c.getContext("2d");c.width=c.height=128;g.fillStyle="#fff";g.fillRect(0,0,128,128);g.drawImage(im,(im.width-n)/2,(im.height-n)/2,n,n,0,0,128,128);
    photo=photoUrl=c.toDataURL("image/jpeg",.86);formErr("bf-err");drawLook()};
  im.onerror=()=>{URL.revokeObjectURL(url);formErr("bf-err","这张图打不开，换一张试试")};im.src=url};
function drawCards(){$("bl-cards").innerHTML=looks.styles.map(s=>'<button type="button" data-style="'+s.id+'" aria-pressed="'+(s.id===state.style)+'"><span class="row">'+["briefcase","compass","wallet","mic"].map(k=>drawn(s.id,k)).join("")+"</span><span><b>"+esc(s.name)+"</b><small>"+esc(s.note)+"</small></span></button>").join("");$("bl-motion").checked=state.motion}
async function openLooks(){if(!await fresh())return;if(!await loadLooks()){toast("读不到头像，请稍后再试",true);return}drawCards();$("bt-looks").showModal()}
async function setLooks(body){if(await arrange(body)){await refresh();drawCards()}else $("bt-looks").close()}
$("bl-cards").onclick=e=>{const k=e.target.closest("[data-style]");if(k)setLooks({op:"style",style:k.dataset.style})};
$("bl-motion").onchange=e=>setLooks({op:"motion",on:e.target.checked});
"""
