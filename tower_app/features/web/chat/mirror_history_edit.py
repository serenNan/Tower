"""历史消息的副本编辑和仅对话回退。"""

EDIT_CSS = """.history-edit{display:flex;align-items:center;gap:8px;margin:4px __COL__;padding:5px 10px;background:var(--sel);color:var(--acc);font-size:13px;border-radius:var(--r-sm)}
.history-edit button{margin-left:auto;flex:none;background:none;border:0;font:inherit;color:var(--mute);min-height:32px;cursor:pointer}
dialog.history-confirm{color:var(--fg);margin:auto;box-sizing:border-box;overflow:auto}
.history-confirm .row{display:flex;flex-direction:column;gap:8px}
.history-confirm .ab.pri{background:var(--acc);color:var(--acc-fg);border-color:var(--acc);font-weight:600}
.history-confirm::backdrop{background:rgba(0,0,0,.5)}"""

EDIT_JS = r"""
var historyEditBar=null,historyEditDialog=null,historyEditRequest=null;
function historyEditAllowed(){return !!(c&&f&&t&&P&&f.dataset.observer!==undefined&&!scTopic())}
function historyEditKey(){return dk()+':history-edit'}
function historyEditState(){
  try{var state=JSON.parse(sessionStorage.getItem(historyEditKey()));
    return state&&typeof state.draft==='string'?state:null
  }catch(error){return null}
}
function historyEditFill(value){value=value.replace(/^〔语音〕/,'');t.value=value;t.setSelectionRange(value.length,value.length);inFire();t.focus({preventScroll:true})}
function historyEditPaint(){
  if(historyEditBar)historyEditBar.remove();historyEditBar=null;
  if(!historyEditAllowed())return;
  var state=historyEditState();if(!state)return;
  historyEditBar=rwEl('div','history-edit',state.restored?'已回退 · 仅编辑文字':'编辑副本 · 原消息保留');
  var cancel=rwEl('button','',state.restored?(state.draft?'取回草稿':'结束编辑'):'取消');cancel.type='button';
  cancel.onclick=function(){historyEditFinish(true)};historyEditBar.appendChild(cancel);
  f.parentNode.insertBefore(historyEditBar,f)
}
function historyEditFinish(cancel){
  var state=historyEditState();if(!state)return;
  try{sessionStorage.removeItem(historyEditKey())}catch(error){note.textContent='草稿无法更新，请先复制输入内容';return}
  historyEditPaint();if(cancel||state.draft)historyEditFill(state.draft)
}
function historyEditBegin(text,restored){
  try{sessionStorage.setItem(historyEditKey(),JSON.stringify({draft:t.value,restored:restored}))}
  catch(error){note.textContent='无法备份草稿，未替换输入内容';return}
  historyEditPaint();historyEditFill(text)
}
function historyEditTarget(menu,text){
  if(!Array.isArray(menu.items)||!text.trim()||text.length>=200)return null;
  var matches=menu.items.filter(function(item){return !item.cur&&item.text===text});
  return matches.length===1?matches[0]:null
}
function historyEditTerminal(){return c.dataset&&c.dataset.sendRuntime==='codex'&&f.dataset.codex!=='1'}
function historyEditPlain(text){return text.replace(/(?:^|\n+)\s*\[附 \d+ 个文件\]\n[\s\S]*$/,'').replace(/^(?:\[Image #\d+\])+/,'')}
function historyEditValid(bubble,text){
  return historyEditAllowed()&&c.contains(bubble)&&bubble.matches('.b.me[data-id]:not(.guest,.pend,.rwcut)')&&
    text&&text.trim()&&bubble.dataset.sendText===text&&!historyEditState()&&!atts.length&&
    !(typeof pdCount==='function'&&pdCount())&&!rwOn&&!rwBusy&&!esBusy
}
async function historyEditRestore(bubble,text){
  if(historyEditRequest||!historyEditValid(bubble,text)||rwCanStop())return;
  var pane=P,form=f,draft=t.value,key=dk(),opened=false,request={};historyEditRequest=request;
  function current(){return pane===P&&form===f&&t&&key===dk()}
  function unchanged(){return current()&&draft===t.value&&historyEditValid(bubble,text)&&!rwCanStop()}
  async function step(body){var result=await rwApi(body,pane);
    if(!result.ok)throw new Error(result.x);return JSON.parse(result.x)}
  try{
    var message=bubble.dataset.id,target={},result;
    if(historyEditTerminal()){
      if(!c.dataset.sendIdentity||!message)throw new Error('消息身份缺失，请刷新后重试');
      result=await step({op:'edit',message:message,identity:c.dataset.sendIdentity});
      if(result.message!==message)throw new Error('回退结果与原消息不符，请核对会话');
    }else{
    var menu=await step({op:'open'});opened=true;
    if(!unchanged())throw new Error('会话或草稿已变化，未继续回退');
    target=historyEditTarget(menu,text);
    if(!target)throw new Error('无法唯一定位这条消息，请用编辑重发或从回退列表选择');
    result=await step(target.id?{op:'pick',id:target.id}:{op:'pick',text:text});
    if(!result.done){
      var actions=(result.opts||[]).filter(function(option){return option.ok&&option.t==='Restore conversation'});
      if(!unchanged()||result.text!==text||actions.length!==1)throw new Error('未确认原文或仅对话回退选项，已停止');
      result=await step({op:'act',n:actions[0].n})
    }
    }
    if(!result.done||!rwRestored(result.label))throw new Error('未确认回退结果，请核对会话');
    opened=false;if(!current())return;
    if(result.id&&result.id!==target.id||result.text&&result.text!==text){note.textContent='回退结果与原消息不符，请核对会话';poll();return}
    var cut=rwSnapshot(rwRows(),text,message);if(cut)rwRemember(cut);
    if(t.value===draft&&!historyEditState()&&!rwHasFlight()&&!rwJustSent())historyEditBegin(historyEditPlain(text),true);
    else note.textContent='已回退，输入内容有变化，未覆盖';
    poll()
  }catch(error){if(current())note.textContent=error.message||'回退结果未知，请核对会话'}
  finally{
    if(opened)try{await rwApi({op:'cancel'},pane)}catch(error){if(current())note.textContent='请检查终端是否仍在回退菜单'}
    if(historyEditRequest===request)historyEditRequest=null
  }
}
function historyEditStart(bubble,mode){
  var text=bubble.dataset.sendText;
  if(!historyEditAllowed()||historyEditRequest)return;
  if(!historyEditValid(bubble,text)){note.textContent='请先结束当前编辑、移除待发附件或引用后再试';return}
  var plain=historyEditPlain(text);
  if(!plain.trim()){note.textContent='这条消息没有可编辑的文字';return}
  if(mode==='copy'){historyEditBegin(plain,false);return}
  if(mode!=='rewind')return;
  if(rwCanStop()){note.textContent='会话还在运行，请等它停下再回退';return}
  var attached=plain!==text||bubble.querySelector('.shot');
  if(!historyEditTerminal()){
    if(attached){note.textContent='此会话无法核对附件，请用编辑重发';return}
    if(text.length>=200){note.textContent='此会话的回退列表会截断长消息，请用编辑重发';return}
    if(Array.from(c.querySelectorAll('.b.me[data-send-text]:not(.pend,.guest,.rwcut)')).filter(function(row){return row.dataset.sendText===text}).length!==1){
      note.textContent='此会话有重复原文，请从回退列表选择';return}
  }
  var dialog=rwEl('dialog','rwcard history-confirm');historyEditDialog=dialog;
  dialog.setAttribute('role','dialog');dialog.setAttribute('aria-label','确认编辑回退');
  dialog.appendChild(rwEl('p','','回到发送这条消息之前？'));
  dialog.appendChild(rwEl('small','','这条及后续消息将退出当前上下文。代码不变，不自动发送。回退后取消编辑也不会恢复对话。'));
  if(attached)dialog.appendChild(rwEl('small','','仅回填文字，附件需重新添加。'));
  dialog.appendChild(rwEl('blockquote','',plain));
  var cancel=rwEl('button','ab sec','取消'),confirm=rwEl('button','ab pri','确认回退并编辑');
  cancel.onclick=function(){dialog.close()};
  var actions=rwEl('div','row','');actions.appendChild(confirm);actions.appendChild(cancel);dialog.appendChild(actions);
  dialog.oncancel=function(event){if(confirm.disabled)event.preventDefault()};
  dialog.onclose=function(){dialog.remove();if(historyEditDialog===dialog)historyEditDialog=null};
  confirm.onclick=async function(){if(confirm.disabled)return;confirm.disabled=cancel.disabled=true;confirm.textContent='正在回退…';
    try{await historyEditRestore(bubble,text)}finally{dialog.close()}};
  document.body.appendChild(dialog);dialog.showModal();cancel.focus()
}
mounts.push(function(){if(historyEditDialog)historyEditDialog.close();historyEditPaint()});
"""
