"""背景透明度：设置面板里的一条滑块，所有带背景图的皮肤共用；default 没有背景图时置灰。
全局约定（各皮肤照此消费）：
- 滑块 0–100 存 localStorage「tn-bg-alpha」，首屏前把 --tn-bg-wash（0–1，默认 0.5 = 各皮肤原样）写到 <html>。
- 皮肤里每个半透明层的不透明度 = clamp(0, 原值 × FACTOR, 1)，FACTOR = .35 + 1.3 × wash（0 → .35，0.5 → 1，1 → 1.65）。
- 拖到最右一档额外写 html[data-bg-off]：皮肤改纯色 --bg 底，不再引用背景图（省内存）。
- 各皮肤自己保证 FACTOR=.35 时正文 ≥7、次级/三级 ≥4.5（天空最花处实测），做不到就给该层加下限。
只改变量；仅观察 html 明暗属性来同步滑块状态，不加滤镜、动画或轮询。"""

KEY = 'tn-bg-alpha'
MIN, MAX, STEP, DEFAULT, OFF = 0, 100, 5, 45, 100  # wash = min(1, 滑块/90)；45 → 0.5 原样；100 → 关闭背景
VAR = '--tn-bg-wash'
FACTOR = 'calc(.35 + 1.3 * var(--tn-bg-wash, .5))'  # 皮肤里乘到各层不透明度上

PANEL = ('<label class="stg-bga" for="tnBgAlpha"><span>背景透明度<em>当前主题无背景</em></span>'
         f'<input type="range" id="tnBgAlpha" data-bg-alpha min="{MIN}" max="{MAX}" step="{STEP}" value="{DEFAULT}">'
         '<small><span>通透</span><span>关闭背景</span></small></label>')

PANEL_CSS = '''.stg-bga{display:grid;grid-template-columns:auto 1fr;align-items:center;gap:4px 12px;margin:0 0 16px;color:var(--mute);font-size:13px}
.stg-bga em{display:none;margin-left:6px;font-style:normal;font-size:11px;color:var(--faint)}
.stg-bga input{width:100%;margin:0;accent-color:var(--acc)}
.stg-bga small{grid-column:2;display:flex;justify-content:space-between;font-size:11px;color:var(--faint)}
html:is(:not([data-theme-bg]),[data-theme-bg=""],[data-theme-bg="dark"][data-theme="light"],[data-theme-bg="light"][data-theme="dark"]) .stg-bga em{display:inline}
html:is(:not([data-theme-bg]),[data-theme-bg=""],[data-theme-bg="dark"][data-theme="light"],[data-theme-bg="light"][data-theme="dark"]) .stg-bga :is(input,small){opacity:.45}'''

# 首屏前应用 + 面板交互（document 委托，换页不丢）；所有 localStorage 读写都包 try/catch。
JS = r'''(function(){
var key='%s',min=%d,max=%d,def=%d,off=%d,root=document.documentElement,value;
function clamp(v){v=Math.round(+v);return isNaN(v)?def:Math.min(max,Math.max(min,v))}
function read(){var v=null;try{v=localStorage.getItem(key)}catch(e){}return v===null?def:clamp(v)}
function apply(s){root.style.setProperty('%s',Math.min(1,s/90).toFixed(3));if(s>=off)root.dataset.bgOff='1';else delete root.dataset.bgOff}
value=read();apply(value);
if(window.tnBgAlpha)return;
function hasBg(){var bg=root.dataset.themeBg||'';return bg==='both'||(bg==='dark'&&root.dataset.theme==='dark')||(bg==='light'&&root.dataset.theme==='light')}
function mark(){document.querySelectorAll('[data-bg-alpha]').forEach(function(i){i.value=value;i.disabled=!hasBg()})}
window.tnBgAlpha={apply:apply,read:read,mark:mark};
new MutationObserver(mark).observe(root,{attributes:true,attributeFilter:['data-theme','data-theme-bg']});
document.addEventListener('input',function(e){if(!e.target.matches||!e.target.matches('[data-bg-alpha]'))return;var s=clamp(e.target.value);value=s;apply(s);try{localStorage.setItem(key,s)}catch(err){}});
document.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('#tnSet'))mark()});
document.addEventListener('DOMContentLoaded',mark,{once:true});
window.addEventListener('storage',function(e){if(e.key===key||e.key===null){value=read();apply(value);mark()}});
})()''' % (KEY, MIN, MAX, DEFAULT, OFF, VAR)
HEAD = '<script id="mirror-bg-alpha">' + JS + '</script>'
