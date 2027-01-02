"""插嘴打断：念回答时也在听，先听写出来是用户在说话才停。手机 App 用本机听写；电脑上问 Windows，只能在 Mac 上听的太慢，照旧点圆球停。
手机上用电脑听写的没这么快，先停再听，听错了从停的地方接着念。"""

JS = r'''
let route='';                            // App 上回说的声音出口，变了才记
let cutin=false,cutting=false,plain=null,voicing=0;   // cutin：App 能边念边听；cutting：用户插嘴，念到一半停着；plain：平时断句用的那个；voicing：正等 App 开口的 playId
const canCutIn=()=>cutin&&listening();
const deskCutIn=()=>!NATIVE&&canGlimpse()&&listening();
const overhear=()=>!!player?.live&&!player.paused&&!turn&&player.misses<2&&listening();   // 正念着，也听着
// 告诉 App 要不要留着边念边听的通道：答案快来了先备好；已经在念的就算点了静音也念完
const wantsTalk=()=>!!voicing||!!player?.live||canCutIn()&&auto.checked&&!!(turn&&turn!=='recognizing'||speaking()||cutting||overtaken);
// 念和听走同一条通话通道，系统会把它自己的声音从麦克风里消掉。开不了返回 null，由网页自己放
async function phoneSound(blob,onFrame,ticket,more){
 const send=op=>NATIVE.postMessage({op}).catch(()=>{});
 const raw=async blob=>base64(new Uint8Array(await blob.arrayBuffer())),load=async audio=>{try{return await NATIVE.postMessage({op:'play',audio})}catch{return {error:'没回话'}}};
 const first=await raw(blob);if(ticket!==playId)return null;
 let got,item=null;voicing=ticket;
 try{got=await load(first)}finally{if(voicing===ticket)voicing=0}
 if(got.error)return null;
 if(got.how&&got.how!==route){route=got.how;jot('sound',got.how)}
 let since=Date.now(),heard=0,fed=0,past=0,gap=false,due=null;const gone=()=>heard+(item.paused?0:(Date.now()-since)/1000);      // past：前几截一共多长；gap：正等下一截；due：等着他让念的下一截
 item={live:true,misses:0,paused:false,over:false,src:'',onended:null,      // over：已经念完，用户正好接着话，等他说完再收
  get duration(){const known=past+(gap?0:got.length);return more?more.total(known):known},
  get currentTime(){return item.over?item.duration:past+(gap?0:Math.min(got.length,gone()))},
  get overdue(){return item.over?Date.now()-fed>2000:!item.paused&&!gap&&gone()>got.length+3},      // 早该念完了，App 却没说；或者念完后声音也断了
  hold(){heard=gap?0:Math.min(got.length,gone());item.paused=true;if(!item.over&&!gap)send('hold')},
  go(){if(item.over)return item.end();since=Date.now();item.paused=false;if(!gap)send('go');else if(due==='没有了')item.end();else if(due)start(due)},
  end(){item.dead=item.paused=true;more?.stop();window.__tnEar=window.__tnSaid=null;item.onended?.()},
  pause(){item.dead=item.paused=true;more?.stop();window.__tnEar=window.__tnSaid=null;send('hush')}};
 async function start(blob){
  due=null;const audio=await raw(blob);if(item.dead)return;
  const one=await load(audio);if(item.dead){if(!one.error&&!player?.live&&!voicing)send('hush');return}
  if(one.error)return item.end();
  more.step();got=one;gap=false;heard=0;since=Date.now();if(item.paused)send('hold');
 }
 async function next(){
  past+=got.length;gap=true;const blob=await more.take();if(item.dead)return;
  if(!blob&&!item.paused)return item.end();
  if(item.paused)due=blob||'没有了';else start(blob);
 }
 window.__tnEar=data=>{fed=Date.now();eachFrame(data,onFrame,()=>window.__tnEar)};
 // 念完了，或被来电掐断：新版 App 会带上 cut，旧版没带的看到没到这一截末尾；掐断了不接着放下一截。快念完时用户已经开口的，先不换耳朵，不然他前半句就丢了
 window.__tnSaid=cut=>{if(gap&&!cut)return;if(!cut&&more?.left&&gone()>got.length-1.5)next();else saidAll(item)};
 return item;
}
// late：过了几秒才来问的
function saidAll(item,late=0){
 const said=player===item&&!item.over&&item.duration-item.currentTime<1&&(cutting||overhear()&&cutter.held);if(!said)return item.end();
 if(byName()&&!mediaGuarding()&&ASKS.test(saying.slice(-40))){called||='free';openFor(FOLLOW_ASK_MS)}      // 它刚问完，这就是在答，不用叫
 item.over=true;if(!cutting){cutFrom=item.duration+late-said.length/sound.sampleRate;cutter.trust();giveWay('念完时用户在说')}
}
// 电脑上：网页自己放，麦克风一直开着，系统把它自己的声音消掉。放不出来就抛错，由调用方换别的念法
async function deskSound(blob,more,live=true){      // live 为 false：只管念，不边念边听
 let audio=new Audio(URL.createObjectURL(blob)),held=false,dead=false,past=0,gap=false,due=null;      // past：前几截一共多长；gap：正等下一截；due：等着他让念的下一截
 const long=()=>audio.duration>0&&audio.duration<Infinity?audio.duration:(more?more.chars:saying.length)/4.5;      // 有的声音不带总长：按每秒四五个字估
 const item={live,misses:0,over:false,onended:null,
  get src(){return audio.src},
  get duration(){const known=past+(gap?0:long());return more?more.total(known):known},
  get currentTime(){return item.over?item.duration:past+(gap?0:audio.currentTime)},
  get paused(){return held||!gap&&audio.paused&&!audio.ended},      // 键盘上的暂停键停的也算
  get overdue(){return item.over&&!ear},                      // 念完了等他说完，麦克风却关了
  hold(){held=true;if(!gap)audio.pause()},
  go(){if(item.over)return item.end();held=false;if(!gap)roll();else if(due==='没有了')item.end();else if(due)start(due)},
  end(){dead=held=true;more?.stop();item.onended?.()},
  pause(){dead=held=true;more?.stop();audio.pause()}};
 const roll=()=>audio.play()?.catch(error=>{if(error?.name!=='AbortError'&&!dead)item.end()});      // 刚要响就被暂停，浏览器也报错，那不是放不出来
 function start(blob){
  due=null;URL.revokeObjectURL(audio.src);audio=new Audio(URL.createObjectURL(blob));audio.onended=done;more.step();gap=false;roll();
 }
 async function next(){
  past+=long();gap=true;const blob=await more.take();if(dead)return;
  if(!blob&&!held)return item.end();
  if(held)due=blob||'没有了';else start(blob);
 }
 // 念完时还有声音：等半秒，跟着它一起停了的是没消干净的回声，还在响才是用户在说
 const done=()=>more?.left?next():cutting||!overhear()||!cutter.held?saidAll(item):setTimeout(()=>{if(player===item&&!item.over)cutting||cutter.hush<300?saidAll(item,.5):item.end()},500);
 audio.onended=done;
 await audio.play();
 const way='电脑边念边听'+(ear?.clean?'':'没消回声');if(live&&way!==route){route=way;jot('sound',way)}
 return item;
}
// 接上刚开始念的那段：单用一个断句的，比平时要更响才算；刚开口那一下还没消干净，先不听
const louder=least=>{const gate=Math.max(least,gateLeast());if(loud)loud.gate=gate;return Object.assign(makeCutter(FRAME*1000/sound.sampleRate,gate),{rate:sound.sampleRate})};
function listenOver(){wake();plain=cutter;loud=NATIVE?null:{top:0,last:[],frames:0,looks:0,named:strict()};cutter=louder(.015);holdOff(REST_MS)}
// 电脑上念一段记一笔：念着时麦克风收到的最响（连着三小段都有的才算，敲一下不算）、触发门槛、送去听了几次。只记数，查「念着时听不到我」用
let loud=null;
function reach(level){if(!loud)return;loud.frames++;loud.last=[...loud.last.slice(-2),level];if(loud.last.length>2)loud.top=Math.max(loud.top,Math.min(...loud.last))}
function reached(){
 const one=loud;loud=null;if(!one)return;const mille=value=>Math.min(999,Math.round(value*1000));
 request('/voice/note',{what:'reach',why:`最响${mille(one.top)}门槛${mille(one.gate)}听了${Math.min(999,one.looks)}次${one.named?'要叫':''}`,at:Math.round(one.frames*FRAME/sound.sampleRate*10)/10}).catch(()=>{});
}
function endCutIn(){reached();doubts++;hunch=false;cutFrom=null;if(cutting)caption('');cutting=false;if(plain){cutter=plain;plain=null}}
function giveWay(why='听到响动'){cutting=true;heldAt=Date.now();player.hold();jot('hold',why);paint()}
// 有响动时不急着停：拿到眼下为止这一小段去听写，约 0.1 秒。没字、只是附和、是它自己的声音，都接着念，过一会儿再看
let doubts=0,doubting=false,doubtAt=0,heldAt=0,closed=null,hunch=false,cutFrom=null;      // doubts：换一段念就加一，晚回来的不算；closed：正听写着，这句说完了；hunch：上回只听出两三个字；cutFrom：插嘴从念到第几秒开始
async function doubt(clip){
 if(doubting){closed=clip||closed;return}
 const said=clip||Date.now()>=doubtAt&&cutter.sofar;if(!said)return;
 const mine=doubts,began=Date.now(),from=player.currentTime-said.length/sound.sampleRate,still=()=>mine===doubts&&!cutting&&overhear();
 const stop=(why,all)=>{closed=null;cutFrom=from;giveWay(why);if(all)transcribe(clipOf(all))};let again=null;doubting=true;
 try{
  if(loud)loud.looks++;
  const text=await glimpse(wav(said,sound.sampleRate));if(!still())return;
  if(text===null){again=clip;return}                               // 电脑那头正忙：说完的这句过一会儿再问
  const yes=echoed(text)==='yes',nod=nodding(text),size=letters(text).length;
  if(strict()&&!mirrored(text,from)){                              // 叫了才理的方式：念着时也只有「小克」能打断
   if((clip||closed?summon:summonHalf)(text)!==null){called='named';stop('叫了小克',clip||closed||!cutter.trust()&&said);answerCall();caption(addressed(text,called));return}
   hunch=false;if(!size||size>3)cutter.trim();return;
  }
  if(size&&!yes&&!nod&&!mirrored(text,from)){
   if(size<3&&!clip&&!closed&&!hunch&&(!/[停等不别算换消认暂闭]/.test(text)||picks(letters(text),from))){hunch=true;cutter.trust();return}      // 才一两个字，可能是自己的声音没听准：再听一下；常见打断词或三字以上立刻停
   stop('用户说话',clip||closed||!cutter.trust()&&said);caption(whole(text));return;
  }
  hunch=false;if(!size||size>(/没/.test(soon())?12:3))cutter.trim();      // 杂音、自己的声音别越攒越长；才听出两三个字的不剪，说不定正是用户的头几个字；正念到带「没」的地方多留一会儿，剪掉前半截就认不出是不是自己念的
  if(!text)return;
  if(yes)toast('等它念完再说一遍「确认」');
  if(!player.kept){player.kept=true;jot('kept',nod?'附和':'自己的声音')}      // 一段里只记一次
 }catch{if(!onPhone())again=clip;else if(still()&&!strict()&&(clip||closed||cutter.talking))stop('手机没听成',clip||closed)}      // 手机听写坏了：退回先停再听。电脑上不停，它自己的声音可能漏进来
 finally{doubting=false;doubtAt=Date.now()+Math.min(450,Math.max(180,(Date.now()-began)*2));const next=closed;closed=null;if(next&&still())doubt(next);else if(again)setTimeout(()=>{if(still())doubt(again)},400)}
}
// 听到的是不是它自己的声音：在那几秒（前后各放宽两秒）念的那一截里，整句连着对得上，四字以上默认最多错四成，三字以内必须全对上。
// 问「要不要发」时用户答「不发」，字都在里面却是反的意思：多出来的「不」「别」一律算用户说的
// 它问「要不要」「是不是」，用户只答「不要」「不是」：字虽然都在问话里，也是用户答的。要等它把那几个字念完了才开口的才算，不然可能正是它自己的声音
const soon=()=>{const pace=saying.length/player.duration,at=player.currentTime;return saying.slice(Math.max(0,Math.floor((at-2)*pace)),Math.ceil((at+2)*pace))};      // 前后两秒念的那一截
const asking=/([^不没]{1,2})[不没]\1/g;
function picks(own,from){
 const pace=saying.length/player.duration,read=saying.slice(0,Math.ceil((player.currentTime+1)*pace));
 return /^[不没][^不没]{1,2}$/.test(own)&&!letters(read).replace(asking,'$1').includes(own)&&[...read.matchAll(asking)].every(match=>(match.index+match[0].length)/pace<from);
}
// 「没超」听成「没抄」：六字以上、只有「没」后面那一个字不一样，其余连着一字不差，才算它自己的声音；「不」「别」不放宽，差一个字意思就反了
function misheard(own,near){
 const at=own.indexOf('没');if(own.length<6||at<2||at+1>=own.length||/[不别]/.test(own)||own.indexOf('没',at+1)>=0)return false;
 for(let i=0;i+own.length<=near.length;i++)if([...own].every((char,k)=>k===at+1||char===near[i+k]))return true;
 return false;
}
function mirrored(text,from,slack=.4){
 const pace=saying.length/player.duration,own=letters(text),near=letters(saying.slice(Math.max(0,Math.floor((from-2)*pace)),Math.ceil((player.currentTime+2)*pace)));
 if(picks(own,from))return false;
 if([...own].some((char,at)=>/[不别没]/.test(char)&&!near.includes(own.slice(at,at+2))))return misheard(own,near);
 let row=Array(near.length+1).fill(0);
 [...own].forEach((char,at)=>{const next=[at+1];for(let i=0;i<near.length;i++)next.push(Math.min(row[i]+(char!==near[i]),row[i+1]+1,next[i]+1));row=next});
 return Math.min(...row)<=(own.length>3?own.length*slack|0:0);      // 外放漏进来的回声同音字多：实测自己的声音最多错四成，用户插嘴的都在四成四以上；三字以内必须全对上
}
// 念着念着停了、接上了，记一笔好查；只记第几秒和原因，不记说了什么
function jot(what,why){request('/voice/note',{what,why,at:Math.round((player?.currentTime||0)*10)/10,...(what==='go'&&{ms:Date.now()-heldAt})}).catch(()=>{})}
window.__tnHitch=why=>jot('hitch',why);      // App 说音频设备重接过
function goOn(nodded){
 cutting=false;cutFrom=null;caption('');if(nodded)cutter=louder(.015);else if(++player.misses<2)cutter=louder(.03);   // 停错了：更响才算；再错这一段就不听了，免得念得断断续续
 player.go();jot('go',nodded?'附和':'没听清是人话');paint();
}
// 录到的是不是它自己刚念的。停得快，漏进来的只会是停下前后的几个字；比那几秒里念得出的还长，就是用户照着选项答的。
// 它刚念过「确认」时，听到的「确认」一律不算数，等念完再说才算：不能让它替用户点头
const letters=text=>text.replace(/[^\p{L}\p{N}]/gu,'');
function echoed(text){
 const own=letters(text),pace=saying.length/player.duration,at=pace*player.currentTime,from=cutFrom??player.currentTime-.7,head=cutFrom!==null&&player.duration<3?Math.min(cutFrom,.5):0,fits=cutFrom===null||own.length<=(player.currentTime-cutFrom+head)*pace+1;
 if(cutFrom!==null&&own.length>3&&fits&&mirrored(text,cutFrom,own.length>6?.4:.5))return true;
 const near=(back,on)=>letters(saying.slice(Math.max(0,at-back),at+on)),yes=/确[认定]/;
 return yes.test(own)&&yes.test(near(40,8))?'yes':own.length<=6&&fits&&near(12,5).includes(own)&&!picks(own,from);
}
'''
