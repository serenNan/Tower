"""话没说完就等：停在半截、或识别那一下又开口的，先不发，接上了拼成一句再发；等不到下文就照发，一个字不丢。"""

JS = r'''
const MORE_MS=2500,MOST_MS=8000,PEEK_MS=500,PEEK_LONG=2000,PEEK_SOON=800;
let part='',patience=0,partTimer=0,partSince=0,backlog=[];      // part：已经听清、等下文的那半句；backlog：前一段还没认完，后面几段也说完了
const whole=text=>!part?text:part+(/\p{P}$/u.test(part)?'':'，')+text;
function dropPart(){clearTimeout(partTimer);partTimer=0;part='';backlog=[]}
function waitMore(text,ms){part=text;patience=ms;partSince=Date.now();if(!listenNext())rearm()}
// 后一段已经录好了就接着认；返回有没有
function listenNext(){const one=backlog.shift();if(one)transcribe(...one);return !!one}
// 从现在起再等一会儿，一直有响动也不能没完没了；正说着就不计时，等这段说完
function rearm(){
 turn='';upload=null;caption(part+'…');clearTimeout(partTimer);partTimer=0;paint();
 if(cutter.talking&&!murmur)peek();
 else partTimer=setTimeout(async()=>{
  partTimer=0;if(!part||turn)return;const quiet=await onlyNoise();if(!part||turn||partTimer)return;
  if(quiet)ask(unfinished(),true);else peek(2000);      // 有人话、没听成都隔两秒再看，别空转
 },Math.max(0,Math.min(patience,partSince+MOST_MS-Date.now())));
}
// 手上的话还没发，又有响动：攒够两秒听一耳朵，太短了刚开口的字听不出来。是人话就等他说完；不是就当没这回事，接着计时，不然说完了的话会被屋里的响声一直扣着；没听成过会儿再听
const loudStill=()=>Date.now()-wrapped<3000;      // 刚在响声里替他收的尾：多半还是那点响声，早点听，别又多等两三秒
function peek(wait=loudStill()?200:PEEK_MS){
 clearTimeout(partTimer);const mine=partTimer=setTimeout(async()=>{
  const short=cutter.long<(loudStill()?PEEK_SOON:PEEK_LONG),words=part&&!turn&&cutter.talking?short?null:await anyWords(cutter.held):false;
  if(partTimer!==mine)return;partTimer=0;if(!part||turn)return;
  if(!cutter.talking||words===false){murmur=cutter.talking;rearm()}else if(words===null)peek(short?undefined:2000);
 },wait);
}
const unfinished=()=>part+(patience?'…':'');      // 带「…」的不直接派，交给前台看着办
// 不听了，手上还有半句：切走、失焦、连不上都不丢；静音、别处接走、前台关了才作废。
// 安静等下文的照发；后半句正说着、正在认的不发，意思可能正好相反，留给用户补全
function owed(){
 if(!part&&!gap||muted||elsewhere||channel!=='web'||!state?.running)return null;
 if(gap)return cutter.talking||!gap.idle||lineup.length>1?{draft:gap.text}:{said:gap.text+'…'};
 return turn||cutter.talking||backlog.length?{draft:part}:{said:unfinished()};
}
// 说到一半换了页：没认完的录音留给同一标签页的下一页接着听，压成 16k；取出就删，隔久了不算，太长存不下就请他再说一遍（只带前半截意思可能正好相反）。
// 正念着、正在分辨是不是它自己声音的不带：到了下一页就分不清了
const HALF_S=40,HALF_MS=15000;
let half=JSON.parse(passed('half')),doing=null,tornBy=0;      // doing：正在认的那一段；tornBy：到这时候为止开口的，前半截没带过来
const owing=()=>!!half&&Date.now()-half.at<HALF_MS;
function saveHalf(){
 if(waitingForWake())return;
 const rows=[turn==='recognizing'&&doing,...backlog.map(([clip])=>clip.raw),cutter.talking&&cutter.held].filter(Boolean);
 if(!rows.length||leaving||packing||speaking()||cutting||!own||!listening())return;
 const step=sound.sampleRate/16000,size=Math.ceil(rows.reduce((sum,row)=>sum+row.length,0)/step),kept={at:Date.now(),part,called:!!(cutter.talking?called:turn==='recognizing'&&known),free:freeUntil};
 if(size>HALF_S*16000){pass('half',JSON.stringify({...kept,part:'',over:true}));return}
 const all=new Int16Array(size);let at=0;
 for(const row of rows)for(let i=0;i<Math.floor(row.length/step);i++){
  const from=Math.floor(i*step),to=Math.max(from+1,Math.floor((i+1)*step));let sum=0;for(let k=from;k<to;k++)sum+=row[k];
  all[at++]=Math.max(-1,Math.min(1,sum/(to-from)))*32767;
 }
 pass('half',JSON.stringify({...kept,audio:base64(new Uint8Array(all.buffer,0,at*2))}));
}
// 真能听了：先补上一页没听完的，再补换页那一会儿 App 替着攒的
function replay(){
 if(!half&&!late||Date.now()<restUntil&&!owing()||phase()!=='listening')return;
 const one=!waitingForWake()&&owing()?half:null,since=one?.over?'':late,open=freeUntil;half=null;late='';
 if(one?.over){tornBy=Date.now()+800;toast('刚才那段太长，换页没带过来，请再说一遍')}
 else if(one){
  restUntil=0;freeUntil=one.called?Infinity:Math.max(freeUntil,one.free);      // 上一页已经叫过的，只有这一句不用再叫
  if(one.part){const box=byId('words');if(box.value===one.part)box.value=guess='';part=one.part;patience=MORE_MS;partSince=Date.now()}
  const from=pcm(one.audio),step=16000/sound.sampleRate,all=new Float32Array(Math.floor(from.length/step)).map((_,i)=>from[Math.floor(i*step)]);
  for(let at=0;ear&&at+FRAME<=all.length;at+=FRAME)heard(all.subarray(at,at+FRAME));
  freeUntil=Math.max(open,one.free);
 }
 if(since)eachFrame(since,heard,()=>ear);
 if(part&&!turn&&!cutter.talking&&!partTimer)rearm();
}
function keepDraft(text){const box=byId('words');if(!box.value||box.value===guess)box.value=guess=text}
// 后半句没认出来：残句意思可能是反的，不替用户发，放进输入框
function halfLost(){
 keepDraft(part);dropPart();finish('后半句没听清，补全后按回车，或者重说一遍');
}
'''
