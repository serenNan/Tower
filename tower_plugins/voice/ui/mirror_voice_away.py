"""手机锁屏、切到别的 App：网页会被系统挂起，把手上的对话打包交给 Tower App 接着办，回来再接上。只有新版 App 会来要，别处不受影响。"""

# 网页和 App 里那份都要用：话说到一半、正在认、刚问出去还没回执，等落定了再换手
SETTLE_JS = r'''
async function settled(ms,going){
 for(const end=Date.now()+ms;(cutter.talking||turn==='recognizing'||turn==='thinking'&&!kept)&&going()&&Date.now()<end;)await new Promise(ok=>setTimeout(ok,50));
}
'''

JS = SETTLE_JS+r'''
let packs=0;
// 有得交才交：正在听、在想、在念，而且轮到这个窗口
const worthy=()=>NATIVE&&own&&auto.checked&&!leaving&&!muted&&!denied&&!shut&&!lost&&channel==='web'&&!!state?.running&&!!(ear||turn||speaking()||cutting);
const stored=store=>Object.fromEntries(Object.keys(store).filter(key=>key.startsWith('tower.voice.')).map(key=>[key,store.getItem(key)]));
function pack(){
 if(!packing&&worthy()){const mine=++packs;headers['X-Voice-Locked']='1';packing=(async()=>{      // 从这一刻起就算锁着屏，说「确认」不算数
  await settled(25000,()=>mine===packs);if(mine!==packs)return null;            // 刚走又回来了，不用交
  leave();return JSON.stringify({token,page:me,path:location.pathname,kept:stored(localStorage),passes:stored(sessionStorage)});
 })()}
 return packing;
}
// 要进后台了：由 App 接手的不用在这里收尾
const handedOver=()=>!!(window.__tnResign&&pack());
// given：真有东西还回来。页面这期间刷新过、已经在用了，也再接一次
function takeBack(given){if(!packing){if(given){joined=false;refresh()}return}packing=null;packs++;delete headers['X-Voice-Locked'];lastTalk=Number(recall('talk'))||Date.now();leaving?revive():arrive()}
// 平时没报真状态（见 tone）：交接时补一次，灵动岛一出来就写对
window.__tnPocket=async()=>{NATIVE.postMessage({op:'phase',phase:seen(),talk:wantsTalk(),muted}).catch(()=>{});return pack()};window.__tnUnpack=takeBack;
// 灵动岛、锁屏卡上按了静音或结束，App 那份还没接手：由网页照办。on 不给就是来回切
window.__tnPress=(ends,on=ends||!muted)=>{if(ends)cancelQuestion();setMuted(on)};
document.addEventListener('visibilitychange',()=>{const was=packing;if(!document.hidden&&was)setTimeout(()=>{if(!document.hidden&&packing===was)takeBack()},12000)});      // App 一直没来还：自己接着用
'''
