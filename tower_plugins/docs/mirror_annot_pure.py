"""mirror_annot_pure.py — 讲解页批注里不碰 DOM 的纯函数（JS 源码，拼进 mirror_annot；tests 用 node 单测）：
anStrip(s)：去掉所有空白（原文定位和选中文字都先这么处理，跨段落换行也能对上）。
anIndex(pieces)：文本片段数组 -> {s: 去空白后的整串, map: 每个字符对应 [片段下标, 片段内偏移]}。
anFind(ix, text, pos)：在索引里找原文；出现多处取离 pos（建批注时记下的位置）最近的一处 -> {si, so, ei, eo}（起止片段下标和偏移，eo 不含），找不到 null。
anClip(t, n)：折空白、超过 n 字截断加「…」。
anMsg(name, items, cli)：把草稿批注拼成发给会话的一条消息（序号用批注自己的编号，会话标完成时认这个编号）。
dcMsg(name, items, cli)：草稿里有拍板（kind=decide）时拼「拍板：…批注：…」两节的消息，没有拍板就等于 anMsg。"""

JS = r"""
function anStrip(s){return String(s).replace(/\s+/g,"")}
function anIndex(pieces){var s="",map=[];pieces.forEach(function(p,i){for(var j=0;j<p.length;j++){if(/\s/.test(p[j]))continue;s+=p[j];map.push([i,j])}});return{s:s,map:map}}
function anFind(ix,text,pos){var q=anStrip(text);if(!q)return null;var best=-1,i=ix.s.indexOf(q);
while(i>=0){if(best<0||Math.abs(i-pos)<Math.abs(best-pos))best=i;i=ix.s.indexOf(q,i+1)}
if(best<0)return null;var a=ix.map[best],b=ix.map[best+q.length-1];return{si:a[0],so:a[1],ei:b[0],eo:b[1]+1}}
function anClip(t,n){t=String(t).replace(/\s+/g," ").trim();return t.length>n?t.slice(0,n)+"…":t}
function anMsg(name,items,cli){var h="【讲解页批注】"+name+"（共 "+items.length+" 条）\n";
items.forEach(function(it){h+=it.id+". 原文：「"+anClip(it.text,120)+"」\n   意见："+String(it.note).trim().replace(/\n/g,"\n   ")+"\n"});
return h+"请按批注修改讲解页/方案，改完出新版，并跑 `python3 "+cli+" done \""+name+"\" <改了的编号>` 标完成（编号就是上面的序号，全改完可写 all）。"}
function dcMsg(name,items,cli){var ds=items.filter(function(x){return x.kind==="decide"});if(!ds.length)return anMsg(name,items,cli);
var ns=items.filter(function(x){return x.kind!=="decide"}),h="【讲解页拍板+批注】"+name+"\n拍板：\n";
ds.forEach(function(it){var a=[];if(it.pick)a.push(it.pick);if(it.note&&String(it.note).trim())a.push((it.idx===0||!it.pick?"":"补充：")+String(it.note).trim().replace(/\n/g,"\n   "));
h+=it.id+". "+(it.idx===0?"在等你："+anClip(it.text,80):anClip(it.text,120))+" → "+a.join("；")+"\n"});
if(ns.length){h+="批注：\n";ns.forEach(function(it){h+=it.id+". 原文：「"+anClip(it.text,120)+"」 意见："+String(it.note).trim().replace(/\n/g,"\n   ")+"\n"})}
return h+"请按以上拍板"+(ns.length?"和批注":"")+"继续，改完跑 `python3 "+cli+" done \""+name+"\" <编号>` 标完成（编号就是上面的序号，全改完可写 all）。"}
"""