"""设置内统一搜索和桌面快捷键编辑器。"""
import json

from tower_app.features.web.core import mirror_plugins as plugins

_BASE_ALIASES = {
    '字体大小': '字号 文字 缩放 大字 font size',
    '对话样式': '气泡 靠右 靠左 聊天 消息 排版 bubble',
    '会话列表排序': '自动 手动 顺序 置顶 列表 sort',
    '外观': '夜间 暗色 黑色 白色 亮色 dark light',
    '导航': '菜单 排序 隐藏',
    '语音': '小球 圆球 圆圈 大小 voice',
    '麦克风': '话筒 收音 录音 耳机 检测 听不见 没反应 mic',
    '打开方式': '文件 后缀 默认程序 浏览器 链接',
    '快捷键': '热键 键盘 shortcut keyboard',
    '全局快搜': '搜索 查找',
    '顶部菜单栏': '状态栏 托盘',
    '会话': '聊天 session',
    'AI 工具': '登录 账号 安装 claude codex opencode pi agy gemini herdr',
    '左栏': '侧边栏 边栏',
    '通知': '提醒 推送 消息 静音 免打扰 bark',
    '主题': '皮肤 背景',
    '配色': '颜色 色彩',
}

SEARCH = '''<input id="stgSearch" type="search" autocomplete="off" aria-label="搜索所有设置" placeholder="搜索设置">'''
RESULTS = '''<div id="stgResults" hidden aria-label="搜索结果"></div>'''
EDITOR = '''<div class="kb-tools"><label><input type="checkbox" id="kbChanged"> 只看已修改</label>
<button type="button" id="kbReset">全部恢复默认</button></div>
<div id="kbMessage" role="status"></div><div id="kbList"></div>
<p class="kb-foot">固定操作 · Enter 发送，Shift Enter 换行，↑ ↓ 翻历史，Esc 关闭或打断，双按 Esc 清空或回退。</p>'''

CSS = '''#stgSearch{flex:none;min-width:0;height:36px;margin:14px 12px 0;padding:0 10px;border-radius:9px;border:1px solid var(--line);background:var(--card);color:var(--fg);font:14px var(--sans)}
#stgSearch:focus,.stg-hit{outline:2px solid var(--acc);outline-offset:2px;border-radius:8px}
#stgResults{position:absolute;z-index:5;top:57px;bottom:0;left:190px;right:0;background:var(--bg);padding:14px 24px;overflow:auto;font-size:14px}
#stgResults button,.kb-row,.kb-tools{display:flex;align-items:center;gap:9px;padding:10px 0;color:var(--fg);font:14px var(--sans)}
#stgResults button{background:none;text-align:left;border:0;border-bottom:1px solid var(--line);width:100%;padding:12px;cursor:pointer}
#stgResults button:is(:hover,:focus-visible){background:var(--sel);border-radius:8px}
#stgResults small,.kb-tools button{margin-left:auto}#stgResults small,.kb-row small,.kb-foot,.kb-tools label{color:var(--mute);font-size:12px}
.stg-main>section[data-cat=keys]{max-width:none}.kb-tools{padding:0 0 10px}.kb-tools label{display:flex;align-items:center;gap:5px}
.kb-tools button,.kb-row button{background:none;border:0;cursor:pointer;font:13px var(--sans);color:var(--acc);padding:5px}
.kb-row button:disabled,.kb-tools button:disabled{opacity:.4;cursor:default}.kb-row{border-bottom:1px solid var(--line);min-height:32px;padding:7px 2px}
.kb-row span{flex:1}.kb-row small{display:block;margin-top:3px}.kb-row .kb-key{font:600 13px var(--mono);border:1px solid var(--line);background:var(--sunk);border-radius:7px;padding:6px 10px;min-width:82px;color:var(--fg)}
.kb-key:hover,.kb-row[data-edited] .kb-key{border-color:var(--acc);color:var(--acc)}#kbList h4{margin:18px 0 4px}#kbList h4:first-child{margin-top:8px}
#kbMessage{position:sticky;top:0;background:var(--bg);color:var(--mute);font-size:13px;padding:8px 0;z-index:1}#kbMessage[data-error]{color:var(--red,#c44737)}
@media (pointer:coarse) and (max-width:899px){.stg-tab[data-cat=keys]{display:none}}
@media(max-width:899px){#stgSearch{position:absolute;bottom:calc(100% + 11px);left:50%;translate:-50%;width:min(52vw,340px);margin:0;background:var(--sunk);font-size:16px}#stgResults{left:0}}  /* 窄屏分类横排，搜索放回标题那一行 */'''

