"""mirror_docs_toc.py — 阅读视图的自动目录里两个纯函数（JS 源码，拼进 mirror_docs_js；tests 用 node 单测它们）：
mkToc(hs)：[{l 层级 1-3, t 标题文字, id 原 id 或 ""}] -> 目录条目；空标题丢掉、文字折空白并截断到 40 字、没 id 的补稳定的 toc-序号（序号是原标题序号，
重新加载同一份页面得到同样的 id）、少于 3 条返回 []（不显示目录）。
tocTree(it)：目录条目 -> {root: 唯一的开头一级标题（文档标题）的下标或 -1, groups: [{j: 一级节下标, k: [子节下标…]}]}，一级节 = 去掉文档标题后最浅的那层。
activeAt(tops, off)：各标题距视口顶的像素 -> 当前小节的下标（最后一个 top<=off 的；都还没到返回 0）。"""

JS = r"""
function mkToc(hs){var o=[];hs.forEach(function(h,i){var t=String(h.t||"").replace(/\s+/g," ").trim();if(!t)return;
o.push({l:h.l,t:t.length>40?t.slice(0,39)+"…":t,id:h.id||"toc-"+i,i:i})});return o.length<3?[]:o}
function tocTree(it){var n1=it.filter(function(x){return x.l===1}).length,root=n1===1&&it.length&&it[0].l===1?0:-1,base=99,g=[],cur=null;
it.forEach(function(x,j){if(j!==root&&x.l<base)base=x.l});
it.forEach(function(x,j){if(j===root)return;if(x.l<=base||!cur){cur={j:j,k:[]};g.push(cur)}else cur.k.push(j)});return{root:root,groups:g}}
function activeAt(tops,off){var a=0;for(var i=0;i<tops.length;i++){if(tops[i]<=off)a=i;else break}return a}
"""
