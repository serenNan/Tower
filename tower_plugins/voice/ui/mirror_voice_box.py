"""说话时，框从小球边上长出来，说完缩回去；球一直在原处，压着框沿一点。颜色取自 mirror_voice_look.py 的总表，这里只管摊成框以后怎么摆。
#bead 是框的皮，铺在字底下：从球后面那么大长到整个框。电脑上球在上半屏往下长，下半屏（up）往上长，手机上哪边宽往哪边长；离窗口边近时框往里让。电脑、手机是同一套。
布局一步到位，长大、缩小、字变多只缩放那一整块画好的皮（交给显卡，不重排、不重画，才不卡帧）；没字可看时一点不画。
JS 管两件事：点框去对应的会话（开口、停下只认点球）、皮怎么长怎么缩。位置、拖和右键见 mirror_voice_place.py、mirror_voice_menu.py。"""
from .mirror_voice_glide import FAR
from .mirror_voice_look import FIELD, LIT, LOOKS, REST, SHIFT, mix, when

LONG = '.32s'
TURN_SLOWER = 3.5      # 框大，照球那么快转就成了走马灯
OPEN, SKIN = '#bubble:not([hidden])', '#bubble:not([hidden]) #bead'
REACH = .74            # 框从球顶往下多远开始，按球多大算：球露在外面大半，压着框沿一点。mirror_voice_mini.py 的 raise 也用
# 字底下那层软边：框一直在动，用 filter 模糊每一帧都要重算。本体挪到框外（框最宽 420），框里只留它的影子
AWAY = '480px'


def veil(edge, soft, color):
    return f'inset:{edge} calc({edge} + {AWAY}) {edge} calc({edge} - {AWAY});box-shadow:{AWAY} 0 {soft} {color}'



def on(look, part):
    return ':is('+when(look['on'], '').replace(' ', '')+') '+part


def spread(look):
    """这种样子摊成框：光晕还在，颜色在框边上，字底下那层托着字。"""
    dim = look['tint'] < 1
    return [on(look, SKIN)+('{box-shadow:0 10px 32px #0003}' if dim else f'{{box-shadow:0 4px 26px {mix("var(--tone-c)", "#0000", 38)},0 10px 34px #0002}}')]


def sway(look):
    """这种样子的框怎么动：听你说话时字底下那层跟着声音让一让，色边就涨一涨；在回答时颜色缓缓流动。框和字都不晃。"""
    if look['motion'] == 'follow':
        return [on(look, '#bubble #bead')+'{scale:none;animation:none}', on(look, SKIN)+f' i{{scale:calc(1 - var(--loud,0)*.03) calc(1 - var(--loud,0)*.12);opacity:calc(1 - var(--loud,0)*.4);transition:scale .12s linear,opacity .12s linear}}']      # 收起那 0.32s 内也锁住框皮，不随音量或漂浮跳动
    if look['motion'] == 'breathe':
        return [on(look, '#bubble #bead')+'{animation:none}', on(look, '#bubble #bead')+':before{animation:none}']      # 只有球动：框也跟着动，开销翻倍
    if look['motion'] == 'turn':
        return [on(look, '#bubble #bead')+'{animation:none}', on(look, SKIN)+f':before{{animation-duration:{look["seconds"]*TURN_SLOWER:g}s}}']
    return []


# --from 是框的左边，按框自己的宽度算；--dot 是球在框里离左边多远；--gap 是框离球顶多远，--head 是球那一侧给字留的空（球胀到最大也压不到字）
# --lift 是手机上给输入框、键盘让出来的：往上长时框底边比球底边至少高多少，往下长时离屏幕底边至少多远；--roof 是键盘弹着时屏幕顶上看不见的那截
CSS = '\n'.join((
    f'#bubble{{position:fixed;z-index:60;--gap:calc(var(--orb)*{REACH});--rise:max(var(--gap),var(--lift,0px));--head:calc(var(--orb)*.37 + 6px);--side:34px;--from:clamp(12px,var(--mid) - 50%,100vw - 100% - 12px);--dot:calc(var(--mid) - var(--orb)/2 - var(--from));top:calc(var(--t) + var(--gap));left:0;translate:var(--from) 0;'
    'box-sizing:border-box;width:max-content;min-width:240px;max-width:min(420px,100vw - 24px);max-height:calc(100% - var(--t) - var(--gap) - max(env(safe-area-inset-bottom) + 12px,var(--lift,0px)));'
    'display:flex;flex-direction:column;justify-content:center;gap:6px;padding:var(--head) var(--side) 16px;border-radius:24px;touch-action:none}',
    ':host([up]) #bubble{top:auto;bottom:calc(100% - var(--t) - var(--orb) + var(--rise));padding:16px var(--side) var(--head);max-height:calc(var(--t) + var(--orb) - var(--rise) - max(env(safe-area-inset-top),var(--roof,0px)) - 12px)}',
    '#bubble[hidden]{pointer-events:none}', '#bubble:has(#confirm:not([hidden])),[data-typing="1"] #bubble{width:420px}', '#bubble:has(#confirm:not([hidden])) #mine{flex-shrink:99}',      # 放不下时先缩他自己那句，按钮不能出框
    OPEN+'~#orb{z-index:61}',
    ':is(#mine,#answer,#step,#tell,#draft,#notice){align-self:center}', ':is(#mine,#step,#tell,#draft,#notice,#why){text-align:center}',
    # 皮：颜色那层始终是正方形，转起来不露角；i 是字底下那层
    '#bead{transform-origin:0 0;position:absolute;z-index:-1;top:0;left:0;width:100%;height:100%;border-radius:24px;container-type:size;overflow:hidden;user-select:none;-webkit-user-select:none}',
    f'#bead:before{{inset:auto;left:calc(50% - 50cqmax);top:calc(50% - 50cqmax);width:100cqmax;height:100cqmax;scale:1.42;background:{FIELD}}}',
    '#bead:after{display:none}',
    f'#bead i{{display:block;position:absolute;border-radius:20px;transform-origin:calc(50% + {AWAY}) 50%;{veil("9px", "12px", mix("var(--card)", "#0000", 90))}}}',
    *(rule for look in LOOKS.values() for rule in spread(look)),
    '@media(prefers-reduced-motion:no-preference){',
    f'#orb{{transition:z-index 0s {LONG}}}', OPEN+'~#orb{transition:none}',      # 框缩回来时球还在它前面
    f'#bubble{{transition:display {LONG} allow-discrete}}', '#bubble>*{opacity:var(--box-entry,1);transition:opacity .18s .12s}', '#bubble[hidden]>*{opacity:0;transition:opacity .1s}',
    f'#bubble #bead{{opacity:1;transition:{SHIFT}}}', SKIN+'{transform:none}',
    *(rule for look in LOOKS.values() for rule in sway(look)),
    '@starting-style{#bubble{--box-entry:0}}',
    '}', ''))

