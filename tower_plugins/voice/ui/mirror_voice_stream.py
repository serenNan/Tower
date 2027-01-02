"""长回答先念第一句：自己练的声音要整段合成完才交，长的分几截要，前一截念着时把后一截备好接上。
对外还是一整段：总长、念到第几秒都按整段算，打断、接着念、认自己的声音都照旧。"""

JS = r'''
const HEAD=8,PART=20,MAX=32,WHOLE=24,LATE_MS=12000;      // 头一截至少几个字，后面每截约 20 字按句号切、超 32 字遇逗号也切；不到 WHOLE 个字的不分；念完了最多再等下一截多久
// 优先在句末标点分，超过 MAX 字时遇逗号顿号也分，引号里的不分；最后剩几个字的并进前一截
function pieces(text){
 if(text.length<WHOLE||!OURS.includes(voice.value)||state?.windows!=='ready')return [text];
 const got=[];let from=0,quoted=0;
 for(let i=0;i<text.length;i++){
  if(/[「『“《（(]/.test(text[i]))quoted++;else if(/[」』”》）)]/.test(text[i]))quoted=Math.max(0,quoted-1);
  if(quoted)continue;
  const end=/[。！？!?；]/.test(text[i])&&!/[。！？!?；」』”）)]/.test(text[i+1]||'');
  const mid=!end&&got.length&&i+1-from>=MAX&&/[，,、：:]/.test(text[i])&&!/[，,、：:」』”）)]/.test(text[i+1]||'')&&!(/[,:：]/.test(text[i])&&/\d/.test(text[i-1]||'')&&/\d/.test(text[i+1]||''));
  if(!end&&!mid)continue;
  if(mid||i+1-from>=(got.length?PART:HEAD)){got.push(text.slice(from,i+1));from=i+1}
 }
 const rest=text.slice(from);
 if(rest.length>=HEAD)got.push(rest);else if(rest&&got.length)got[got.length-1]+=rest;
 return got.length?got:[text];
}
// 头一截之后的：一截一截要，手上总备着下一截。take 给下一截的声音，要不来返回空；真放出来了才 step，没放的不能算念过
function following(all,ask){
 const control=new AbortController();let at=0,next=null;
 const one=async text=>{
  for(let i=0;i<2&&!control.signal.aborted;i++)try{
   const res=await ask(text,control.signal);if(res.status===409){if(!control.signal.aborted)yieldEar();return null}
   if(res.ok){if(res.headers?.get('X-Voice-Stand-In'))standIn();return await res.blob()}
  }catch{}
  return null;
 };
 const ready=()=>{next=at+1<all.length?one(all[at+1]):null};ready();
 const size=n=>all.slice(0,n).join('').length;
 return {
  get left(){return at+1<all.length},
  get chars(){return all[at].length},
  total:known=>known*size(all.length)/size(at+1),                 // 还没合成的按已经合成的语速估
  async take(){
   let timer=0;const blob=await Promise.race([next,new Promise(ok=>timer=setTimeout(ok,LATE_MS))]);clearTimeout(timer);
   if(control.signal.aborted)return null;if(!blob){control.abort();toast('后面的没念出来，请看文字')}return blob||null;
  },
  step(){at++;ready()},
  stop(){control.abort()}};
}
'''
