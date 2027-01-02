"""语音小球多大：每台设备自己拖着调，存 localStorage 的 tower.voice.size（直径，像素），空的按 DEFAULT。
#orb 的宽高就是它，页面别处要让开小球的读 html 上的 --orb-size。设置里的滑条、右键菜单里的滑条改的是同一个数，改完发一个同名事件，几处跟着变。"""
from . import mirror_voice_mics as mics, mirror_voice_prefs as prefs

KEY = 'tower.voice.size'
LOW, HIGH, DEFAULT = 28, 96, 44


def slider(attrs):
    return f'<input type="range" {attrs} min="{LOW}" max="{HIGH}" value="{DEFAULT}" aria-label="小球大小">'


# 设置里的「语音」。示意的那颗由小球自己的脚本画（开着设置时真的那颗是收起来的），语音页没装小球就不出
PANEL = (prefs.PANEL + mics.PANEL
         + '<div class="vp-group"><h4>语音小球</h4><div class="vp-card">'
         + '<div class="vp-row vp-col"><div class="vp-head"><span class="vp-label">小球大小</span></div>'
         + '<div class="orb-size"><span>小</span>' + slider('data-voice-size') + '<span>大</span></div>'
         + '<div id="orbSample" class="orb-sample" inert hidden></div></div>'
         + '<div class="vp-row"><div class="orb-more"><button type="button" data-voice-usual>恢复默认大小</button><button type="button" data-voice-home>小球放回原处</button><a href="/voice">风格、规则与独立语音页 →</a></div></div>'
         + '</div><p class="orb-tip">按住小球能拖到别处。<span>在小球上点右键也能改大小。</span>只管这台设备。</p></div>')

PANEL_CSS = prefs.CSS + mics.PANEL_CSS + '''
.orb-size{display:flex;align-items:center;gap:12px;color:var(--mute);font-size:13px}.orb-size input{flex:1;min-width:0;height:30px;margin:0;accent-color:var(--acc);cursor:pointer}
.orb-sample{display:grid;place-items:center;height:112px;margin-top:6px;border-radius:var(--r-sm);background:var(--bg)}.orb-sample[hidden]{display:none}
.orb-more{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;width:100%}
.orb-more button{min-height:32px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:500 13px var(--sans);cursor:pointer}.orb-more button:hover:not(:disabled){background:var(--sel)}.orb-more button:disabled{opacity:.42;cursor:default}
.orb-more a{margin-left:auto;color:var(--acc);font-size:13px;text-decoration:none}.orb-more a:hover{text-decoration:underline}
.orb-tip{margin:8px 2px 0;color:var(--mute);font-size:12px;line-height:1.6}@media(hover:none){.orb-tip span{display:none}}
@media(max-width:899px){.orb-tip span{display:none}.orb-size input{height:40px}.orb-more button,.orb-more a{min-height:42px;display:inline-flex;align-items:center}.orb-more a{margin-left:0}}'''

JS = prefs.JS + mics.JS + '''<script>(function(){if(window.__tnOrbSize)return;window.__tnOrbSize=1;
var KEY="'''+KEY+'''",USUAL='''+str(DEFAULT)+''';
function mark(){var now=0;try{now=+localStorage.getItem(KEY)}catch(e){}if(!(now>='''+str(LOW)+'''&&now<='''+str(HIGH)+'''))now=USUAL;
document.querySelectorAll("#stg [data-voice-size]").forEach(function(i){i.value=now});
document.querySelectorAll("#stg [data-voice-usual]").forEach(function(b){b.disabled=now===USUAL})}
function save(key,value){try{localStorage.setItem(key,value)}catch(e){}tell()}
function tell(){window.dispatchEvent(new Event(KEY))}
document.addEventListener("input",function(e){if(e.target.matches&&e.target.matches("#stg [data-voice-size]"))save(KEY,e.target.value)});
document.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;
if(t.closest("#tnSet"))tell();
else if(t.closest("#stg [data-voice-usual]"))save(KEY,"");
else if(t.closest("#stg [data-voice-home]"))save("tower.voice.place","")});
window.addEventListener(KEY,mark);window.addEventListener("storage",function(e){if(e.key===KEY)mark()})})()</script>'''
