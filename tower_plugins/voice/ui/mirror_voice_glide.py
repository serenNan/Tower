"""语音球换页、换地方、换大小、换样子时怎么接上：始终是同一颗球，滑过去，不是一下子没了又冒出来。
HEAD 每页开头都有：两页的球同名，跨页由浏览器补间；新页面的小球脚本要等一会儿才到，头一帧先放一颗一样的顶着。
JS 给语音页和各页的小球用：同一页里布局一步到位，再从刚才的样子滑过来；换状态时胀着的、转着的接着变。平时什么都不跑。"""
import json

from .mirror_voice_look import BALL, HALO, LOOKS, TONES
from .mirror_voice_size import DEFAULT, HIGH, LOW

# 跨页那一趟路远，要慢慢起步，和 Mac 外壳里 VoiceBallFlight 的一样；同一页里挪一小段用 EASE
FLY, FAR, EASE = '.45s', 'cubic-bezier(.4,0,.2,1)', 'cubic-bezier(.32,.72,0,1)'

# 影子树里的球要在页面这边起名才算数。Mac 版 Tower 有悬浮的那颗时，页面里的不参加
CSS = f'''@media(prefers-reduced-motion:no-preference){{.voice #orb,tower-ball,tower-voice::part(orb){{view-transition-name:var(--orb-name,tower-orb)}}}}

.voice #orb{{visibility:var(--orb-veil,visible)}}
::view-transition-group(tower-orb){{animation-duration:var(--orb-fly,.15s);animation-timing-function:{FAR}}}::view-transition-old(tower-orb),::view-transition-new(tower-orb){{animation-duration:var(--orb-fly,.15s)}}'''

STAND = (f'<style>:host{{all:initial;position:fixed;z-index:37}}@media(min-width:900px){{:host{{z-index:61}}}}main,button{{display:grid;place-items:center;width:100%;height:100%}}'
         f'button{{padding:0;border:0;border-radius:50%;background:none;cursor:pointer;-webkit-tap-highlight-color:transparent;--halo:0 4px 14px {HALO}}}{BALL}.ball{{width:var(--full,100%);height:var(--full,100%)}}</style>'
         '<main><button aria-label="语音助手"><span class="ball"></span></button></main>')

