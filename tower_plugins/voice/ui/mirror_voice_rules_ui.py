"""语音设置里的「规则」：语音照哪些文档判断和办事，点开看全文。文档放在 voice/rules/，加一份这里就多一份。"""
import re
from pathlib import Path

from tower_plugins.voice.talk import voice_judge as judge
from tower_app.features.web.chat import mirror_md

ROW = ('<div class="row"><span>规则</span><button id="rules" aria-expanded="false" aria-controls="ruleBook">查看规则文档</button>'
       '<small>语音怎么听懂你的话、怎么办、什么时候先问你</small></div>')
LINK = re.compile(r' ?\[([^\]]+)\]\([\w-]+\.md\) ?')


def listed():
    """每份的名字、管什么、正文；总览排最前，别的照总览里提到的先后。"""
    folder, texts = Path(judge.__file__).parent/'rules', {}
    for path in sorted(folder.glob('*.md')):
        texts[path.stem] = path.read_text(encoding='utf-8')
    order = ['README', *re.findall(r'\((\w+)\.md\)', texts.get('README', ''))]
    rows = []
    for name in sorted(texts, key=lambda name: order.index(name) if name in order else len(order)):
        head, _, rest = texts[name].partition('\n')
        about, _, body = rest.partition('\n') if rest.startswith('> ') else ('', '', rest)
        rows.append(dict(name=name, title=head.lstrip('# ').strip(), about=about[2:].strip(), html=mirror_md.render(LINK.sub(r'「\1」', body.strip()))))
    return rows


def sheet(back, close):
    return (f'<div class="sheet" id="ruleBook" role="group" aria-label="语音规则" hidden><div class="top"><button class="ico" id="ruleBack" aria-label="返回">{back}</button>'
            f'<b id="ruleTitle">语音规则</b><button class="ico" id="shutRules" aria-label="关闭规则">{close}</button></div>'
            '<small id="ruleNote" role="status"></small><div id="ruleList"></div><article id="ruleText" tabindex="-1" hidden></article></div>')


JS = r'''
let ruleRows=[];
function showRule(name){                  // 空的是目录
 const one=ruleRows.find(row=>row.name===name);
 byId('ruleTitle').textContent=one?one.title:'语音规则';byId('ruleNote').textContent=one?one.about:ruleRows.length?'语音照这些文档听懂你的话、决定怎么办':'正在读取…';
 byId('ruleList').hidden=!!one;byId('ruleText').hidden=!one;byId('ruleText').innerHTML=one?one.html:'';byId('ruleBook').scrollTop=0;
}
const ruleOpen=()=>!byId('ruleText').hidden;
byId('rules').onclick=async()=>{
 showSheet('rules');showRule('');
 try{
  ruleRows=(await request('/voice/rules')).rules;
  byId('ruleList').replaceChildren(...ruleRows.map(row=>{const button=document.createElement('button'),name=document.createElement('b'),about=document.createElement('small');button.dataset.rule=row.name;name.textContent=row.title;about.textContent=row.about;button.append(name,about);return button}));
  if(!ruleOpen())showRule('');
 }catch(error){toast(error.message);if(!ruleRows.length)byId('ruleNote').textContent='没读到，返回后再点一次'}
};
byId('ruleList').onclick=event=>{const button=event.target.closest('button');if(button){showRule(button.dataset.rule);byId('ruleText').focus({preventScroll:true})}};
function ruleBack(){if(ruleOpen())showRule('');else showSheet('gear')}
byId('ruleBack').onclick=ruleBack;byId('shutRules').onclick=()=>showSheet('');
'''
