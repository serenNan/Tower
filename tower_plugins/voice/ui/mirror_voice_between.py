"""在想、正准备念的空当里用户又开口：照样听。听出是人话就换成这句，杂音、附和、没叫它的不碍着等回答。
手机 App 这时已经开着通话那条通道的麦克风，声音接过来就行。"""

JS = r'''
const HALF_LOOK_MS=200;
let lineup=[],overtaken=null,asideCall=null,gap=null;            // gap：空当里说的半句，idle 是安静等着下文、没在认后半句；lineup：空当里说完、还没听写的几句；overtaken：要念时用户正说着，先让他说完，不是人话再接着念 text
const between=()=>(!!overtaken||!!gap||turn==='thinking'||!!loading&&!player)&&!cutting&&listening();
function overtake(frame){
 const before=cutter.talking,{level,done}=cutter.feed(frame);
 if(cutter.talking)wave(cutter.loud(level));else if(before)calmDown();      // 真开口了球才跟着动，一下响声不动
 if(cutter.talking&&!before){overHint=hinting();spoke++;called=free()?'free':''}
 if(done)aside(clipOf(done),called,overHint);else if(before&&!cutter.talking)readOn();
 if(seen()!==painted)paint();
}
// 插进来的话停在半截（gap）：等一会儿下文，接着说了就拼成一句。他正说着就等他说完；老有响声、又听不出话的不一直等
async function restOfIt(one){
 const from=Date.now();let look=0;
 while(lineup[0]===one&&lineup.length<2){
  const now=Date.now(),over=now-gap.at>=MOST_MS;
  if(!cutter.talking){if(over||now-from>=MORE_MS)return}
  else if(over&&now>=look){look=now+2000;if(await anyWords(cutter.held)===false)return}
  await new Promise(ok=>setTimeout(ok,HALF_LOOK_MS));
 }
}
// 一句一句听；几句连着说的合成一句再问
async function aside(clip,how,over){
 lineup.push([clip,how,over]);if(lineup.length>1)return;
 const mine=question,said=[];let one,half=false,slip=false;
 while(one=lineup[0]){
  let data=null;try{data=await recognize(one[0](),asideCall=new AbortController(),one[1])}catch{if(lineup[0]===one&&mine===question){slip=half;toast('刚才那句没听清，再说一遍')}}
  if(lineup[0]!==one)return;                                     // 这中间静音了、锁了屏，或者点了停：作废
  if(mine!==question){lineup=[];gap=null;return}                         // 在别处又问了
  resumeIfCalled(data);
  if(data?.hailed){openFor(FREE_MS);called='free';lineup.forEach(next=>next[1]='free')}      // 只叫了一声：排着的、正说着的、接着说的都不用再叫
  if(data?.text&&one[2]&&fromHint(data.text))data.quiet=true;      // 收进来的是自己刚说的「稍等」
  if(data?.text&&!data.quiet&&!data.unsure&&!data.elsewhere&&!nodding(data.text)){said.push(data.text);half=!!data.more&&!waiting;slip=false}
  else if(half&&data?.unsure&&data.text){said.push(data.text);slip=true}
  request('/voice/note',{what:'aside',why:!data?'没听成':data.hailed?'只叫了名字':data.elsewhere?'归别处听':data.quiet||!data.text?'没有话':data.unsure?'没把握':nodding(data.text)?'附和':'换成这句',at:0}).catch(()=>{});
  gap=half?{text:said.join('，'),at:gap?.at||Date.now()}:null;
  if(half&&!slip&&lineup.length<2){gap.idle=true;await restOfIt(one);if(gap)gap.idle=false;if(lineup[0]!==one)return;if(mine!==question){lineup=[];gap=null;return}}
  lineup.shift();
 }
 gap=null;
 if(slip){keepDraft(said.join('，'));toast('后半句没听清，补全后按回车，或者重说一遍');readOn()}      // 只有前半截，意思可能正好相反：不替他发
 else if(said.length)ask(said.join('，')+(half?'…':''),true,awaited);else readOn();
}
// 不是人话：刚才让出来的那段接着念
function readOn(){if(!overtaken||lineup.length||cutter.talking)return;const {text,last}=overtaken;overtaken=null;if(text)play(text,null,false,last);else paint()}
// 正要开口，用户也在说：听一耳朵，是人话就先不念，让他说完
async function letHim(text,ids,ticket,last){
 if(!lineup.length){
  if(!cutter.talking)return false;
  const words=await glimpse(wav(cutter.held,sound.sampleRate)).catch(()=>null);
  if(ticket!==playId||!words||letters(words).length<2||nodding(words)||strict()&&summon(words)===null)return false;
 }
 playId++;loading=null;saying='';holding=null;overtaken={text:ids?'':text,at:Date.now(),last};readOn();return true;      // 领来的结果由领的人还回去，下回再念
}
// 周围一直有声音，等不到他停：到点当作说完；正等半句的下文就由那边看着，不在这里切断
function hurry(){if(!overtaken||gap||Date.now()-overtaken.at<8000)return;if(cutter.talking)aside(clipOf(cutter.end()),called);else readOn()}
function dropBetween(){lineup=[];gap=null;overtaken=null;asideCall?.abort();asideCall=null}
// 手机：通话通道的麦克风开着，还没开始念，声音先接过来
function borrowEar(){if(NATIVE&&!ear&&!player&&between())window.__tnEar=data=>eachFrame(data,heard,()=>!ear&&between())}
'''
