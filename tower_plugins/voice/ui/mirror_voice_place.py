"""语音小球放哪：用户能拖，松手就待在那儿，这台设备每一页都一样；没拖过的按各页默认的位置（见 mirror_voice_mini.py 的 seat、dock）。
记在 localStorage 的 tower.voice.place：[x, y]，球心离左边、上边占整个窗口的几成（0 到 1），窗口变大变小也跟着；空的就是没拖过。
悬浮在 Tower 外面的那颗由外壳告诉它在哪（mirror_voice_float.py），不看也不改这份。"""

JS = r'''
const bead=byId('bead');
let grab=null,dragged=false,press=null,shoved='';      // grab：哪根手指按着、按下时在哪、离球心多远
const within=(value,low,high)=>Math.round(Math.min(Math.max(value,low),Math.max(low,high)));
function placed(){if(window.__tnFloat)return window.__tnFloat.at;try{const at=JSON.parse(recall('place'));return at.length===2&&at.every(Number.isFinite)?at:null}catch{return null}}
// 掉登录提醒在顶上（宽到 560，中线偏右 32，见 wb_login/banner.py）：球碰得到它时，它退到球下面；值没变就不碰根样式，免得拖动时每帧重算整页
function shove(low){const next=low+'px';if(shoved===next)return;shoved=next;document.documentElement.style.setProperty('--orb-low',next)}
// 电脑：球心横着在 x、顶边在 top；under 是球已经排在提醒下面，提醒不用再让
function pin(x,top,under){
 shove(!under&&top<104&&Math.abs(x-innerWidth/2-32)<280+SIZE/2?top+SIZE+9:0);
 aim(x,top);
}
// 框从球那里长出来，球在下半屏就往上长；手机上还要看哪边有地方，见 raise
function aim(x,top){
 host.style.setProperty('--mid',x+'px');host.style.setProperty('--t',top+'px');
 if(!host.style.getPropertyValue||host.style.getPropertyValue('--lift')!=='0px')host.style.setProperty('--lift','0px');
 const up=top+SIZE/2>innerHeight/2;if(host.hasAttribute('up')!==up)host.toggleAttribute('up',up);
}
function put([x,y]){
 if(innerWidth<900)return move(innerWidth*(1-x)-SIZE/2,innerHeight*(1-y)-SIZE/2);
 const rootStyle=document.documentElement.style;if(!rootStyle.getPropertyValue||rootStyle.getPropertyValue('--orb-cut'))rootStyle.removeProperty('--orb-cut');
 const pad=Math.max(8,Math.ceil((SIZE-44)*.42)+8);
 pin(within(x*innerWidth,SIZE/2+17,innerWidth-SIZE/2-17),within(y*innerHeight-SIZE/2,pad,innerHeight-SIZE-pad));
}
// 摊成框的时候，框边上那圈皮（bead）当球用：一样能拖、能点、能右键
for(const skin of [orb,bead])skin.addEventListener('pointerdown',event=>{
 if(event.button||event.ctrlKey||!event.isPrimary)return;press=[event.clientX,event.clientY];dragged=false;if(skin===bead&&(window.__tnFloat||event.pointerType==='touch'))return;      // 按着 Control 点是右键菜单；悬浮窗的拖动归外壳；手指在框上划是收起
 const at=center();grab={box:skin===bead,id:event.pointerId,x:event.clientX,y:event.clientY,left:event.clientX-at.x,top:event.clientY-at.y};skin.setPointerCapture(event.pointerId);
});
// 拿起来：框先缩回球后面、跟到手底下。收起来的框接不住手指，换球来接
function lift(){dragged=true;grab.floor=byId('floor').getBoundingClientRect();still();orb.setPointerCapture(grab.id);if(waiting||byId('words').value)return;if(grab.box)grab.left=grab.top=0;bubble.hidden=true}
for(const skin of [orb,bead])skin.addEventListener('pointermove',event=>{
 if(event.pointerId!==grab?.id)return;if(!event.buttons)return drop(event);      // 弹了菜单这类收不到松手：键已经抬起就停下
 if(!dragged&&Math.hypot(event.clientX-grab.x,event.clientY-grab.y)<7)return;      // 手抖一下还是点
 if(!dragged)lift();
 put([(event.clientX-grab.left)/innerWidth,(event.clientY-grab.top)/innerHeight]);
});
function drop(event){
 if(event.pointerId!==grab?.id||event.type==='lostpointercapture'&&orb.hasPointerCapture(grab.id))return;grab=null;if(!dragged)return;
 glide(true);const at=center();remember('place','');lay();const home=center();      // 放回默认位置边上：当没拖过，又跟着各页走
 if(Math.hypot(at.x-home.x,at.y-home.y)>=24)remember('place',JSON.stringify([at.x/innerWidth,at.y/innerHeight].map(part=>+part.toFixed(4))));
 dock();
}
for(const name of ['pointerup','pointercancel','lostpointercapture'])for(const skin of [orb,bead])skin.addEventListener(name,drop);
document.addEventListener('dragstart',event=>{if(grab)event.preventDefault()},true);      // 球一走开，浏览器会以为在拖它底下的图片、链接，把拖动抢走
for(const skin of [orb,bead])skin.addEventListener('click',event=>{const from=press;press=null;if(event.detail&&(dragged||event.ctrlKey||skin===bead&&from&&Math.hypot(event.clientX-from[0],event.clientY-from[1])>=7)){dragged=false;event.stopImmediatePropagation()}},true);      // 松手不能当成点了一下；detail 是 0 的是键盘
'''