JS = r'''
bead.onclick=()=>{if(jumpTo&&!covered&&!waiting&&!byId('words').value)openJump(jumpTo)};      // 等你确认、改字、框里正写着你说的话时，点到空白不算
// 点在字上也一样；刚用鼠标选了字的不算
bubble.addEventListener('click',event=>{if(!event.target.closest('#bead,#confirm,button,form')&&!String(getSelection()||''))bead.onclick()});
// 皮只挪、只缩放。from、to 是它眼下、最后盖在哪；正长到一半又变就从半路接着
const LONG=320,skinRun=()=>bead.getAnimations().find(one=>one.id==='skin'&&one.playState==='running');
const parts=()=>[...bubble.children].flatMap(one=>one.assignedElements?.()||[one]);      // 改字的输入框是从外面嵌进来的
const shed=()=>{for(const part of parts())for(const one of part.getAnimations())if(one.id==='skin')one.cancel()};
function morph(from,ease,to){
 shed();
 bead.animate([{transform:from},{transform:to||'none'}],{id:'skin',duration:LONG,easing:ease,fill:to?'forwards':'none'});
}
// 缩在球后面：比球小一圈，角不露出来
function tuck(){
 const box=bubble.getBoundingClientRect(),ball=orb.getBoundingClientRect(),small=ball.width*.6,to=(ball.width-small)/2;
 return `translate(${ball.left+to-box.left}px,${ball.top+to-box.top}px) scale(${small/box.width},${small/box.height})`;
}
function unfold(){
 if(!bead.animate)return;if(calm?.matches||!bubble.offsetWidth)return shed();      // 收回那一下停在小的那头，不动的时候也得撤掉
 const mid=skinRun()&&getComputedStyle(bead).transform;bubble.hidden?morph(mid||'none','FAR',tuck()):morph(mid||tuck(),GLIDE);
}
// 框开着时字变多了：从刚才那么大慢慢起步接着长；字一下就排好了，框还没长到的地方先不露
function stretch([was,high]){
 if(!was||!wide||bubble.hidden||was===wide&&high===tall)return;
 const run=skinRun(),{a,d,e,f}=new DOMMatrix(run?getComputedStyle(bead).transform:'none'),x=center().x,at=w=>Math.max(12,Math.min(x-w/2,innerWidth-w-12));
 const left=at(was)-at(wide)+e,top=(host.hasAttribute('up')?tall-high:0)+f,wider=a*was/wide,taller=d*high/tall,ease=run?GLIDE:'FAR';      // 正长着又来字，别停下来重新起步
 morph(`translate(${left}px,${top}px) scale(${wider},${taller})`,ease);
 const box=bubble.getBoundingClientRect();
 for(const part of parts()){
  const one=part.getBoundingClientRect(),x=one.left-box.left,y=one.top-box.top;if(part===bead||!one.width)continue;
  const cut=[top-y,x+one.width-left-wider*wide,y+one.height-top-taller*tall,left-x].map(px=>Math.max(0,px+10));      // 离框边留 10，别压在色边上
  if(cut.some(Boolean))part.animate([{clipPath:`inset(${cut.map(px=>px+'px').join(' ')})`},{clipPath:'inset(0px)'}],{id:'skin',duration:LONG,easing:ease});
 }
}
'''.replace('FAR', FAR)
