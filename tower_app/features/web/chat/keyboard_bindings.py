"""桌面快捷键目录、本机覆盖和原生菜单同步。"""
import json

import tower_app.features.web.chat.mirror_ui_waitlist as waitlist
import tower_app.features.web.core.mirror_plugins as plugins

_RUNTIME_TPL = r'''(function(){
const storage='tn-shortcuts-v1',rows=[],native='内置浏览器',menu=['palette','reload','back','fwd','browser'];
function group(name,items){for(const [id,label,keys='',app=false] of items)
 {const last=rows.findLastIndex(row=>row.group===name),row={id,label,group:name,defaults:keys?keys.split(' '):[],app:app||name===native};
  rows.splice(last<0?rows.length:last+1,0,row)}}
group('导航',[
 ['palette','全局快搜','M+p C+p'],['quick','快速跳转会话','M+k',true],['back','后退','M+[',true],
 ['fwd','前进','M+]',true],['reload','刷新页面','M+r',true],['help','快捷键一览','S+/']]);
group('会话',[
 ['hubUp','上一个分类','M+ArrowLeft'],['hubDown','下一个分类','M+ArrowRight'],
 ['sessLeft','上一个会话','M+ArrowUp'],['sessRight','下一个会话','M+ArrowDown'],
 ['prevQ','上一问','A+ArrowUp'],['nextQ','下一问','A+ArrowDown'],__WL_KEYS__
 ['focus','聚焦会话输入框'],['terminal','打开终端'],['fold','折叠或展开左栏'],
 ['mode','切换权限模式','S+Tab'],['background','命令转后台','C+b'],
 ['accept','采纳推荐并发送',/Mac/.test(window.navigator?.platform)?'M+Enter':'C+Enter']]);
group('阅读',[
 ['toc','讲解页目录','MS+t',true],['find','文档内查找','M+f C+f'],['up','放大字号','M+= MS+=',true],
 ['dn','缩小字号','M+- MS+-',true],['z','恢复字号','M+0',true],['diffPrev','上一处差异','+k'],['diffNext','下一处差异','+j']]);
__PLUGIN_GROUPS__
const names={C:'⌃',A:'⌥',M:'⌘',S:'⇧'},arrows={ArrowUp:'↑',ArrowDown:'↓',ArrowLeft:'←',ArrowRight:'→',Enter:'↵'};
function display(combo){if(combo==='S+/')return '?';const [mods,key]=combo.split('+');
 return [...mods].map(mod=>names[mod]).join('')+(arrows[key]||key.toUpperCase())}
function combo(event){let key=event.key||'',code=event.code||'';
 if(key==='?')key='/';if(key==='+')key='=';if(key==='_')key='-';
 if(!/^[a-z0-9=,./;\[\]'`\\-]$/i.test(key)){
  if(/^(Key[A-Z]|Digit\d)$/.test(code))key=code.slice(-1);
  else key=({Equal:'=',Minus:'-',BracketLeft:'[',BracketRight:']',Slash:'/',Comma:',',Period:'.',Semicolon:';',Backslash:'\\',Quote:"'",Backquote:'`'})[code]||key}
 if(key.length===1)key=key.toLowerCase();
 return (event.ctrlKey?'C':'')+(event.altKey?'A':'')+(event.metaKey?'M':'')+(event.shiftKey||event.key==='?'?'S':'')+'+'+key}
const byId=new Map(rows.map(row=>[row.id,row])),mapping=new Map();let changes={},unknown={};
function bindings(row){return row.id in changes?(changes[row.id]?[changes[row.id]]:[]):row.defaults}
function issue(row,value){if(!value||row.defaults.includes(value))return '';
 if(!/^(?=[CAM])C?A?M?S?\+([a-z0-9=,./;\[\]'`\\-]|Arrow(Up|Down|Left|Right)|Enter|Tab)$/.test(value))return '请使用 ⌘、Ctrl 或 Option 加一个常用键';
 if(/^(M\+[qwhmxcvaz,]|MS\+[qz345]|AM\+h|CM\+q|M(S)?\+Tab|C(A)?\+Tab|C\+[xcvaz])$/.test(value))return '系统或编辑保留键，不能使用';
 return ''}
function conflict(row,values){for(const other of rows){if(row===other)continue;
 if((row.group===native)!==(other.group===native)&&![row.id,other.id].some(id=>menu.includes(id)))continue;
 if(bindings(other).some(value=>values.includes(value)))return '已用于「'+other.group+' · '+other.label+'」'}return ''}
function publish(recording=false){if(self!==top)return;
 const keys={};for(const row of rows)if(menu.includes(row.id)||row.group===native)keys[row.id]=bindings(row);
 for(const id of menu)if(!byId.has(id))keys[id]=[];  // 对应的插件没开：原生菜单上的键也松开
 window.webkit?.messageHandlers?.tower?.postMessage({type:'shortcuts',keys,recording})}
function refresh(){mapping.clear();for(const row of rows)if(row.group!==native)for(const value of bindings(row))mapping.set(value,row.id);
 publish();window.dispatchEvent?.(new Event('tower-keys'))}
function load(){changes={};unknown={};try{const saved=JSON.parse(localStorage.getItem(storage)||'{}');
 for(const [id,value] of Object.entries(saved)){
  if(typeof value!=='string')continue;
  if(!byId.has(id)){unknown[id]=value;continue}
  if(!issue(byId.get(id),value))changes[id]=value}
 for(const id of ['hubUp','hubDown','sessLeft','sessRight']){
  const row=byId.get(id);if(changes[id]===row.defaults[0])delete changes[id];
  if(!(id in changes)&&conflict(row,row.defaults))changes[id]=''}
 const order=Object.keys(changes),kept={};
 for(let i=order.length-1;i>=0;i--){
  const id=order[i],val=changes[id],row=byId.get(id);
  if(!val){kept[id]='';continue}
  const clash=Object.entries(kept).some(([oid,oval])=>{
   if(!oval)return false;const other=byId.get(oid);
   if((row.group===native)!==(other.group===native)&&![row.id,other.id].some(k=>menu.includes(k)))return false;
   return oval===val});
  kept[id]=clash?'':val}
 changes=kept;
 for(const row of rows)if(!(row.id in changes)&&conflict(row,bindings(row)))changes[row.id]=''}catch(e){changes={};unknown={}}refresh()}
function save(id,value){const row=byId.get(id),next=id?{...changes}:{};
 if(row){const error=issue(row,value)||conflict(row,value===null?row.defaults:[value]);if(error)return error;
 delete next[id];if(!(value===null||row.defaults.length===1&&row.defaults[0]===value))next[id]=value}
 try{localStorage.setItem(storage,JSON.stringify({...unknown,...next}))}catch(e){return '无法保存，请检查本机存储权限'}
 changes=next;refresh();return ''}
function action(event){if(!window.towerAsking&&!event.isComposing&&event.keyCode!==229)return mapping.get(combo(event))}
window.towerKeys={rows,bindings,display,combo,action,save,publish,changed:id=>id in changes,
 label:id=>bindings(byId.get(id)).map(display).join(' / ')||'未绑定',check:(row,value)=>issue(row,value)||conflict(row,[value])};
addEventListener('storage',event=>{if(!event.key||event.key===storage)load()});load();
})();'''
_RUNTIME_BASE = _RUNTIME_TPL.replace("__WL_KEYS__", "['wlj','直跳推荐待你指示','M+u'],['wlu','待你指示列表','MS+u']," if waitlist.ON else "")
_cache = {}