_JS_TPL = r'''<script>(function(){if(window.__towerSearch)return;window.__towerSearch=true;
const get=id=>document.getElementById(id),keys=()=>window.towerKeys;
let recording=null,candidate='',resetPending=false;
function note(text,error=false){const box=get('kbMessage');if(!box)return;box.textContent=text;box.toggleAttribute('data-error',error)}
function cancel(){if(recording){recording=null;candidate='';keys().publish();render()}
 resetPending=false;const reset=get('kbReset');if(reset)reset.textContent='全部恢复默认'}
function render(){const list=get('kbList'),api=keys();if(!list||!api)return;
 const changed=get('kbChanged').checked;let group='';list.replaceChildren();
 for(const row of api.rows){const edited=api.changed(row.id);if(changed&&!edited)continue;
 if(group!==row.group){group=row.group;const heading=document.createElement('h4');heading.textContent=group;list.append(heading)}
 const line=document.createElement('div');line.className='kb-row';line.dataset.action=row.id;line.toggleAttribute('data-edited',edited);
 const text=document.createElement('span');text.textContent=row.label;line.append(text);
 if(row.app||edited){const sub=document.createElement('small');sub.textContent=[row.app?'仅 Mac App':'',edited?'默认：'+(row.defaults.map(api.display).join(' / ')||'未绑定'):''].filter(Boolean).join(' · ');text.append(sub)}
 for(const [op,label,disabled] of [['record',api.label(row.id),false],['clear','清除',!api.bindings(row).length],['reset','重置',!edited]]){
 const button=document.createElement('button');button.type='button';button.dataset.op=op;button.textContent=label;button.disabled=disabled;
 button.setAttribute('aria-label',row.label+' · '+label);if(op==='record')button.className='kb-key';line.append(button)}list.append(line)}
 if(!list.children.length)list.textContent='还没有修改过快捷键';
 get('kbReset').disabled=!api.rows.some(row=>api.changed(row.id));note('点击键位录制，按 Enter 保存，Esc 取消。仅保存在本机。')}
function finish(id,value){const error=keys().save(id,value);if(error){note(error,true);return}
 cancel();render();note('已保存，立即生效');if(id)get('kbList').querySelector(`[data-action="${id}"] .kb-key`)?.focus({preventScroll:true})}
function record(event){event.preventDefault();event.stopImmediatePropagation();if(event.isComposing||event.repeat)return;
 if(event.key==='Escape'){cancel();return}
 if(['Meta','Control','Shift','Alt'].includes(event.key))return;
 if(event.key==='Enter'&&!event.ctrlKey&&!event.metaKey&&!event.altKey&&!event.shiftKey){if(candidate)finish(recording.id,candidate);return}
 const api=keys(),value=api.combo(event),error=api.check(recording,value);candidate=error?'':value;
 const button=get('kbList').querySelector(`[data-action="${recording.id}"] .kb-key`);
 button.textContent=error?'请重新按键':api.display(value);note(error||'按 Enter 保存，Esc 取消',!!error)}
const aliases=__ALIASES__;
function norm(text){return text.toLowerCase().replace(/command|cmd|meta/g,'⌘').replace(/control|ctrl/g,'⌃').replace(/option|alt/g,'⌥').replace(/shift/g,'⇧').replace(/enter/g,'↵').replace(/[+\s]/g,'')}
function search(){const input=get('stgSearch'),results=get('stgResults'),query=input.value.trim();results.replaceChildren();results.hidden=!query;
 if(!query)return;if(!get('kbList').children.length)render();const terms=query.split(/\s+/).map(norm),hits=[];
 function add(cat,title,target,detail=''){
 const tab=get('stg').querySelector(`.stg-tab[data-cat="${cat}"]`);if(!tab||!tab.getClientRects().length)return;
 const path=tab.textContent.trim(),text=path+' '+title+' '+detail;
 const index=norm(text+' '+Object.keys(aliases).filter(key=>text.includes(key)).map(key=>aliases[key]).join(' '));
 if(!terms.every(term=>index.includes(term)))return;
 const exact=terms.every(term=>norm(title).includes(term));
 hits.push({tab,title,target,path,rank:exact?1:target?.matches('h4')?0:2})}
 const native=get('stg').querySelector('.stg-more .tw-set');if(native)add('app',native.textContent,native,'锁屏 令牌 服务器 地址');
 for(const section of get('stg').querySelectorAll('section[data-cat]')){
 const cat=section.dataset.cat;if(cat==='keys'){
 for(const row of keys()?.rows||[]){const target=section.querySelector(`[data-action="${row.id}"]`);
 add(cat,row.label+'  '+keys().label(row.id),target,row.group+' '+row.defaults.map(keys().display).join(' '))}continue}
 if(cat==='plugins'){add(cat,'插件',section,'扩展 功能 开关');for(const row of section.querySelectorAll('.plg'))add(cat,row.querySelector('b').textContent,row,row.dataset.words);continue}
 const tab=get('stg').querySelector(`.stg-tab[data-cat="${cat}"]`);add(cat,tab.textContent,section);
 let heading='';for(const node of section.querySelectorAll('h4,label,button,li,.stg-app-row,.stg-pon,.ows-row,[aria-label],input,select')){
 if(node.closest('[hidden],script,style')&&node.closest('[hidden]')!==section)continue;
 if(node.matches('h4'))heading=node.textContent.trim();
 if(node.matches('input,select')&&node.closest('label'))continue;
 const title=(node.getAttribute('aria-label')||node.title||node.textContent||node.placeholder||'').trim().replace(/\s+/g,' ');
 if(title)add(cat,title+(node.matches('.ows-ext')?' · '+node.value:''),node,heading+' '+(node.value||'')+' '+node.textContent)}}
 const seen=new Set();for(const hit of hits.sort((left,right)=>left.rank-right.rank)){
 const key=hit.path+' '+hit.title;if(seen.has(key))continue;seen.add(key);
 const button=document.createElement('button');button.type='button';button.textContent=hit.title;
 const path=document.createElement('small');path.textContent=hit.path;button.append(path);
 button.onclick=()=>{input.value='';results.hidden=true;get('kbChanged').checked=false;if(hit.target===native){native.click();return}
 const navKey=hit.target?.closest('.nvr')?.dataset.k;hit.tab.click();
 const target=hit.target?.dataset.action?get('kbList').querySelector(`[data-action="${hit.target.dataset.action}"]`):hit.target;
 const match=navKey?get('stg').querySelector('.nvr[data-k="'+CSS.escape(navKey)+'"]'):target;
 if(!match)return;match.scrollIntoView({block:'center'});match.classList.add('stg-hit');setTimeout(()=>match.classList.remove('stg-hit'),1800)};results.append(button)}
 if(!hits.length)results.textContent='没有匹配的设置，试试功能名称或快捷键。'}
document.addEventListener('input',event=>{if(event.target.id==='stgSearch'){if(get('kbChanged').checked){get('kbChanged').checked=false;render()}search()}});
document.addEventListener('change',event=>{if(event.target.id==='kbChanged'){cancel();render()}});
document.addEventListener('click',event=>{const target=event.target;if(!target.closest||!get('stgSearch'))return;
 if(target.closest('#tnSet,#stg [data-x]')){cancel();get('stgSearch').value='';get('stgResults').hidden=true;return}
 if(target.closest('.stg-tab')){cancel();get('stgSearch').value='';get('stgResults').hidden=true;if(target.closest('[data-cat="keys"]'))render();get('stg').querySelector('.stg-main').scrollTop=0;return}
 if(target.id==='kbReset'){if(resetPending)finish(null,null);else{cancel();resetPending=true;target.textContent='确认全部恢复';note('将恢复所有默认键位，再点一次确认。')}return}
 const line=target.closest('.kb-row');if(!line||!target.dataset.op){if(recording||resetPending)cancel();return}
 const id=line.dataset.action;cancel();if(target.dataset.op!=='record'){finish(id,target.dataset.op==='clear'?'':null);return}
 recording=keys().rows.find(row=>row.id===id);keys().publish(true);note('请按新组合键 · Esc 取消');
 get('kbList').querySelector(`[data-action="${id}"] .kb-key`).textContent='请按键…'});
window.addEventListener('keydown',event=>{if(recording)return record(event);
 if(event.isComposing||!event.target?.closest?.('#stg'))return;const results=get('stgResults');if(!results||results.hidden)return;
 if(!['Escape','Enter','ArrowDown','ArrowUp'].includes(event.key))return;event.stopImmediatePropagation();event.preventDefault();
 if(event.key==='Escape'){get('stgSearch').value='';search();get('stgSearch').focus()}
 else if(event.key==='Enter')(results.contains(event.target)?event.target:results.firstElementChild)?.click();
 else if(event.key==='ArrowDown')(event.target.id==='stgSearch'?results.firstElementChild:event.target.nextElementSibling)?.focus();
 else (event.target.previousElementSibling?.closest('#stgResults button')||get('stgSearch')).focus()},true);
window.addEventListener('blur',()=>{if(recording)cancel()});
window.addEventListener('tower-keys',()=>{if(get('kbList')?.offsetParent){recording=null;render()}});
})();</script>'''
_js_cache = {}


def js():
    """设置搜索与快捷键编辑器脚本，合并插件通过 settings.panel 提供的搜索别名，按开启插件缓存。"""
    key = plugins.active_key()
    if key not in _js_cache:
        merged = dict(_BASE_ALIASES)
        for _, item in plugins.ask_all("settings.panel"):
            if isinstance(item, dict) and isinstance(item.get("aliases"), dict):
                for k, v in item["aliases"].items():
                    if isinstance(k, str) and isinstance(v, str):
                        merged[k] = v
        _js_cache[key] = _JS_TPL.replace("__ALIASES__", json.dumps(merged, ensure_ascii=False))
    return _js_cache[key]


def __getattr__(name):
    if name == "JS":
        return js()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
