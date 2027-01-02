"""theme_ui.py — 访客自己选主题：顶栏一个调色盘按钮，弹层里选外观（浅/深/跟随系统）、对话样式、主题。
选项、样式和存取全部沿用核心的 mirror_ui_appearance / mirror_ui_themes / mirror_ui_chatstyle，只记在访客自己的浏览器里，不进服务器、不影响主人和别的访客。
没选过的访客保持原来的样子（Tower 默认外观、跟随系统明暗）。"""
import html
import json

import tower_app.features.web.core.mirror_themes as theme_engine
import tower_app.features.web.core.mirror_ui_appearance as appearance
import tower_app.features.web.core.mirror_ui_chatstyle as chatstyle
import tower_app.features.web.core.mirror_ui_themes as ui_themes

HEAD = (
    '<script>window.tnThemeDefault="default";window.tnThemeStorageKey="tn-share-theme";'
    'window.tnThemeNoCookie=true;window.tnThemeNoMigrate=true;'
    'window.tnThemeBase=location.pathname.replace(/\\/+$/,"").replace(/\\/(?:s|i)\\/.*$/,"")+"/theme";'
    'window.tnChatStyleDefault="bubble"</script>'
    + appearance.HEAD + ui_themes.HEAD + chatstyle.HEAD
)
CSS = appearance.PANEL_CSS + chatstyle.PANEL_CSS + ui_themes.PANEL_CSS + """
#th-btn svg{width:18px;height:18px;display:block}
.th-box h4{margin:0 0 8px;font-size:13px;font-weight:500;color:var(--mute)}.th-box .stg-lv button{justify-content:center;min-height:40px}.th-box .br-acts button{min-height:40px}
"""


def _guest_themes_panel():
    good, _ = theme_engine.scan(builtin_only=True)
    opts = [{"id": "default", "name": "Tower 默认", "etag": "", "background": ""}] + good
    cards = "".join(
        f'<button type="button" class="stg-th-card" data-theme-pick="{html.escape(t["id"])}" '
        f'data-etag="{html.escape(t.get("etag", ""))}" data-bg="{html.escape(t.get("background", ""))}" '
        f'data-base="{html.escape(t.get("base", ""))}" '
        f'title="{html.escape(t["name"])}" aria-pressed="false">'
        f'<span class="stg-th-name" title="{html.escape(t["name"])}">{html.escape(t["name"])}</span></button>'
        for t in opts
    )
    return f'<h4>主题</h4><div class="stg-th-grid" role="group" aria-label="主题">{cards}</div>'


PANEL = "<h3>主题</h3>" + appearance.PANEL + chatstyle.PANEL + _guest_themes_panel() + '<div class="br-acts"><button type="button" class="pri" data-th-x>完成</button></div>'

JS = r"""
(function(){
var ICON='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22a10 10 0 1 1 10-10c0 2.8-2.2 4-4.5 4H15a2 2 0 0 0-1.5 3.3c.9 1.1.2 2.7-1.5 2.7z"/><path d="M13.5 6.5h.01M17.5 10.5h.01M8.5 7.5h.01M6.5 12.5h.01"/></svg>',box=null,from=null;
function close(){if(!box)return;box.remove();box=null;document.removeEventListener('keydown',key,true);if(from&&from.isConnected)from.focus()}
function key(e){if(e.key==='Escape'){e.stopPropagation();close()}}
function markThemes(){if(!box||!window.tnThemes)return;var c=window.tnThemes.get();box.querySelectorAll('[data-theme-pick]').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.themePick===c?'true':'false')})}
function open(){if(box)return close();from=document.getElementById('th-btn');box=document.createElement('div');box.id='stg';box.className='br-ov';
  box.innerHTML='<div class="br-box th-box" role="dialog" aria-modal="true" aria-label="主题">'+__PANEL__+'</div>';
  box.addEventListener('click',function(e){
    var p=e.target.closest&&e.target.closest('[data-theme-pick]');
    if(p&&window.tnThemes){window.tnThemes.set(p.dataset.themePick,{etag:p.dataset.etag,bg:p.dataset.bg,base:p.dataset.base}).then(markThemes);return}
    if(e.target===box||e.target.closest('[data-th-x]'))close();
  });
  document.addEventListener('keydown',key,true);document.body.appendChild(box);
  window.tnAppearance.apply();window.tnThemes.apply();markThemes();window.tnChatStyle.apply();box.querySelector('[data-th-x]').focus()}
function btn(){var host=document.querySelector('.head .acts'),b=document.getElementById('th-btn');if(!host)return;
  if(!b){b=document.createElement('button');b.type='button';b.id='th-btn';b.className='pill ico';b.title='主题';b.setAttribute('aria-label','主题');b.innerHTML=ICON;b.onclick=open}
  if(b.parentNode!==host)host.appendChild(b)}
document.addEventListener('DOMContentLoaded',btn);window.addEventListener('sh-share',btn);
})();
""".replace("__PANEL__", json.dumps(PANEL, ensure_ascii=False).replace("</", "<\\/"))