def plugin_groups():
    """返回开着的插件登记的快捷键组列表：[{"group": 组名, "items": [...], "rank"?: 位次}, ...]；组名跟已有的相同就接在那一组末尾。"""
    found = []
    for _, got in plugins.ask_all("keys.group"):
        for one in (got if isinstance(got, list) else [got]):
            if isinstance(one, dict) and isinstance(one.get("group"), str) and isinstance(one.get("items"), list):
                found.append(one)
    return sorted(found, key=lambda one: one.get("rank", 50))


def runtime():
    """返回快捷键运行时脚本，按当前开着的插件组合缓存。"""
    key = plugins.active_key()
    if key not in _cache:
        lines = []
        for one in plugin_groups():
            rows = []
            for item in one["items"]:
                if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("label"), str):
                    row = [item["id"], item["label"]]
                    if item.get("keys") or item.get("app"):
                        row.append(item.get("keys", ""))
                    if item.get("app"):
                        row.append(True)
                    rows.append(row)
            if rows:
                lines.append(f"group({json.dumps(one['group'], ensure_ascii=False)},{json.dumps(rows, ensure_ascii=False)});")
        _cache[key] = _RUNTIME_BASE.replace("__PLUGIN_GROUPS__", "".join(lines))
    return _cache[key]


def __getattr__(name):
    if name == "RUNTIME":
        return runtime()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
