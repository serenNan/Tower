"""语音页的对话：中间放当前这一问一答，「记录」里放全部。以服务端存下的对话记录为准；刚发生、还没查到的先显示，查到了就换成存下的那条。"""

JS = r'''
let log=[],notes=[],drawn='';
const lastId=()=>log.length?log.at(-1).id:'';
// temp：刚说的话先显示，等前台记录里出现同一句就换成正式的
function addNote(role,text,temp=false){notes.push({after:lastId(),role,text,temp});notes=notes.slice(-20);drawLog()}
function keepNote(text){const note=notes.findLast(item=>item.temp&&item.text===text);if(note)note.temp=false}
function dropNote(text){notes=notes.filter(item=>!(item.temp&&item.text===text));drawLog()}
function resetLog(){log=[];notes=[];drawLog()}
function showLive(){drawLog()}      // 正在说的那句，跟在最后
function showLog(items){
 const place=id=>items.findIndex(item=>item.id===id);
 notes=notes.filter(note=>(!note.after||place(note.after)>=0)
  &&!items.some((item,index)=>index>place(note.after)&&item.role===note.role&&item.text===note.text));
 log=items;drawLog();
}
// 台上只放当前这一问一答：最后一句对它说的话，和后面最后一条回答；派出去的结果和上一问无关，只放结果
function current(rows){
 if(live)return [live,''];
 const at=rows.findLastIndex(row=>row.role==='me'&&!row.ignored),last=rows.slice(at+1).findLast(row=>['bot','news'].includes(row.role)&&!row.ignored);
 return last?.role==='news'?['',last.text,true]:[rows[at]?.text||'',last?.text||''];
}
function setStage([asked,said,news]){
 const mine=byId('mine'),answer=byId('answer'),stage=byId('stage');
 mine.textContent=asked;if(answer.textContent!==said){answer.textContent=said;answer.scrollTop=0}
 stage.classList.toggle('said',!!said);stage.classList.toggle('news',!!news);if(live)mine.scrollTop=mine.scrollHeight;
}
function drawLog(){
 const rows=notes.filter(note=>!note.after);
 for(const item of log)rows.push(item,...notes.filter(note=>note.after===item.id));
 if(live)rows.push({role:'me live',text:live});
 const now=JSON.stringify(rows.map(row=>[row.role,row.text,row.ignored]));if(now===drawn)return;drawn=now;
 setStage(current(rows));
 const box=byId('log'),pane=byId('past'),stay=pane.scrollHeight-pane.scrollTop-pane.clientHeight>120;
 box.replaceChildren(...rows.map(row=>{
  const line=document.createElement('p');line.className=row.role+(row.ignored?' ignored':'');line.textContent=row.text;
  if(row.ignored)line.title='没当成对它说的话，没有处理';return line;
 }));
 if(!stay)pane.scrollTop=pane.scrollHeight;
}
'''
