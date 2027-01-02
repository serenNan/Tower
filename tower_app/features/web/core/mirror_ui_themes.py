"""mirror_ui_themes.py — 主题加载、防闪白切换、旧设置迁移与设置页主题/片段面板。"""
import html as _html
import json
import re
from urllib.parse import parse_qs, unquote, urlsplit

from tower_app.features.web.core import mirror_themes as themes

_COOKIE_RE = re.compile(r"(?:^|;\s*)(tn_theme|tn_theme_pal)=([^;\s]+)")
_HEAD_TAG = re.compile(r'(<script id="mirror-themes">.*?</script>)', re.S)


def _cookies(headers):
    raw = headers.get("Cookie") or "" if headers else ""
    out = {}
    for m in _COOKIE_RE.finditer(raw):
        out[m.group(1)] = unquote(m.group(2))
    return out


def _link_tag(el_id, href, extra=""):
    return f'<link id="{el_id}" rel="stylesheet" href="{href}"{extra}>'


def inject_links(html_text, req_path, headers):
    """服务端出口按 URL ?theme= 或 Cookie tn_theme 直接注入当前选中的主题与启用片段 <link>（零闪白）。"""
    if not isinstance(html_text, str) or 'id="mirror-themes"' not in html_text:
        return html_text
    q = parse_qs(urlsplit(req_path).query)
    q_theme = (q.get("theme") or [""])[0].strip()
    if q_theme == "default":
        return html_text  # 急救模式：不加载任何自定义主题或样式片段
    ck = _cookies(headers)
    tid = q_theme or ck.get("tn_theme", "")
    pal = "" if q_theme else ck.get("tn_theme_pal", "")
    links = []
    meta = themes.get_theme(tid) if (tid and tid != "default") else None
    eff_pal = ""
    if pal == "default":
        eff_pal = ""
    elif pal and pal != tid:
        eff_pal = pal
    elif not pal and meta and meta.get("base"):
        eff_pal = meta["base"]
    if eff_pal and eff_pal != "default" and eff_pal != tid:
        pmeta = themes.get_theme(eff_pal)
        if pmeta:
            links.append(_link_tag("tn-theme-pal-css", f'/themes/{pmeta["id"]}/theme.css?v={pmeta["etag"]}', f' data-theme-id="{pmeta["id"]}"'))
    if meta:
        extra = f' data-theme-id="{meta["id"]}" data-theme-bg="{meta["background"]}"'
        if meta.get("base"):
            extra += f' data-theme-base="{meta["base"]}"'
        links.append(_link_tag("tn-theme-css", f'/themes/{meta["id"]}/theme.css?v={meta["etag"]}', extra))
    snips, _ = themes.scan_snippets()
    for s in snips:
        if s["enabled"]:
            links.append(f'<link class="tn-snippet-css" data-snippet="{s["name"]}" rel="stylesheet" href="/themes/snippets/{s["name"]}.css?v={s["etag"]}">')
    if not links:
        return html_text
    block = "".join(links)
    return _HEAD_TAG.sub(lambda m: block + m.group(1), html_text, count=1)


