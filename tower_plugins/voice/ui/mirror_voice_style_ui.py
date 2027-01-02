"""语音设置里的「风格」：每个声音一份文档，看全文、直接改、恢复原样；没存的留在页面里，换着看也不丢。"""
from html import escape

from tower_plugins.voice.talk.cast import CAST, LIMIT

ROW = ('<div class="row"><span>风格</span><button id="style" aria-expanded="false" aria-controls="styles">查看和修改</button>'
       '<small>每个声音一份文档，写着它是谁、怎么说话</small></div>')


def sheet(back, close):
    names = ''.join(f'<button data-voice="{voice}" aria-pressed="false">{escape(head["name"])}</button>' for voice, head in CAST.items())
    return (f'<div class="sheet" id="styles" role="group" aria-label="声音的风格" hidden><div class="top"><button class="ico" id="styleBack" aria-label="回到语音设置">{back}</button>'
            f'<b>声音的风格</b><button class="ico" id="shutStyle" aria-label="关闭风格">{close}</button></div>'
            f'<div class="channels" id="styleNames" role="group" aria-label="看谁的风格">{names}</div>'
            '<textarea id="styleText" aria-label="风格文档" spellcheck="false" disabled></textarea>'
            '<div class="acts"><button class="primary" id="styleSave" disabled>保存</button><button id="styleDrop" hidden>放弃改动</button><button id="stylePlain" hidden>恢复原样</button></div>'
            '<small id="styleNote" role="status"></small></div>')


JS = f'const STYLE_LIMIT={LIMIT};'+r'''
let styles={},styling='',storing=false;const drafts={};
const styleBox=byId('styleText'),edited=who=>who in drafts&&drafts[who].trim()!==styles[who]?.text;
function markStyle(){                     // 只管按钮和说明，不动框里的字，免得打字时光标乱跳
 const one=styles[styling],words=styleBox.value.trim(),long=[...words].length,changed=!!one&&edited(styling);
 styleBox.disabled=!one;byId('styleSave').disabled=!changed||storing||long>STYLE_LIMIT;
 byId('styleDrop').disabled=byId('stylePlain').disabled=storing;byId('styleDrop').hidden=!changed;byId('stylePlain').hidden=!one||words===one.plain;
 byId('styleNote').textContent=!one?'':long>STYLE_LIMIT?`${long} 字，最多 ${STYLE_LIMIT} 字`:changed?'还没保存':one.text?'只管怎么说话，办事的规矩不变':'还没写，现在照平常口气说话';
 for(const chip of byId('styleNames').querySelectorAll('button')){const who=chip.dataset.voice;chip.setAttribute('aria-pressed',String(who===styling));chip.classList.toggle('edited',edited(who))}
}
function showStyle(who){styling=who;styleBox.value=drafts[who]??styles[who]?.text??'';styleBox.placeholder=styles[who]?'可以写：你是谁、什么性子、怎么说话，再举一两句例子':'正在读取…';markStyle()}
byId('style').onclick=async()=>{
 showSheet('style');showStyle(voice.value);
 try{const got=await request('/voice/style');styles=Object.fromEntries(got.styles.map(one=>[one.voice,one]));showStyle(styling)}
 catch(error){toast(error.message);if(!styles[styling])styleBox.placeholder='没读到，返回后再点一次'}
};
byId('styleNames').onclick=event=>{const chip=event.target.closest('button');if(chip)showStyle(chip.dataset.voice)};
styleBox.oninput=()=>{drafts[styling]=styleBox.value;markStyle()};
byId('styleDrop').onclick=()=>{delete drafts[styling];showStyle(styling)};
byId('stylePlain').onclick=()=>{drafts[styling]=styles[styling].plain;showStyle(styling)};
byId('styleSave').onclick=async()=>{
 if(byId('styleSave').disabled)return;
 const who=styling,text=drafts[who];storing=true;markStyle();
 try{
  styles[who].text=(await request('/voice/style',{voice:who,text})).text;
  if(drafts[who]===text)delete drafts[who];          // 存的这一会儿又改了，就接着算没存
  toast(styles[who].name+'的风格存好了，'+(who===voice.value?'下一句就照这个说':'用到它时照这个说'));
 }catch(error){toast(error.message)}finally{storing=false;markStyle()}
};
byId('styleBack').onclick=()=>showSheet('gear');byId('shutStyle').onclick=()=>showSheet('');
'''
