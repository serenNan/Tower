"""page_assets_guard.py — 外置文件配套的两小段页内脚本（见 page_assets.py）。
guard()：页面开完后空闲时逐个存下还没有的文件，存成一个就记进 cookie，下次服务端才引用它；
已引用的文件万一没取到，清掉记录、换回内联版重开一次；写着字就只提示，一分钟内不重复自动重开。
SETTLE 跟在最后一个外置样式后：固定了浅色/深色或排版方式时，画第一帧之前先套好。"""
import json

COOKIE = "tn_have"  # 这台浏览器存过的文件，取名字前 8 位、用点隔开

# 必须排在 head 最前：抢在自动刷新、断网提示包装 fetch 之前留一份原始的。
# 等服务回来用图片探测而不是 fetch：部分页面的安全策略不许 fetch，图片都放行。
_JS = r"""(function(){var L=__LIST__,K='tn-assets-at',F=window.fetch,off=false,going=false;
function have(){var m=/(?:^|; )__COOKIE__=([0-9a-f.]+)/.exec(document.cookie);return m?m[1].split('.'):[]}
function save(ids){document.cookie='__COOKIE__='+have().filter(function(x){return ids.indexOf(x)<0}).concat(ids).slice(-80).join('.')+';path=/;max-age=604800;samesite=lax'}
function next(){var u=L[0];if(!u||off||!F)return;F.call(window,u,{credentials:'same-origin'}).then(function(r){return r.ok?r.arrayBuffer():Promise.reject()}).then(function(){save([u.slice(4,12)])}).catch(function(){}).then(function(){if(L[0]===u)L.shift();setTimeout(next,50)})}
function typed(){return [].some.call(document.querySelectorAll('textarea,input'),function(e){return !/^(hidden|checkbox|radio|button|submit|file|range)$/.test(e.type)&&e.value&&e.value!==e.defaultValue})||!!document.querySelector('.atts .att')}
function again(){document.cookie='__COOKIE__=;path=/;max-age=0;samesite=lax';location.reload()}
function ask(){if(!document.body){document.addEventListener('DOMContentLoaded',ask,{once:true});return}
if(document.getElementById('tn-half'))return;var d=document.createElement('div'),b=document.createElement('button');d.id='tn-half';d.setAttribute('role','alert');
d.style.cssText='position:fixed;left:12px;right:12px;top:calc(env(safe-area-inset-top) + 12px);z-index:2147483000;display:flex;align-items:center;gap:12px;padding:10px 14px;border-radius:12px;background:#212121;color:#fff;font:15px/1.4 system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.3)';
d.appendChild(document.createElement('span')).textContent=typed()?'页面没加载全。写的字请先复制，再重新打开':'页面没加载全';d.firstChild.style.flex='1';
b.type='button';b.textContent='重新打开';b.style.cssText='flex:none;min-height:44px;padding:0 14px;border:0;border-radius:10px;background:#fff;color:#111;font:600 15px system-ui,sans-serif';
b.onclick=again;d.appendChild(b);document.body.appendChild(d)}
function wait(n){if(off)return;var i=new Image();i.onload=function(){if(!off)typed()?ask():again()};
i.onerror=function(){n<20?setTimeout(function(){wait(n+1)},1500):ask()};i.src='/apple-touch-icon.png?t='+Date.now()}
function fail(){if(off)return;var at=Date.now();window.removeEventListener('error',seen,true);
try{at=+sessionStorage.getItem(K)||0;sessionStorage.setItem(K,Date.now())}catch(e){}
if(Date.now()-at<60000||typed())ask();else wait(0)}
function seen(e){var t=e.target;if(t&&/^(SCRIPT|LINK)$/.test(t.tagName)&&(t.getAttribute('src')||t.getAttribute('href')||'').indexOf('/_a/')===0)fail()}
window.addEventListener('error',seen,true);
// 页面下完 2 秒后开始存；有大图迟迟下不完的，正文出来 8 秒后也开始
function start(){if(!going){going=true;next()}}
document.addEventListener('DOMContentLoaded',function(){save([].map.call(document.querySelectorAll('script[src^="/_a/"],link[href^="/_a/"]'),function(e){return(e.getAttribute('src')||e.getAttribute('href')).slice(4,12)}));setTimeout(start,8000)});
window.addEventListener('load',function(){setTimeout(start,2000)});
window.addEventListener('pagehide',function(){off=true});
window.addEventListener('pageshow',function(e){if(e.persisted){off=false;going=true;next()}})
})()""".replace("__COOKIE__", COOKIE)


def guard(missing):
    """missing：这页还内联着、等空闲时要存的文件地址。"""
    return '<script id="tn-assets">' + _JS.replace("__LIST__", json.dumps(missing, separators=(",", ":"))) + "</script>"


SETTLE = "<script>try{tnAppearance.apply();tnLayout.apply&&tnLayout.apply()}catch(e){}</script>"
