"""mirror_ui_menubar.py — 设置弹层「App」分类顶部的 Mac 顶部菜单栏图标开关。

设置面板是网页（mirror_settings），菜单栏图标是 Mac 原生状态项（MacMenuBarController），
所以这一开关不自存偏好，经桥接和原生双向同步（`menuBar` 消息）：
网页 -> 原生 {"type":"menuBar","op":"show"|"hide"|"query"}，
原生 -> 网页 window.tnMenuBar({visible,supported})。
没装 Mac App / 普通浏览器打开时控件保持置灰不可选，不会误改状态。"""

PANEL = ('<h4>顶部菜单栏</h4><div class="stg-mb" id="stgMenuBar" data-mb-off="1">'
         '<label class="stg-mb-row">显示顶部菜单栏图标<input type="checkbox" id="tnMenuBarOn" data-menubar="on" disabled></label>'
         '<p class="stg-mb-tip">在 Mac 右上角菜单栏显示塔台状态图标，右键图标也可直接隐藏；仅 Mac App 可用。</p>'
         '</div>')

CSS = """.stg-mb{display:flex;flex-direction:column;gap:8px;margin-bottom:18px}
.stg-mb-row{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:var(--card);font-size:14px;font-weight:600;cursor:pointer}
.stg-mb-row input{width:18px;height:18px;margin:0;accent-color:var(--acc);cursor:pointer}
.stg-mb-row input:disabled{cursor:not-allowed;opacity:.45}
.stg-mb-tip{margin:0;font-size:12px;color:var(--mute);line-height:1.6}"""

JS = """<script>(function(){if(window.__tnMenuBar)return;window.__tnMenuBar=1;
function bridge(){try{return window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.tower}catch(e){return null}}
function send(op){var b=bridge();if(!b)return false;try{b.postMessage({type:'menuBar',op:op});return true}catch(e){return false}}
function paint(visible,supported){
  var on=!!visible,ok=!!supported;
  var sw=document.getElementById('tnMenuBarOn');if(sw){sw.disabled=!ok;sw.checked=on}
  var g=document.getElementById('stgMenuBar');if(g)g.dataset.mbOff=ok?'':'1'}
/* 原生 -> 网页：加载完成、打开设置或切到 App 分类时回填当前显隐状态。 */
window.tnMenuBar=function(state){try{paint(state&&state.visible,!!(state&&state.supported))}catch(e){}}
document.addEventListener('change',function(e){var t=e.target;if(!t||t.id!=='tnMenuBarOn')return;
  if(!send(t.checked?'show':'hide'))paint(false,false)});
document.addEventListener('click',function(e){var t=e.target;if(!t||!t.closest)return;
  if((t.closest('#tnSet')||t.closest('#stg button[data-cat="app"]'))&&bridge())send('query')});
})()</script>"""
