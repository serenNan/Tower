"""Tower 外面悬浮的那颗语音小球：一张只有小球的透明网页，装在 Mac 版 Tower 的置顶小窗里，脚本就是各页面用的那一份。
网页大小不变，外壳平时只露出球那一小块，这里告诉它框开没开、多大；拖动、记位置、要不要显示都归外壳（DesktopVoiceBall.swift）。"""
from html import escape

from tower_app.features.web.core import mirror_ui_appearance as appearance, mirror_ui_themes as themes
from tower_app.features.web.core.ui_theme import TOKENS
from .mirror_voice_mini import BUILD, URL

FOLD_MS = 360      # 框缩回球里要 .32 秒，缩完再让外壳收小

JS = r'''
const tellShell=body=>window.webkit?.messageHandlers?.towerBall?.postMessage(body);
window.__tnMe='float_'+Math.random().toString(36).slice(2,12);      // 服务端看这个开头认得它就在电脑上
window.__tnFloat={at:[.5,.5],nativeNotes:true,move(at){this.at=at;dispatchEvent(new Event('resize'));this.report?.()},leave(){dispatchEvent(new Event('blur'))},beat(level){window.__tnBeat?.(level)}};      // leave：菜单开着时点了别的软件，小窗自己收不到；nativeNotes：桌面悬浮球的小音符由原生点击穿透层渲染
window.__tnOpenLater=url=>{tellShell({op:'open',path:url});return true};      // 这里不翻页，交给 Tower 主窗口
window.__tnVoiceMenu=()=>[{text:'放回原处',run:()=>window.__tnFloat.reset()},{text:'隐藏悬浮小球',run:()=>tellShell({op:'hide'})}];      // 小球的右键菜单里加这两项
function watchBall(){
 const host=document.querySelector('tower-voice'),root=host.shadowRoot,orb=root.getElementById('orb');let closing=0,last='';
 const tell=box=>{const now=JSON.stringify([box,orb.offsetWidth,typing(),picking()]);if(now===last)return;last=now;tellShell({op:'box',ball:orb.offsetWidth,typing:typing(),menu:picking(),...(box&&{box})})};
 const typing=()=>!host.querySelector('form').hidden;      // 有字等他改的时候，小窗才收键盘
 const picking=()=>root.getElementById('menu')?.hidden===false;
 let held=null,settle=0,anchor='';
 const compact=()=>{closing=0;held=null;tell()};
 window.__tnFloat.reset=()=>{clearTimeout(closing);clearTimeout(settle);compact();tellShell({op:'reset'})};
 const bounds=items=>[Math.min(...items.map(one=>one.left)),Math.min(...items.map(one=>one.top)),Math.max(...items.map(one=>one.right)),Math.max(...items.map(one=>one.bottom))];
 const send=([left,top,right,bottom])=>{held={left,top,right,bottom};tell([left,top,right-left,bottom-top])};
 const report=()=>{
  const open=['bubble','menu'].map(id=>root.getElementById(id)).filter(one=>one&&!one.hidden).map(one=>one.getBoundingClientRect()).filter(one=>one.width);
  if(!open.length){clearTimeout(settle);closing||=setTimeout(compact,FOLD);return}      // 缩完那一下大小又变一次，别重新数
  clearTimeout(closing);closing=0;
  const ball=orb.getBoundingClientRect(),spot=[ball.left,ball.top,ball.width].join();
  const target=bounds(open),cover=held&&anchor===spot&&!picking()&&!matchMedia('(prefers-reduced-motion: reduce)').matches?bounds([...open,held]):target;
  anchor=spot;clearTimeout(settle);send(cover);
  if(cover.some((edge,index)=>edge!==target[index]))settle=setTimeout(()=>send(target),FOLD);
 };
 window.__tnFloat.report=report;      // 球换了地方，框跟着挪，大小没变也要说一声
 const sizes=new ResizeObserver(report);for(const id of ['orb','bubble','menu']){const one=root.getElementById(id);if(one)sizes.observe(one)}
 const hides=new MutationObserver(report);for(const one of [root,host])hides.observe(one,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden']});
 root.addEventListener('pointerdown',event=>{if(orb.contains(event.target))event.stopPropagation()},true);      // 拖动归外壳；网页那套会把各页面共用的位置改掉
 tellShell({op:'ready',ball:orb.offsetWidth});
}
window.__tnFloat.build="BUILD";
'''.replace('FOLD', str(FOLD_MS)).replace('BUILD', BUILD)


def page(tok):
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>语音小球 · Tower</title>'
            + appearance.HEAD + themes.HEAD + '<style>' + TOKENS + 'html,html body{background:none!important;margin:0;overflow:hidden}</style></head>'
            + f'<body data-csrf="{escape(tok, quote=True)}"><script>{JS}</script>'
            + f'<script src="{URL}" onload="watchBall()" onerror="setTimeout(()=>location.reload(),10000)"></script></body></html>')
