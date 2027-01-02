"""mirror_docs_pure.py — 阅读视图里不碰 DOM 的小函数（JS 源码，拼进 mirror_docs_js；tests 用 node 单测）：
openAncestors(el)：把 el 外面所有 <details> 逐层展开（目录跳转、页内查找命中前先调）。
fullTitle(d)：讲解页完整标题 = 文件名去扩展名（「#编号 单号 会话标题 · 事」），比 d.title（只剩「· 」后面那截）完整。
stamp(mt)：epoch 秒 -> 本地「MM-DD HH:MM」。
newKeys(prev, docs)：上一次的 key 列表和现在的 docs 比，返回新出现的 key（prev 为空=没有基线，不报）。
keepIdx(key, docs, i)：docs 顺序变了（新增的排最前）后，按 key 找回当前这份的下标，找不到沿用 i。"""

PURE = r"""
function openAncestors(e){while(e){if(e.tagName==="DETAILS")e.open=true;e=e.parentElement}}
function fullTitle(d){var n=String(d.key||"").split("/").pop().replace(/\.(md|html?)$/i,"");return n||d.title||""}
function stamp(mt){var t=new Date(mt*1000),p=function(n){return n<10?"0"+n:""+n};return p(t.getMonth()+1)+"-"+p(t.getDate())+" "+p(t.getHours())+":"+p(t.getMinutes())}
function newKeys(prev,docs){if(!prev)return[];return docs.filter(function(x){return prev.indexOf(x.key)<0}).map(function(x){return x.key})}
function keepIdx(key,docs,i){for(var j=0;j<docs.length;j++)if(docs[j].key===key)return j;return i}
"""