HEAD = '<style>'+CSS+'</style><script>'+r'''(function(){if(top!==self||window.__tnBall)return;
var root=document.documentElement,V='tower.voice.',mine=location.pathname==='/voice';
function local(key){try{return localStorage.getItem(V+key)}catch(e){return null}}
// Mac 版 Tower 有悬浮的那颗：页面里的不顶、不飞。在语音页上外壳会把这一格清掉，所以上一页走时再带一句 away
var away=false;function floats(){return local('out')==='1'}function out(){return away||floats()}
// 上一页走时留的：球是什么样子、是不是语音页的大球
function take(){var left=null;try{left=JSON.parse(sessionStorage.getItem(V+'ball'));sessionStorage.removeItem(V+'ball')}catch(e){}return left&&Date.now()-left.at<15000?left:null}
function name(){out()?root.style.setProperty('--orb-name','none'):root.style.removeProperty('--orb-name')}
function kind(){var parts=location.pathname.split('/');return parts[1]+(parts[2]?'/':'')}      // 会话页都算一种，球在差不多的地方
var last=take();away=!!(last&&last.away);var kept=last&&!away&&{phase:last.phase,big:last.big};window.__tnBall={phase:last&&last.phase,kind:kind,away:away};name();
// Mac 版 Tower：大球和悬浮小球之间由外壳补间，飞着时页面里这颗先藏着。外壳没来揭开也自己露出来
var bared;function veil(on){clearTimeout(bared);window.__tnBall.veiled=on;on?root.style.setProperty('--orb-veil','hidden'):root.style.removeProperty('--orb-veil');if(on)bared=setTimeout(veil,2500,false)}
window.__tnBall.veil=veil;addEventListener('pageshow',function(event){if(event.persisted)veil(false)});
if(mine)try{var flight=sessionStorage.getItem(V+'fly')||(out()&&local('fly'));if(flight&&Math.abs(Date.now()-flight)<5000){sessionStorage.removeItem(V+'fly');localStorage.removeItem(V+'fly');veil(true)}}catch(e){}
// 刚到、正飞着：颜色直接到位，苹果内核里边飞边渐变会多出一颗。飞着的那颗不能撤，撤了就断在半路：要换真的，等落了地
var waits=[];window.__tnBall.land=function(then){window.__tnBall.flying?waits.push(then):then()};
function hold(on){window.__tnBall.flying=on;on?root.style.setProperty('--orb-shift','0s'):['--orb-shift','--orb-fly'].forEach(function(one){root.style.removeProperty(one)});if(!on)waits.splice(0).forEach(function(then){then()})}
if(last){hold(true);addEventListener('load',function(){if(!('onpagereveal' in window))hold(false)})}
// 顶着的那颗：上次在这种页面上停在哪、多大，还放哪
var spot;try{spot=JSON.parse(local('spots'))[kind()]}catch(e){}if(!spot||spot[0]!==innerWidth||spot[1]!==innerHeight||spot[2]!==(local('place')||''))spot=null;
function put(phase,size,where){
 var ball=document.createElement('tower-ball'),inside=ball.attachShadow({mode:'open'});inside.innerHTML=STAND;inside.querySelector('main').dataset.phase=phase;
 ball.style.cssText='width:'+size+'px;height:'+size+'px;'+where;root.append(ball);return ball}
function at(x,y,size){return 'left:'+(x-size/2)+'px;top:'+(y-size/2)+'px'}
addEventListener('pageswap',function(){away=mine&&away;name()});
addEventListener('pagereveal',function(event){
 var left=last||take(),turn=event.viewTransition;last=null;if(left){away=window.__tnBall.away=!!left.away;name()}if(kept)kept.big=mine;if(!turn)return hold(false);
 hold(true);if(left&&!left.big===mine)root.style.setProperty('--orb-fly','FLY');turn.finished.then(function(){hold(false)});
 // 电脑忙时浏览器不等大球就先画了：先顶一颗，落了地换成真的
 if(left&&mine&&spot&&!out()&&!document.getElementById('orb')){var big=put(left.phase,spot[5],at(spot[3],spot[4],spot[5]));veil(true);
  window.__tnBall.land(function(){function swap(){big.remove();veil(false)}document.getElementById('orb')?swap():addEventListener('DOMContentLoaded',swap)})}
});
// 球的脚本还没到就又换页（宽屏打开功能页会先转一道）：把上一页的样子接着往下传，脚本到了的由它自己记
addEventListener('pagehide',function(){var left=mine&&away||floats()?{away:true}:kept;if(left)try{left.at=Date.now();sessionStorage.setItem(V+'ball',JSON.stringify(left))}catch(e){}});
if(!last||/^\/voice(\/|$)/.test(location.pathname)||out())return;
var wide=innerWidth,size=Math.round(+local('size')),x,y;if(!(size>=LOW&&size<=HIGH))size=USUAL;
if(spot){x=spot[3];y=spot[4]}else try{var home=JSON.parse(local('place'));x=home[0]*wide;y=home[1]*innerHeight}catch(e){}
var ball=put(last.phase,size,x>=0&&y>=0?at(x,y,size):wide<900?'right:18px;bottom:calc(env(safe-area-inset-bottom) + 134px)':'left:calc(50% - '+size/2+'px);top:'+Math.max(5,24-size/2)+'px');
// 脚本还没到就点了：马上取，取到就当点了球
ball.onclick=function(){window.__tnTap=1;if(window.__tnVoice)window.__tnVoice()};
window.__tnBall.stand=ball;
addEventListener('DOMContentLoaded',function(){if(!window.__tnVoice)ball.remove()});      // 这一页不装小球
})()'''.replace('STAND', json.dumps(STAND, ensure_ascii=False).replace('</', '<\\/')).replace('FLY', FLY).replace('LOW', str(LOW)).replace('HIGH', str(HIGH)).replace('USUAL', str(DEFAULT))+'</script>'