HEAD_JS = r'''(function(){
if(window.tnThemes)return;
var KEY=window.tnThemeStorageKey||'tn-theme';
var noMigrate=!!window.tnThemeNoMigrate;
var noCookie=!!window.tnThemeNoCookie;
var PAL_KEY=noMigrate?'':'tn-theme-pal';
var baseUrl=String(window.tnThemeBase||'/themes').replace(/\/+$/,'');
var root=document.documentElement;
var qTheme='';
try{qTheme=(new URLSearchParams(location.search).get('theme')||'').trim()}catch(e){}
var safeMode=qTheme==='default';
var defTheme=window.tnThemeDefault||'aura';
var savedCur='default',savedPal='',cur='default',pal='',bgMap={},baseMap={};
(function(){var m=__BUILTIN_META__;for(var k in m){if(m[k][0])bgMap[k]=m[k][0];if(m[k][1])baseMap[k]=m[k][1]}})();
function setCookie(n,v){if(noCookie)return;try{document.cookie=n+'='+encodeURIComponent(v)+'; Path=/; SameSite=Lax; Max-Age=31536000'}catch(e){}}
function delCookie(n){if(noCookie)return;try{document.cookie=n+'=; Path=/; SameSite=Lax; Max-Age=0'}catch(e){}}
function escAttr(s){return String(s||'').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;')}
function themeHref(tid,etag){return baseUrl+'/'+encodeURIComponent(tid)+'/theme.css'+(etag?'?v='+encodeURIComponent(etag):'')}
function migrate(){
  pal='';
  var saved=null;
  try{saved=localStorage.getItem(KEY)}catch(e){}
  if(saved!==null&&saved!==''){
    if(PAL_KEY){try{pal=localStorage.getItem(PAL_KEY)||''}catch(e){}}
    return saved;
  }
  if(noMigrate)return defTheme;
  var oldSkin=null,oldPal=null;
  try{oldSkin=localStorage.getItem('tn-skin');oldPal=localStorage.getItem('tn-palette')}catch(e){}
  if(oldSkin&&oldSkin!=='default'){
    if(oldPal&&oldPal!=='aura'&&oldPal!==oldSkin){pal=oldPal;try{localStorage.setItem(PAL_KEY,pal)}catch(e){}}
    try{localStorage.setItem(KEY,oldSkin)}catch(e){}
    return oldSkin;
  }
  if(oldPal){
    try{localStorage.setItem(KEY,oldPal)}catch(e){}
    return oldPal;
  }
  return defTheme;
}
function effectivePal(){
  if(pal==='default')return 'default';
  if(pal&&pal!==cur)return pal;
  var b=baseMap[cur];
  if(b===undefined){
    var lnk=document.getElementById('tn-theme-css');
    if(lnk&&lnk.dataset.themeId===cur&&lnk.dataset.themeBase)b=lnk.dataset.themeBase;
  }
  return (b&&b!==cur)?b:'';
}
function syncAttrs(){
  root.dataset.themeId=cur;
  root.dataset.skin=cur;
  var ep=effectivePal();
  root.dataset.palette=ep||cur;
  var bg=bgMap[cur];
  if(bg===undefined){
    var lnk=document.getElementById('tn-theme-css');
    bg=(lnk&&lnk.dataset.themeId===cur)?(lnk.dataset.themeBg||''):undefined;
  }
  if(bg===undefined&&document.querySelector){
    var btn=document.querySelector('[data-theme-pick="'+String(cur).replace(/"/g,'\\"')+'"]');
    if(btn&&btn.dataset&&btn.dataset.bg!==undefined)bg=btn.dataset.bg;
  }
  if(bg)root.dataset.themeBg=bg;else delete root.dataset.themeBg;
  if(window.tnBgAlpha)window.tnBgAlpha.mark();
}
function fallbackDefault(){
  cur='default';pal='';
  ['tn-theme-css','tn-theme-pal-css'].forEach(function(id){var el=document.getElementById(id);if(el)el.remove()});
  syncAttrs();
}
function swapLink(elId,tid,etag,bg){
  return new Promise(function(resolve){
    var old=document.getElementById(elId);
    if(!tid||tid==='default'){if(old)old.remove();resolve(true);return}
    var href=themeHref(tid,etag);
    if(old&&old.dataset.themeId===tid&&(!etag||old.getAttribute('href')===href)){
      if(bg!==undefined)old.dataset.themeBg=bg;
      resolve(true);return;
    }
    var link=document.createElement('link');
    link.rel='stylesheet';link.href=href;link.dataset.themeId=tid;
    if(bg)link.dataset.themeBg=bg;
    var done=false;
    function finish(ok){
      if(done)return;done=true;
      if(ok){if(old)old.remove();link.id=elId}
      else{link.remove()}
      resolve(ok);
    }
    link.onload=function(){finish(true)};
    link.onerror=function(){finish(false)};
    document.head.appendChild(link);
  });
}
function apply(opts){
  if(safeMode){
    cur='default';pal='';
    ['tn-theme-css','tn-theme-pal-css'].forEach(function(id){var el=document.getElementById(id);if(el)el.remove()});
    document.querySelectorAll('.tn-snippet-css').forEach(function(el){el.remove()});
    syncAttrs();
    return Promise.resolve(true);
  }
  var ep=effectivePal();
  var p1=swapLink('tn-theme-pal-css',ep&&ep!=='default'&&ep!==cur?ep:'default');
  var p2=swapLink('tn-theme-css',cur,opts&&opts.etag,opts&&opts.bg).then(function(ok){
    if(!ok&&cur!=='default'){fallbackDefault()}
    else{syncAttrs()}
    return ok;
  });
  syncAttrs();
  return Promise.all([p1,p2]);
}
function initLink(elId,tid,isMain){
  var old=document.getElementById(elId);
  if(!tid||tid==='default'){if(old)old.remove();return true}
  if(old&&old.dataset.themeId===tid){
    if(isMain&&old.addEventListener)old.addEventListener('error',function(){if(cur===tid)fallbackDefault()},{once:true});
    return true;
  }
  if(old)old.remove();
  if(document.readyState==='loading'&&typeof document.write==='function'){
    document.write('<'+'link id="'+elId+'" rel="stylesheet" href="'+escAttr(themeHref(tid))+'" data-theme-id="'+escAttr(tid)+'">');
    var el=document.getElementById(elId);
    if(el&&el.addEventListener&&isMain){
      el.addEventListener('error',function(){if(cur===tid)fallbackDefault()},{once:true});
    }
    return true;
  }
  return false;
}
function initApply(){
  if(safeMode){apply();return}
  var ep=effectivePal();
  var palTid=ep&&ep!=='default'&&ep!==cur?ep:'default';
  var ok1=initLink('tn-theme-pal-css',palTid,false);
  var ok2=initLink('tn-theme-css',cur,true);
  syncAttrs();
  if(!ok1||!ok2)apply();
}
function set(id,opts){
  id=(id||'default').trim()||'default';
  safeMode=false;savedCur=id;savedPal='';cur=id;pal='';
  try{localStorage.setItem(KEY,cur);if(PAL_KEY)localStorage.removeItem(PAL_KEY)}catch(e){}
  setCookie('tn_theme',cur);delCookie('tn_theme_pal');
  if(opts&&opts.bg!==undefined)bgMap[cur]=opts.bg;
  if(opts&&opts.base!==undefined)baseMap[cur]=opts.base;
  return apply(opts).then(function(r){
    document.querySelectorAll('[data-theme-pick]').forEach(function(b){
      b.setAttribute('aria-pressed',b.dataset.themePick===cur?'true':'false');
    });
    return r;
  });
}
function reconcile(list){
  if(safeMode||qTheme||!savedCur||savedCur==='default')return;
  var found=null;
  (list||[]).forEach(function(t){if(t&&t.id===savedCur)found=t});
  if(!found){
    if(cur!=='default')fallbackDefault();
    return;
  }
  if(found.background!==undefined)bgMap[savedCur]=found.background;
  if(found.base!==undefined)baseMap[savedCur]=found.base;
  if(cur!==savedCur){
    cur=savedCur;pal=savedPal;
    apply({etag:found.etag,bg:found.background,base:found.base});
  }else{
    syncAttrs();
  }
}
function syncSnippets(list){
  if(safeMode)return;
  var want={};
  (list||[]).forEach(function(s){if(s.enabled)want[s.name]=s.etag||''});
  document.querySelectorAll('.tn-snippet-css').forEach(function(el){
    var n=el.dataset.snippet;
    if(!(n in want))el.remove();
  });
  Object.keys(want).forEach(function(n){
    var href='/themes/snippets/'+encodeURIComponent(n)+'.css'+(want[n]?'?v='+encodeURIComponent(want[n]):'');
    var curEl=document.querySelector('.tn-snippet-css[data-snippet="'+n.replace(/"/g,'\\"')+'"]');
    if(curEl&&curEl.getAttribute('href')===href)return;
    var el=document.createElement('link');
    el.rel='stylesheet';el.className='tn-snippet-css';el.dataset.snippet=n;el.href=href;
    el.onload=function(){if(curEl)curEl.remove()};
    el.onerror=function(){el.remove()};
    document.head.appendChild(el);
  });
}
if(safeMode){
  savedCur='default';savedPal='';cur='default';pal='';
}else if(qTheme){
  savedCur=qTheme;savedPal='';cur=qTheme;pal='';
}else{
  savedCur=migrate();savedPal=pal;cur=savedCur;
  setCookie('tn_theme',savedCur);
  if(savedPal)setCookie('tn_theme_pal',savedPal);else delCookie('tn_theme_pal');
}
window.tnThemes={
  get:function(){return cur},
  saved:function(){return savedCur},
  set:set,
  apply:apply,
  reconcile:reconcile,
  syncSnippets:syncSnippets,
  setBgMap:function(m){bgMap=Object.assign({},bgMap,m||{});syncAttrs()},
  setBaseMap:function(m){baseMap=Object.assign({},baseMap,m||{});syncAttrs()},
  safeMode:function(){return safeMode}
};
// 兼容旧接口调用（访客页/脚本等）
window.tnSkins={set:function(v){set(v)},apply:function(){syncAttrs()}};
window.tnPalettes={set:function(v){set(v)},apply:function(){syncAttrs()}};
window.addEventListener('storage',function(e){
  if(e.key!==KEY&&e.key!==null&&!(PAL_KEY&&e.key===PAL_KEY)||qTheme||safeMode)return;  // 网址里点名看某个主题的页面不跟着换
  savedCur=migrate();savedPal=pal;cur=savedCur;setCookie('tn_theme',savedCur);
  if(savedPal)setCookie('tn_theme_pal',savedPal);else delCookie('tn_theme_pal');
  apply().then(function(){document.querySelectorAll('[data-theme-pick]').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.themePick===cur?'true':'false')})});
});
initApply();
})()'''


