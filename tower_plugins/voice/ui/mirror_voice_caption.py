"""说话时把听到的字先显示出来。手机在本机边说边听写（一次约 0.1 秒），电脑上问 Windows（一次约 0.3 秒）；只能在 Mac 上听的等一句说完再显示，免得一直占着识别。"""

JS = r'''
const STILL_MS=1200,TAIL_MS=900;
let live='',murmur=false,writing=false,writeAt=0,utter=0,wrote={};   // live：正显示着、还没定稿的字；murmur：一直有响声，但不是人话；utter：换一句就加一，晚回来的不算
function caption(text){if(!text){utter++;wordless=0}if(text!==live){live=text;showLive(text)}}
let wordless=0,tailAt=0;      // wordless：最后一小段连着几次没字；tailAt：几时再听一次
// 周围有响声时等不到安静，从头听一遍又要隔好一会儿才轮到，看不出他早停了：中间只听最后不到一秒，连着两次没字就是说完了
async function listenTail(){
 if(!wrote.text||wrote.utter!==utter||cutter.long<TAIL_MS*2||Date.now()<tailAt||!wordless&&Date.now()-wrote.at<600||cutter.hush>=150)return;      // 字刚变过就是还在说；真安静下来了让正式那次先听
 const mine=utter;writing=true;
 try{const text=await glimpse(wav(cutter.tail(TAIL_MS),sound.sampleRate));if(text===null||mine!==utter||turn||!cutter.talking)return;wordless=text?0:wordless+1;if(wordless>1)wrapWord(wrote.text)}
 catch{}finally{writing=false;tailAt=Date.now()+(onPhone()?wordless?350:300:600)}
}
// 说着的这句先听听看，只为显示：不记、不改字。电脑上 Windows 正忙、没装好都返回空，下回再问
const canGlimpse=()=>onPhone()||!NATIVE&&state?.hear==='windows';
async function glimpse(blob){
 if(onPhone())return writeOnPhone(blob);
 const res=await fetch('/voice/transcribe',{method:'POST',headers:{...headers,'Content-Type':blob.type,'X-Voice-Live':'1'},body:blob});if(!res.ok)throw Error('没听成');
 return (await res.json()).text??null;
}
async function writeAlong(){
 if(writing||pens.size||turn||!cutter.talking||!canGlimpse())return;      // 有别的在听写就让开
 if(!waitingForWake()&&(Date.now()<writeAt||wordless))return listenTail();      // 刚听到没字：先接着听最后这点，别又从头听一遍
 if(Date.now()<writeAt)return;
 const said=cutter.sofar;if(!said)return;
 const mine=utter,began=Date.now();let rest=500;writing=true;
 try{
  const text=await glimpse(wav(said,sound.sampleRate));if(text===null){rest=1500;return}if(mine!==utter)return;
  if(waitingForWake()){
   // 只在手机上判断叫名是否已说完，不显示或保存旁人的话，也不凭半句唤醒。
   if(!onPhone()||turn||!cutter.talking)return;
   if(summon(text)===null){wrote={};if(cutter.long>3000)cutter.trim();return}
   if(wrote.utter!==mine||wrote.text!==text)wrote={utter:mine,text,at:began};
   else if(began-wrote.at>=STILL_MS)wrapWord(text);
   return;
  }
  if(part)called||='free';else if(onPhone()&&!called&&summonHalf(text)!==null){cutter.trust();answerCall()}                 // 一听到「小克」就响，不等他说完
  const how=called||summon(text)!==null&&'named';      // 电脑上半句可能听错：先显示，算不算叫到了由说完那次定
  if(how&&text&&!(cutting&&echoed(text)))caption(whole(addressed(text,how)));
  if(mine===utter&&text)murmur=false;
  if(mine===utter&&!turn&&cutter.talking){if(wrote.utter!==mine||wrote.text!==text)wrote={utter:mine,text,at:began};else if(began-wrote.at>=STILL_MS)wrapWord(text)}
 }
 catch{rest=5000}                              // 听写坏了由正式那次处理，这里歇一会儿
 finally{writing=false;writeAt=Date.now()+Math.max(rest,(Date.now()-began)*(onPhone()||!called?4:2))}      // 每次都从头听，话越长越慢：少听几次，别挤着正式那次
}
// 这点声音里有没有人话，没听成返回空。手机上只问手机，没有手机听写的才问电脑：只听，不记、不改字
async function anyWords(clip){
 const blob=wav(clip,sound.sampleRate);let timer;
 try{
  if(onPhone())return !!await writeOnPhone(blob);
  const asked=fetch('/voice/transcribe',{method:'POST',headers:{...headers,'Content-Type':blob.type,'X-Voice-Peek':'1'},body:blob}).then(res=>res.json()).then(data=>data.words??null);
  return await Promise.race([asked,new Promise(ok=>timer=setTimeout(()=>ok(null),5000))]);
 }catch{return null}finally{clearTimeout(timer)}
}
const wrapNote=why=>request('/voice/note',{what:'wrap',why,at:cutter.long/1000}).catch(()=>{});
// 声音一下轻了很多：可能说完了只剩屋里的响声，也可能是拿远了、说轻了。听一耳朵再定，没听成过两秒再听
let lulling=false,lullAt=0;
async function askLull(){
 const nth=cutter.lull,mine=cutter;if(!nth||lulling||Date.now()<lullAt)return;
 lulling=true;const words=await anyWords(cutter.tail(1100));lulling=false;
 if(words===null)lullAt=Date.now()+2000;else if(mine.settle(nth,!words))wrapNote('轻下来的没字');
}
// 一直有响声时，要插话、要把半句发出去之前再听一耳朵：用户可能刚开口
async function onlyNoise(){
 if(!cutter.talking)return true;if(!murmur)return false;
 const mine=utter,words=await anyWords(cutter.held);if(words)murmur=false;if(words!==false)return false;
 return murmur&&mine===utter;
}
// 周围太吵，等不到安静：字早就不变了，当作说完；一个字都没有就是杂音，先前误听出来的字撤掉，只留最近一秒，用户可能刚开口；手上有半句在等下文的，接着计时，到点照发
let wrapped=0;      // 上回这样收尾是几时：响声没停，收完马上又像有人开口
function wrapWord(text){
 const why=wordless>1?'后面没字了':'字不变了';wrote={};wordless=0;if(!text&&!cutting){murmur=true;cutter.trim();if(part)partTimer||rearm();else if(live)caption('');return}
 if(text){wrapNote(why);wrapped=Date.now()}
 const clip=cutter.end();dropEarly();
 if(text)transcribe(clipOf(clip));else goOn();
}
'''