JS = f'const GLIDE="{EASE}",TONES={json.dumps(TONES)},LOOK_OF={json.dumps({state: name for name, look in LOOKS.items() for state in look["on"]})};'+r'''
const calm=window.matchMedia?.('(prefers-reduced-motion:reduce)');
for(const name of TONES)try{CSS.registerProperty({name,syntax:'<color>',inherits:true,initialValue:'#0000'})}catch{}      // 认得是颜色才会渐变
const worn=window.__tnBall?.phase;if(worn)main.dataset.phase=worn;      // 查到状态之前先照上一页的样子，别先灰一下
window.addEventListener('pagehide',()=>{if(MINI?!out():!window.__tnBall?.away)pass('ball',JSON.stringify({phase:main.dataset.phase,big:!MINI,at:Date.now()}))});
let resting=null,screenful='';      // resting：上次停在哪、多大（中心 x、y，宽）
// 球已经摆到新地方：从刚才看到的样子滑过来，滑到一半又变就从半路接着。now：直接到位（正拖滑条这类）；改了窗口大小也直接到位
function glide(now,box){
 if(!orb.animate)return;const {left,top,width,height}=orb.getBoundingClientRect(),full=innerWidth+'x'+innerHeight;if(!width){resting=null;return}
 const mid=new DOMMatrix(getComputedStyle(orb).transform),was=resting,[x,y,wide]=resting=[left+width/2-mid.e,top+height/2-mid.f,orb.offsetWidth],same=screenful===full;screenful=full;
 if(!MINI&&!was)keepSpot();      // 语音页刚打开时大球在哪
 if(!was||now||!same||calm?.matches||window.__tnBall?.flying||window.__tnBall?.veiled)return;      // 正跨页飞着：终点由浏览器跟着改，再滑就成了两颗
 const far=Math.hypot(was[0]-x,was[1]-y);if(far<1.5&&Math.abs(was[2]-wide)<9)return;
 const dx=was[0]+mid.e-x,dy=was[1]+mid.f-y;still();
 slide(orb,`translate(${dx}px,${dy}px) scale(${was[2]*mid.a/wide})`);if(box&&!box.hidden)slide(box,`translate(${dx}px,${dy}px)`);
}
// 记下球停在哪：下回换到这种页面，脚本还没到就先放一颗在那儿。变了才写
let spots='';
function keepSpot(){
 const kind=window.__tnBall?.kind(),now=resting&&JSON.stringify([innerWidth,innerHeight,recall('place')||'',...resting.map(Math.round)]);if(kind===undefined||!now||window.__tnFloat||spots===kind+now)return;spots=kind+now;
 let all={};try{all=JSON.parse(recall('spots'))||{}}catch{}all[kind]=JSON.parse(now);remember('spots',JSON.stringify(all));
}
const slide=(one,from)=>one.animate([{transform:from},{transform:'none'}],{id:'glide',duration:280,easing:GLIDE});
function still(){for(const one of [orb,byId('bubble')])for(const run of one?.getAnimations?.()||[])if(run.id==='glide')run.cancel()}
// 头一次露面、前面没有球接着：淡入
function appear(){if(!worn&&!window.__tnBall?.veiled&&orb.animate&&!calm?.matches)orb.animate([{opacity:0,transform:'scale(.6)'},{}],{duration:240,easing:GLIDE})}
// 换样子：正胀着的、转到一半的，从那儿接着变；颜色由样式渐变
function dress(now){
 const was=main.dataset.phase,held=was&&LOOK_OF[was]!==LOOK_OF[now]&&!calm?.matches?[byId('ball'),MINI&&!byId('bubble').hidden&&byId('bead')].filter(one=>one?.animate).map(one=>[one,getComputedStyle(one).transform,getComputedStyle(one,':before').transform]):[];
 main.dataset.phase=now;main.dataset.resting=now==='standby'&&waitingForWake()?'1':'';
 for(const [one,...from] of held)from.forEach((at,layer)=>{if(at&&!new DOMMatrix(at).isIdentity)one.animate([{transform:at},{}],{duration:240,easing:'ease-out',...(layer&&{pseudoElement:':before'})})});
}
'''