def _builtin_meta_json():
    good, _ = themes.scan(builtin_only=True)
    meta = {}
    for t in good:
        if t.get("background") or t.get("base"):
            meta[t["id"]] = [t.get("background", ""), t.get("base", "")]
    return json.dumps(meta, ensure_ascii=False, separators=(",", ":"))


HEAD_JS = HEAD_JS.replace("__BUILTIN_META__", _builtin_meta_json())
HEAD = '<script id="mirror-themes">' + HEAD_JS + '</script>'

def _initial_cards():
    good, _ = themes.scan()
    all_t = [{"id": "default", "name": "Tower 默认", "author": "Tower", "description": "默认浅/深色外观",
              "note": "", "own": False, "etag": "", "background": "",
              "preview": {"light": ["#ffffff", "#0d0d0d", "#2f6fe4"], "dark": ["#212121", "#ececec", "#7aa2f7"]}}] + good
    out = []
    for t in all_t:
        pv = (t.get("preview") or {}).get("light") or ["#ffffff", "#0d0d0d", "#2f6fe4"]
        dots = "".join(f'<i style="background:{_html.escape(c)}"></i>' for c in pv)
        tag = "自带" if t["id"] == "default" or not t.get("own") else "自己"
        meta = " · ".join(x for x in (t.get("author", ""), t.get("note", "") or t.get("description", "")) if x)
        out.append(
            f'<button type="button" class="stg-th-card" data-theme-pick="{_html.escape(t["id"])}" '
            f'data-etag="{_html.escape(t.get("etag", ""))}" data-bg="{_html.escape(t.get("background", ""))}" '
            f'data-base="{_html.escape(t.get("base", ""))}" '
            f'title="{_html.escape(t["name"])}" aria-pressed="false">'
            f'<span class="stg-th-top"><span class="stg-th-name" title="{_html.escape(t["name"])}">{_html.escape(t["name"])}</span>'
            f'<span class="stg-th-tag">{tag}</span></span>'
            f'<span class="stg-th-dots">{dots}</span>'
            + (f'<span class="stg-th-meta" title="{_html.escape(meta)}">{_html.escape(meta)}</span>' if meta else "")
            + "</button>"
        )
    return "".join(out)


