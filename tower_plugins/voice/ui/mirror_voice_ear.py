"""语音页的耳朵：持续收音、按停顿断句，只把说话那一段编码成 16k WAV；不收音时立即放开麦克风。手机 App 里收音和听写由 App 做。"""

from .mirror_voice_mics import EAR_JS as MICS_JS

JS = MICS_JS+r'''
// 断句：高过底噪才算有声，连续有声才算开口，停顿够久算说完（done），太短的当噪声丢掉；
// 停到 0.4 秒先给出 maybe 好提前识别，又接着说就报 more
function makeCutter(frameMs,least=.01){       // least：再安静也要比这个响才算开口
 const frames=ms=>Math.max(1,Math.round(ms/frameMs)),levels=[],before=[];
 let gate=least,count=0,said=null,run=0,voiced=0,quiet=0,still=0,sure=false,strong=[],drop=0,lull=1,over=false;
 // still：真安静了多久；quiet：比他刚才说话轻很多（低于 drop）有多久，可能是停了只剩屋里的响声，也可能是说轻了；lull：这是第几次轻下来，回话晚了的不算
 function reset(){said=null;sure=over=false;run=voiced=quiet=still=drop=0;strong=[];before.length=0;lull++}
 function join(size,rows=said){
  const all=new Float32Array(rows.length*size);
  rows.forEach((part,index)=>all.set(part,index*size));return all;
 }
 // 触发音量只管开口：开了口再说轻点也接着听，不把句尾切掉
 // 他这几秒说话有多响：取中上的那一档，敲一下桌子不算；轻到八分之一（约 18 分贝）以下就要去听听他是不是停了
 function follow(level){
  strong.push(level);if(strong.length>frames(6000))strong.shift();
  if(strong.length>=frames(300)&&strong.length%10===0||strong.length===frames(6000)&&voiced%10===0)drop=[...strong].sort((a,b)=>a-b)[strong.length*3>>2]/8;
 }
 function floor(level){
  levels.push(level);if(levels.length>frames(3000))levels.shift();
  if(++count%10||levels.length<frames(1000))return;
  gate=Math.min(Math.max(.05,least),Math.max(least,[...levels].sort((a,b)=>a-b)[levels.length/5|0]*2));
 }
 function feed(frame){
  let sum=0;for(const value of frame)sum+=value*value;
  const level=Math.sqrt(sum/frame.length);floor(level);
  if(!said){
   before.push(frame);if(before.length>frames(500))before.shift();
   run=level>gate?run+1:0;
   if(run>=frames(60)){said=[...before];voiced=run;quiet=still=0}
   return {level};
  }
  said.push(frame);
  const low=Math.min(gate,.05)*.6,loud=level>Math.max(low,drop),more=loud&&quiet>=frames(400);
  still=level>low?0:still+1;
  if(loud){if(quiet)lull++;voiced++;quiet=0;over=false;follow(level)}else quiet++;
  const enough=sure||voiced>=frames(300);
  if(still<frames(900)&&!over&&said.length<frames(60000))return {level,more,maybe:enough&&quiet===frames(400)&&join(frame.length)};
  const done=enough&&join(frame.length);reset();
  return {level,done};
 }
 // loud：比底噪响多少，0 到 1，光球跟着胀缩用；sofar：到眼下为止说的，停下来了就不给，让正式识别先跑；end：当作说完；trust：听出字了，再短也算，已经收完了返回 false；trim：只留最近一秒；held：手上还没收的，刚停下来的也给；tail：最后这几毫秒；long：说了多少毫秒；lull：轻下来 1.2 秒了，返回第几次，不然是 0；hush：停下来多少毫秒了；settle：听过了，没字就收尾，有字就是他说轻了，从头量
 return {feed,reset,setLeast(next){least=Math.max(.005,Math.min(.4,Number(next)||.01));gate=levels.length>=frames(1000)?Math.min(Math.max(.05,least),Math.max(least,[...levels].sort((a,b)=>a-b)[levels.length/5|0]*2)):least},loud:level=>Math.max(0,Math.min(1,Math.log2(level/(said?Math.min(gate,.05):gate))/4)),end(){const all=join(said[0].length);reset();return all},trust(){return sure=!!said},trim(){said=said&&said.slice(-frames(1000))},get held(){return said&&join(said[0].length)},tail:ms=>join(said[0].length,said.slice(-frames(ms))),get long(){return said?said.length*frameMs:0},get lull(){return said&&drop&&!over&&quiet>=frames(1200)?lull:0},settle(nth,silent){if(nth!==lull||!said)return false;if(silent)over=true;else{drop=0;strong=[]}return silent},get sofar(){return said&&quiet<frames(150)?join(said[0].length):null},get talking(){return !!said&&voiced>=frames(200)},get hush(){return said?quiet*frameMs:Infinity}};
}
function wav(samples,rate){
 const step=rate/16000,size=Math.floor(samples.length/step),view=new DataView(new ArrayBuffer(44+size*2));
 const text=(at,word)=>[...word].forEach((char,index)=>view.setUint8(at+index,char.charCodeAt(0)));
 text(0,'RIFF');view.setUint32(4,36+size*2,true);text(8,'WAVEfmt ');view.setUint32(16,16,true);
 view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,16000,true);view.setUint32(28,32000,true);
 view.setUint16(32,2,true);view.setUint16(34,16,true);text(36,'data');view.setUint32(40,size*2,true);
 for(let i=0;i<size;i++){
  const from=Math.floor(i*step),to=Math.max(from+1,Math.floor((i+1)*step));let sum=0;
  for(let k=from;k<to;k++)sum+=samples[k];
  view.setInt16(44+i*2,Math.max(-1,Math.min(1,sum/(to-from)))*32767,true);
 }
 return new Blob([view.buffer],{type:'audio/wav'});
}
// 新版手机 App 自带收音和听写，不用加密地址；别处没有这个入口，照旧用浏览器的麦克风和电脑听写
const NATIVE=window.webkit?.messageHandlers?.towerVoice;
const FRAME=NATIVE?320:1024,WORKLET=`registerProcessor('ear',class extends AudioWorkletProcessor{
 constructor(){super();this.buffer=new Float32Array(${FRAME});this.at=0}
 process(inputs){
  const input=inputs[0][0];if(!input)return true;
  for(const value of input){this.buffer[this.at++]=value;if(this.at===${FRAME}){this.port.postMessage(this.buffer.slice());this.at=0}}
  return true;
 }})`;
let sound=null,ear=null,opening=false;   // sound 整页共用一个：点过一次之后重开麦克风不用再点
const canRecord=!!NATIVE||window.isSecureContext&&navigator.mediaDevices?.getUserMedia&&window.AudioWorkletNode;
function wake(){
 if(!canRecord)return;
 if(NATIVE){sound||={state:'running',sampleRate:16000};return}
 sound||=new AudioContext();sound.onstatechange=()=>paint();
 if(sound.state!=='running')sound.resume().then(()=>{if(!ear&&!opening)return sound.suspend()}).catch(()=>{});   // 没在收音就不让它空转
}
// 打开后每约 20 毫秒回调一段声音；wanted 变假（切走、静音、关前台）时当场放弃并放开麦克风
async function openEar(wanted,onFrame,onLost){
 if(ear||opening)return;
 opening=true;let stream,high;
 try{
  if(NATIVE)return await openPhone(wanted,onFrame,onLost);
  for(;;){micStale=false;high=gateHigh();stream=await openMic();if(!micStale||!wanted())break;stream.getTracks().forEach(track=>track.stop())}
  wake();
  if(!sound.earReady){
   const url=URL.createObjectURL(new Blob([WORKLET],{type:'text/javascript'}));
   try{await sound.audioWorklet.addModule(url);sound.earReady=true}finally{URL.revokeObjectURL(url)}
  }
  if(!wanted()){micSince=0;return}
  const source=sound.createMediaStreamSource(stream),node=new AudioWorkletNode(sound,'ear');
  node.port.onmessage=event=>{if(!ear)return;ear.frames++;if(event.data.some(value=>value))ear.sounds++;onFrame(event.data)};
  source.connect(node);node.connect(sound.destination);
  const kept=stream;stream=null;
  ear={mic:micName(kept),high,clean:kept.getTracks()[0].getSettings?.().echoCancellation!==false,close(){ear=null;node.port.onmessage=null;source.disconnect();node.disconnect();kept.getTracks().forEach(track=>track.stop());sound.suspend().catch(()=>{})}};
  kept.getTracks()[0].onended=()=>{closeEar();onLost()};
  guardEar(ear,kept.getTracks()[0],swapEar);micFine();setTimeout(()=>syncGate());noteMic(ear.mic).then(watchMics.seen).catch(()=>{});
 }finally{opening=false;stream?.getTracks().forEach(track=>track.stop())}
}
function closeEar(){ear?.close()}
// 换页时 App 不关麦克风，替着攒，下一页开麦时一次补上（late）。旧版 App 没有这本事（keeps），照旧关
let keeps=false,late='';
function lendEar(){if(ear&&keeps&&!packing)ear=window.__tnEar=window.__tnEarLost=null}
let dictation='',names=[];               // dictation：手机听写能不能用，ready 才用；names 是给它的会话名提示
const phoneDone=()=>NATIVE.postMessage({op:'close'}).catch(()=>{});
async function openPhone(wanted,onFrame,onLost){
 const got=await NATIVE.postMessage({op:'open'});
 if(got.error==='AbortError')await new Promise(ok=>setTimeout(ok,300));   // App 说现在不行：缓一下再试，别来回空转
 if(got.error)throw Object.assign(Error(got.error),{name:got.error});
 dictation=got.dictation;model=got.model||'';keeps=!!got.keep;late=got.late||'';
 if(!wanted()){phoneDone();return}
 wake();ear={close(){ear=null;window.__tnEar=window.__tnEarLost=null;phoneDone()}};
 window.__tnEar=data=>eachFrame(data,onFrame,()=>ear);
 window.__tnEarLost=()=>{closeEar();onLost()};      // 换耳机、来电话
}
function eachFrame(data,onFrame,open){const all=pcm(data);for(let at=0;open()&&at+FRAME<=all.length;at+=FRAME)onFrame(all.subarray(at,at+FRAME))}
function base64(bytes){let raw='';for(let at=0;at<bytes.length;at+=32768)raw+=String.fromCharCode(...bytes.subarray(at,at+32768));return btoa(raw)}
function pcm(data){
 const raw=atob(data),out=new Float32Array(raw.length>>1);
 for(let i=0;i<out.length;i++)out[i]=((raw.charCodeAt(i*2)|raw.charCodeAt(i*2+1)<<8)<<16>>16)/32768;
 return out;
}
// 手机上听写一段。系统只许同时跑两路，多了就报错，作废的也占着：等空出来再开；出错就等别的都完了再试一次，还不行才抛错，由调用方交给电脑
const pens=new Set();
async function writeOnPhone(blob,signal){
 const audio=base64(new Uint8Array(await blob.arrayBuffer()).subarray(44)),began=Date.now();let mine,timer;
 const late=new Promise(ok=>timer=setTimeout(()=>ok({error:'太久没回',late:true}),8000));
 try{
  for(let most=1;;most=0){                        // most：别人最多还占着几路，自己才开
   while(pens.size>most)if((await Promise.race([late,...pens])).late)throw slip('排队太久',began);
   if(signal?.aborted)throw Error('不要了');
   const one=mine=NATIVE.postMessage({op:'recognize',audio,names:byName()?['小克','小白',...names]:names}).catch(error=>({error:String(error)})).finally(()=>pens.delete(one));pens.add(one);
   const got=await Promise.race([late,one]);
   if(typeof got.text==='string')return got.text.trim();
   const error=slip(got.error,began,got.late);if(got.late||!most)throw error;
  }
 }finally{clearTimeout(timer);pens.delete(mine)}      // 卡死的不再占位
}
// 手机里送了识别模型的，说完的一句先用它听。model：exact 听得准不用再改字，polish 还要改错字，空的就是没有
let model='',modelSlips=0,modelRest=0,modelAt=0,modelBusy=0;      // modelBusy：手机模型手上还有几句；作废了的它也会听完；modelAt：上回听成是什么时候，迟到的也算
const ownEar=()=>model&&Date.now()>=modelRest;
const hearBy=blob=>2500+blob.size/640;      // 等多久就换别的听：话越长多等一点，每秒录音多给 50 毫秒
// 没听成、没赶上返回空；连着两句这样就歇半分钟
async function askModel(blob,signal){
 const began=Date.now(),cold=began-modelAt>=60000;let timer;      // cold：隔了一阵，要重新装，慢一回不算坏；装好了还慢的照样歇
 try{
  const late=new Promise(ok=>timer=setTimeout(()=>ok({error:'太久没回'}),hearBy(blob))),audio=base64(new Uint8Array(await blob.arrayBuffer()).subarray(44));
  modelBusy++;const got=await Promise.race([late,NATIVE.postMessage({op:'recognize',model:true,audio,names}).then(got=>{if(typeof got.text==='string'){modelAt=Date.now();if(cold)modelSlips=0}return got}).finally(()=>modelBusy--)]);
  if(got.skip)return null;                       // 太长这类它本来就听不了的，不算坏
  if(typeof got.text!=='string')throw Error(got.error);
  modelSlips=0;return got.text.trim();
 }catch(error){if(!signal.aborted){slip(error.message,began,false,'model');if(++modelSlips>1){modelSlips=0;modelRest=Date.now()+30000}}return null}
 finally{clearTimeout(timer)}
}
// 没成的原因和等了几秒记一笔，不记说了什么
function slip(why,began,late=false,what='dictate'){
 const at=Math.round((Date.now()-began)/100)/10;why=String(why).replace(/[^\p{L}\p{N}_]/gu,'').slice(0,20)||'没说原因';
 request('/voice/note',{what,why,at}).catch(()=>{});return Object.assign(Error(why),{late});
}
'''
