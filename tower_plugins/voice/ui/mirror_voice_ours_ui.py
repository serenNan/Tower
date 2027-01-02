"""自己练的几个声音，由 Windows 念：那边装好要半分钟上下，得提前叫起来；没起来的那几句由晓伊顶着，说清楚在等什么、什么时候好了。"""
import json

from tower_plugins.voice.talk.voice_windows import VOICES

JS = 'const OURS='+json.dumps(VOICES)+r''';
// 语音开着、又归这个窗口管，就先叫起来，别等要念了才装；只是翻翻页面不去占那边的内存。刚选中的、刚点了开始的（now）马上叫：前台也要二十秒才醒，两边一起来
let woken='',stood=0,due='',since=0;      // due：告诉过用户在等它、好了要说一声的那个
const voiceName=()=>voice.selectedOptions?.[0]?.text||'这个声音';
function wakeVoice(now){
 const want=auto.checked&&(now||own&&state?.running&&channel==='web')&&OURS.includes(voice.value)?voice.value:'';
 if(want&&want!==woken)prepare({typed:true,voice:want});woken=want;
 if(now){due='';if(want&&state?.windows!=='ready')tellWait(want,'正在 Windows 上启动，约半分钟')}
}
function tellWait(want,why){due=want;since=Date.now();toast(voiceName()+why+'，先由晓伊念')}
function standIn(){                       // 十分钟提一次
 if(Date.now()-stood<6e5)return;stood=Date.now();
 if(state?.windows==='ready')toast('这句'+voiceName()+'没赶上，先由晓伊念');else tellWait(voice.value,state?.windows==='loading'?'还在启动':'这会儿念不了');
}
// 每次查到新状态都看一眼；刚叫的那几秒还没连上，不算连不上
function voiceDue(){
 if(!due||due!==voice.value)return;
 if(state.windows==='ready'){due='';toast(voiceName()+'好了，下一句就是它')}
 else if(state.windows==='off'&&Date.now()-since>1e4){due='';toast('连不上 Windows，'+voiceName()+'先由晓伊顶着')}
}
'''