PANEL = ('''<div class="stg-themes" id="tnThemePanel">
<h4>主题</h4>
<div class="stg-th-grid" id="tnThemeGrid" role="group" aria-label="主题">'''
         + _initial_cards()
         + '''</div>
<div class="stg-th-bad" id="tnThemeBad" hidden></div>
<div class="stg-snips" id="tnSnipWrap">
<h4>自定义样式片段 <small id="tnSnipMsg" role="status"></small></h4>
<div class="stg-snip-list" id="tnSnipList"><p class="stg-snip-empty">暂无片段。将 .css 文件放入 .local/themes/snippets/ 后刷新设置即可开关。</p></div>
<div class="stg-th-bad" id="tnSnipBad" hidden></div>
</div>
</div>''')

PANEL_CSS = '''.stg-themes{margin:0 0 16px}
.stg-th-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(148px,1fr));gap:8px;margin-bottom:10px}
.stg-th-card{display:flex;flex-direction:column;align-items:flex-start;gap:6px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:inherit;text-align:left;cursor:pointer;min-height:44px;min-width:0;overflow:hidden}
.stg-th-card:hover{border-color:var(--mute)}
.stg-th-card[aria-pressed="true"]{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc);background:var(--sunk)}
.stg-th-top{display:flex;align-items:center;justify-content:space-between;width:100%;gap:6px;min-width:0}
.stg-th-name{font-size:13px;font-weight:600;color:var(--fg);line-height:1.3;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.stg-th-tag{flex:none;padding:1px 6px;border-radius:999px;font-size:10px;font-weight:500;background:var(--sunk);color:var(--mute);border:1px solid var(--line)}
.stg-th-card[aria-pressed="true"] .stg-th-tag{background:var(--card)}
.stg-th-dots{display:flex;gap:5px;align-items:center}
.stg-th-dots i{width:14px;height:14px;border-radius:50%;border:1px solid var(--line);display:inline-block}
.stg-th-meta{font-size:11px;color:var(--mute);line-height:1.35;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.stg-th-bad{margin:6px 0 10px;padding:8px 10px;border:1px solid var(--old);border-radius:8px;font-size:12px;color:var(--old);background:var(--card);line-height:1.5}
.stg-th-bad div+div{margin-top:4px}
.stg-snips{margin-top:12px}
.stg-snips h4 small{margin-left:8px;font-weight:400;color:var(--mute)}
.stg-snip-list{border:1px solid var(--line);border-radius:10px;background:var(--card);overflow:hidden}
.stg-snip-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:9px 12px;font-size:13px;cursor:pointer;min-height:40px}
.stg-snip-row+.stg-snip-row{border-top:1px solid var(--line)}
.stg-snip-row input{width:18px;height:18px;accent-color:var(--acc);cursor:pointer;margin:0}
.stg-snip-empty{margin:0;padding:10px 12px;font-size:12px;color:var(--mute)}'''

