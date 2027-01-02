"""「在等你」的回复跟着清单走（并进 mirror_ui_awbtn 的 JS，共用 awBubbles/awItems/awHead；回复浮层和待发列表来问）：
正在写回复时会话又回了话，清单可能换了编号、换了位置。按整句（去掉编号、空白折叠）在最近一份清单里找回同一件，换成新编号；
最近一份清单里没有了也不拦，题头写明「上一份清单」，由会话自己判断。只是题干像的不算同一件，免得把回复安到别的事上。"""

FOLLOW_JS = r"""
function awSame(x){return awStrip(x).replace(/\s+/g," ").trim()}
var AW_OLD=/（上一份清单）」：$/;
// 一行的编号、题头、正文；没画过按钮的行按 awRow 同一套规则算
function awFace(row){var raw=awRowText(row).trim(),n=row.dataset.n||awNumber(raw)||"1",o=row.dataset.opts?null:awOpts(raw),text=o&&o.cut?raw.replace(o.cut,"").trim():raw;
return{n:n,head:awHead({dataset:{n:n,stem:o?awStem(o.stem||awStrip(text)):row.dataset.stem}}),text:text}}
// 编号 id 那条回复之后的每一份清单（不给就是页面上全部），旧的在前：在哪条回复里、有哪几行（写了「AWAITING: 无」或只剩在等别人的算一份空清单，气泡上带 data-awend）；most=最多往回找几份；卡片可能正停在待办卡片里（#tpa），凭 tpHome 认回是哪条回复的
function awLists(id,most){var host=document.getElementById&&document.getElementById("tpa"),bs=awBubbles(),out=[],i,cards;
for(i=bs.length-1;i>=0&&bs[i].dataset.id!==id;i--){cards=Array.from(bs[i].querySelectorAll(".aw"));
if(host)Array.from(host.querySelectorAll(".aw")).forEach(function(x){if(x.tpHome&&(x.tpHome===bs[i]||bs[i].contains?.(x.tpHome))&&cards.indexOf(x)<0)cards.push(x)});
if(cards.length||bs[i].dataset.awend)out.unshift({b:bs[i],cards:cards,rows:[].concat.apply([],cards.map(awItems))});if(out.length===most)break}
return out}
function awHas(l,text){return l.rows.map(awFace).filter(function(r){return awSame(r.text)===awSame(text)})}
// 出题之后有哪份清单没再列这件：列漏过一次就算了结，后来又出现同一句是另一件事
function awDropped(x){return awLists(x.bid).some(function(l){return!awHas(l,x.text).length})}
// x={bid,n,head,text} 是当初那一条；返回现在该用的。n 只当内部键用：清单不在最新一条回复上时前面加「旧」，清单里没有的再带上原句，免得几条互相顶掉。
// 同一份清单有两条一模一样的，认原来那个编号
function awNow(x){var last=awLatest(),l,hit,n=String(x.n).replace(/^旧|\|[\s\S]*$/g,"");if(!last||last.dataset.id===x.bid)return x;
l=awLists("",1)[0];hit=l?awHas(l,x.text):[];hit=hit.filter(function(r){return r.n===n})[0]||hit[0];
if(hit)return{bid:last.dataset.id,n:(l.b===last?"":"旧")+hit.n,head:hit.head,text:hit.text};
return{bid:last.dataset.id,n:"旧"+n+"|"+awSame(x.text),head:AW_OLD.test(x.head)?x.head:x.head.replace(/(?:「([^」]*)」)?：$/,function(m,s){return"「"+(s||"")+"（上一份清单）」："}),text:x.text,gone:true}}
"""
