"""mirror_ui_appinfo.py — 设置弹层里的「App」分类：只读展示这台设备上的 App 现状。

数据不在网页里存，全靠原生回填：网页打开分类或点刷新时发 `{"type":"appInfo","op":"query"}`，
原生算好后调 `window.tnApp({server,state,version,cache})`。没有 App（浏览器直接开网页）时控件保持
「只在 App 里可用」的置灰态，不会编造数值。改地址、令牌等写入项仍走原生设置窗口。"""

_ID = ("server", "state", "version", "cache")

PANEL = ('<h4>App</h4><div class="stg-app" id="stgApp" data-app-off="1">'
         '<div class="stg-app-row"><span>服务器地址</span><b id="tnAppServer">—</b></div>'
         '<div class="stg-app-row"><span>连接状态</span><b id="tnAppState">—</b></div>'
         '<div class="stg-app-row"><span>App 版本</span><b id="tnAppVersion">—</b></div>'
         '<div class="stg-app-row"><span>网页缓存</span><b id="tnAppCache">—</b></div>'
         '<button type="button" class="stg-app-btn" id="tnAppRefresh" data-app="refresh">刷新</button>'
         '<button type="button" class="stg-app-btn" id="tnAppPrefs" hidden>打开 App 设置</button>'
         '<p class="stg-app-tip">这些是这台设备上 App 的实际情况，只读展示；改地址、公网令牌、锁屏请在'
         '「App 设置」里改。没在用 App 时这里不显示数值。</p>'
         '</div>')

CSS = """.stg-app{display:flex;flex-direction:column;gap:8px}
.stg-app-row{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:11px 14px;border:1px solid var(--line);border-radius:10px;background:var(--card);font-size:14px}
.stg-app-row b{font-weight:600;word-break:break-all;text-align:right}
.stg-app-btn{align-self:flex-start;margin-top:2px;padding:9px 14px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:600 13px var(--sans);cursor:pointer}
.stg-app[data-app-off="1"] .stg-app-row b,.stg-app-btn:disabled{opacity:.45}
.stg-app-btn:disabled{cursor:not-allowed}
.stg-app-tip{margin:4px 0 0;font-size:12px;color:var(--mute);line-height:1.6}"""

JS = """<script>(function(){if(window.__tnApp)return;window.__tnApp=1;
var ID=%s;
function bridge(){try{return window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.tower}catch(e){return null}}
function send(op){var b=bridge();if(!b)return false;try{b.postMessage({type:'appInfo',op:op});return true}catch(e){return false}}
function put(id,text){var n=document.getElementById('tnApp'+id);if(n)n.textContent=text}
function paint(state,supported){
 var ok=!!supported&&!!state,g=document.getElementById('stgApp'),rb=document.getElementById('tnAppRefresh');
 if(g)g.dataset.appOff=ok?'':'1';
 if(rb)rb.disabled=!ok;
 var pb=document.getElementById('tnAppPrefs');if(pb)pb.hidden=!ok||!/TowerLite\//.test(navigator.userAgent);  // 只有新壳听得懂
 if(!ok){ID.forEach(function(k){put(k.charAt(0).toUpperCase()+k.slice(1),'—')});return}
 put('Server',state.server||'未连接');put('State',state.state||'—');
 put('Version',state.version||'—');put('Cache',state.cache||'—')}
/* 原生 -> 网页：打开分类、点刷新、清缓存后都由这里回填。 */
window.tnApp=function(payload){try{paint(payload&&payload.state,!!(payload&&payload.supported))}catch(e){}}
document.addEventListener('click',function(e){var t=e.target;if(!t||!t.closest)return;
 if(t.closest('#tnAppPrefs')){try{bridge().postMessage({type:'settings',op:'open'})}catch(e){}return}
 if(t.closest('#tnAppRefresh')||t.closest('#stg button[data-cat="app"]'))send('query')});
})()</script>""" % ("[" + ",".join('"%s"' % k for k in _ID) + "]")