PANEL_JS = r'''<script>(function(){if(window.__tnThemesUI)return;window.__tnThemesUI=1;
var csrf='',lastData=null,DEF_PREVIEW={light:['#ffffff','#0d0d0d','#2f6fe4'],dark:['#212121','#ececec','#7aa2f7']};
function mode(){return document.documentElement.dataset.theme==='dark'?'dark':'light'}
function esc(s){return String(s||'').replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function cardHtml(t,cur){
  var pv=(t.preview&&(t.preview[mode()]||t.preview.light||t.preview.dark))||DEF_PREVIEW[mode()];
  var dots=pv.map(function(c){return '<i style="background:'+esc(c)+'"></i>'}).join('');
  var tag=t.id==='default'?'自带':(t.own?'自己':'自带');
  var meta=[t.author,t.note||t.description].filter(Boolean).join(' · ');
  return '<button type="button" class="stg-th-card" data-theme-pick="'+esc(t.id)+'" data-etag="'+esc(t.etag||'')+'" data-bg="'+esc(t.background||'')+'" data-base="'+esc(t.base||'')+'" title="'+esc(t.name)+'" aria-pressed="'+(cur===t.id?'true':'false')+'">'
    +'<span class="stg-th-top"><span class="stg-th-name" title="'+esc(t.name)+'">'+esc(t.name)+'</span><span class="stg-th-tag">'+tag+'</span></span>'
    +'<span class="stg-th-dots">'+dots+'</span>'
    +(meta?'<span class="stg-th-meta" title="'+esc(meta)+'">'+esc(meta)+'</span>':'')
    +'</button>';
}
function render(data){
  lastData=data;
  var grid=document.getElementById('tnThemeGrid');if(!grid)return;
  var bgMap={},baseMap={};
  var all=[{id:'default',name:'Tower 默认',author:'Tower',description:'默认浅/深色外观',preview:DEF_PREVIEW,own:false,background:'',base:'',etag:''}].concat(data.themes||[]);
  all.forEach(function(t){if(t.background)bgMap[t.id]=t.background;if(t.base)baseMap[t.id]=t.base});
  if(window.tnThemes){
    window.tnThemes.setBgMap(bgMap);
    if(window.tnThemes.setBaseMap)window.tnThemes.setBaseMap(baseMap);
    window.tnThemes.reconcile(data.themes||[]);
  }
  var cur=window.tnThemes?window.tnThemes.get():'default';
  grid.innerHTML=all.map(function(t){return cardHtml(t,cur)}).join('');
  var bad=document.getElementById('tnThemeBad');
  if(bad){
    var bl=data.bad||[];
    bad.hidden=!bl.length;
    bad.innerHTML=bl.map(function(b){return '<div>主题「'+esc(b.id)+'」未启用：'+esc(b.reason)+'</div>'}).join('');
  }
  var sl=document.getElementById('tnSnipList');
  if(sl){
    var snips=data.snippets||[];
    if(!snips.length){
      sl.innerHTML='<p class="stg-snip-empty">暂无片段。将 .css 文件放入 .local/themes/snippets/ 后刷新设置即可开关。</p>';
    }else{
      sl.innerHTML=snips.map(function(s){
        return '<label class="stg-snip-row"><span>'+esc(s.name)+'.css</span><input type="checkbox" role="switch" data-snip-toggle="'+esc(s.name)+'"'+(s.enabled?' checked':'')+'></label>';
      }).join('');
    }
    if(window.tnThemes)window.tnThemes.syncSnippets(snips);
  }
  var sbad=document.getElementById('tnSnipBad');
  if(sbad){
    var sbl=data.bad_snippets||[];
    sbad.hidden=!sbl.length;
    sbad.innerHTML=sbl.map(function(b){return '<div>片段「'+esc(b.name)+'」已拦截：'+esc(b.reason)+'</div>'}).join('');
  }
}
function load(){
  return fetch('/themes',{credentials:'same-origin',cache:'no-store'}).then(function(r){return r.ok?r.json():null}).then(function(d){
    if(!d)return;if(d.token)csrf=d.token;render(d);
  }).catch(function(){});
}
function saySnip(t){var el=document.getElementById('tnSnipMsg');if(el)el.textContent=t}
document.addEventListener('click',function(e){
  var t=e.target;if(!t.closest)return;
  var pick=t.closest('[data-theme-pick]');
  if(pick&&window.tnThemes){
    window.tnThemes.set(pick.dataset.themePick,{etag:pick.dataset.etag,bg:pick.dataset.bg,base:pick.dataset.base});
    return;
  }
  if(t.closest('#tnSet')||t.closest('#stg .stg-tab[data-cat="look"]'))load();
});
document.addEventListener('change',function(e){
  var box=e.target;
  if(!box.matches||!box.matches('[data-snip-toggle]'))return;
  var name=box.dataset.snipToggle,on=box.checked;
  saySnip('保存中…');
  fetch('/themes/snippets',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':csrf},body:JSON.stringify({name:name,enabled:on})})
    .then(function(r){return r.json().then(function(d){return{ok:r.ok,d:d}})})
    .then(function(res){
      if(!res.ok){box.checked=!on;saySnip((res.d&&res.d.error)||'保存失败');return}
      saySnip('已生效');render(res.d);
    }).catch(function(){box.checked=!on;saySnip('保存失败')});
});
function syncFromDom(){
  var grid=document.getElementById('tnThemeGrid');if(!grid||!window.tnThemes)return;
  var bgMap={},cur=window.tnThemes.get();
  grid.querySelectorAll('[data-theme-pick]').forEach(function(b){
    if(b.dataset.bg)bgMap[b.dataset.themePick]=b.dataset.bg;
    b.setAttribute('aria-pressed',b.dataset.themePick===cur?'true':'false');
  });
  window.tnThemes.setBgMap(bgMap);
}
new MutationObserver(function(){if(lastData)render(lastData)}).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
document.addEventListener('DOMContentLoaded',function(){
  syncFromDom();
  if(location.hash==='#settings'&&document.getElementById('tnThemeGrid'))load();
});
})()</script>'''
