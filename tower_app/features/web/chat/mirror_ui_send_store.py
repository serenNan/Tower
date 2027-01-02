"""同标签、原身份的pending存储；异常保留内存副本但禁止无保护新投递。"""
STORE_JS = r"""
var scCounter=0,scMemory={},scFault='',SC_PREFIX='mirror-pending:',SC_LIMIT=20,SC_AGE=86400000;
function scWarn(s){scFault=s;if(typeof note!=='undefined'&&note)note.textContent=s}
function scRead(key){
if(scFault)return scMemory[key]||[];
try{var raw=sessionStorage.getItem(SC_PREFIX+key),rows=raw?JSON.parse(raw):[];
if(!Array.isArray(rows)||rows.some(function(r){return !r||typeof r.id!=='string'||typeof r.text!=='string'}))throw Error('invalid');
scMemory[key]=rows;return rows}catch(e){scWarn('草稿保护存储不可用；输入保留，请先复制，暂停发送（刷新可能丢失内存副本）');return scMemory[key]||[]}}
function scPut(key,rows,reservation){
var previous=scMemory[key]||[];if(rows.length)scMemory[key]=rows;else delete scMemory[key];
try{if(rows.length){var raw=JSON.stringify(rows);sessionStorage.setItem(SC_PREFIX+key,raw);if(sessionStorage.getItem(SC_PREFIX+key)!==raw)throw Error('verify')}
else{sessionStorage.removeItem(SC_PREFIX+key);if(sessionStorage.getItem(SC_PREFIX+key)!==null&&sessionStorage.getItem(SC_PREFIX+key)!==undefined)throw Error('verify')}
scFault='';return true}
catch(e){if(reservation){if(previous.length)scMemory[key]=previous;else delete scMemory[key];try{previous.length?sessionStorage.setItem(SC_PREFIX+key,JSON.stringify(previous)):sessionStorage.removeItem(SC_PREFIX+key)}catch(rollbackError){}}
scWarn('草稿保护保存失败；输入保留，请复制或清理本机待确认记录后再发送');return false}}
function scReceiptState(local,remote){return local==='rejected'?'rejected':local==='unknown'&&remote!=='correlated'?'unknown':remote}
function scExpired(r){return Date.now()-r.at>=SC_AGE}
function scSameText(a,b){return String(a).replace(/\s+/g,' ').trim()===String(b).replace(/\s+/g,' ').trim()}
function scCanRestore(current,original){return !current||current===original}
function scAll(pane){
var keys=Object.keys(scMemory);
try{for(var i=0;i<sessionStorage.length;i++){var k=sessionStorage.key(i);if(k&&k.indexOf(SC_PREFIX)===0&&keys.indexOf(k.slice(SC_PREFIX.length))<0)keys.push(k.slice(SC_PREFIX.length))}}
catch(e){scWarn('草稿保护读取失败，现有原文仅在内存中可恢复；请先复制')}
return keys.reduce(function(a,k){return a.concat(scRead(k).filter(function(r){return r.pane===pane}))},[])}
function scUpdate(record,changes){var rows=scRead(record.identity),found=false;rows=rows.map(function(r){if(r.id!==record.id)return r;found=true;return Object.assign({},r,changes)});return found&&scPut(record.identity,rows)}
function scDrop(record){var rows=scRead(record.identity);return scPut(record.identity,rows.filter(function(r){return r.id!==record.id}))}
"""
