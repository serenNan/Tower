"""想得久了先应一声：过五秒还没答，说一句在干嘛；连不上就照实说连不上。一次提问只说一句，不猜题难不难。
这一声不算回答：不进记录、换页不续念，念着时答案到了等它说完再念答案。"""

JS = r'''
const SLOW_MS=5000;
let askedAt=0,hint='',hinted=0,hintAt=0,overHint=false;            // hint：应的那句；hinted：给哪一问应过了；overHint：正说着的这句，是在应声的时候开口的
const hinting=()=>!!hint&&saying===hint&&speaking();
// 听到的是不是自己刚说的那句漏进了麦克风：在那句里找最像的一段，听岔一半以内都算；两三个字的要全对上，不然「等下」也会被当成它自己的
function fromHint(text){
 const own=letters(text),near=letters(hint);if(!hint||own.length<2||/[不别没]/.test(own))return false;
 let row=Array(near.length+1).fill(0);
 [...own].forEach((char,at)=>{const next=[at+1];for(let i=0;i<near.length;i++)next.push(Math.min(row[i]+(char!==near[i]),row[i+1]+1,next[i]+1));row=next});
 return Math.min(...row)<=(own.length<4?0:own.length>>1);
}
function sayWait(step,lost){
 if(hinted===question||Date.now()-askedAt<SLOW_MS||turn!=='thinking'||!auto.checked||outputMuted||waitingForWake()||silent||shut||yielding()||elsewhere||speaking()||cutter.talking||cutting||overtaken||lineup.length)return;
 hinted=question;hintAt=Date.now();hint=lost?'连不上电脑了，我再试试。':step&&!/[：:]/.test(step)?`稍等，我${step.replace(/[「」]/g,'')}。`:'稍等，我还在想。';
 play(hint,[]);
}
let restarted='';
function sayRestart(id){
 if(!id||id===restarted||!auto.checked||outputMuted||waitingForWake()||silent||shut||yielding()||elsewhere)return;
 restarted=id;if(turn==='thinking')hinted=question;
 if(speaking()||cutter.talking||cutting||overtaken||lineup.length)return;
 hintAt=Date.now();hint='Tower 正在重启，稍等一下。';play(hint,[]);
}
'''
