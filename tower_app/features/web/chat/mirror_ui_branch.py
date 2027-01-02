"""mirror_ui_branch.py — 当前分支同步；transcript 未写入新轮次前，本页暂存回退点。"""

BRANCH_JS = r"""
function rwHistoryRev(rev){if(typeof rev!=="string"||rev===HREV)return;
c.querySelectorAll("[data-id]").forEach(function(x){if(!x.classList.contains("pend"))x.remove()});
HREV=rev;HGEN++;moreOld=true;loading=false;unseen=0;sync()}
function rwRemoved(old,ids){var start=old.findIndex(function(id){return ids.indexOf(id)>=0});
return old.slice(start<0?0:start).filter(function(id){return ids.indexOf(id)<0})}
function rwNorm(s){return(s||"").replace(/\[Image #\d+\]/g,"").replace(/\s+/g," ").trim().slice(0,200)}
function rwSnapshot(rows,text,message){var key=rwNorm(text),hits=rows.filter(function(x){return x.me&&(message?x.id===message:rwNorm(x.raw)===key)});if((!message&&!key)||hits.length!==1)return null;
var cut=hits[0].id,i=rows.findIndex(function(x){return x.id===cut});return{cut:cut,ids:rows.slice(i).map(function(x){return x.id}),
users:rows.filter(function(x){return x.me}).map(function(x){return x.id}),done:false}}
function rwAdvance(s,rows){if(rows.some(function(x){return x.me&&s.users.indexOf(x.id)<0}))s.done=true;
if(!s.done){var i=rows.findIndex(function(x){return s.ids.indexOf(x.id)>=0});if(i>=0)rows.slice(i).forEach(function(x){if(s.ids.indexOf(x.id)<0)s.ids.push(x.id)})}return s}
function rwRows(){return Array.from(c.querySelectorAll('.b[data-id]:not(.pend)')).map(function(x){return{id:x.dataset.id,me:x.classList.contains("me"),raw:x.dataset.raw||""}})}
function rwFeedRows(msgs){return msgs.map(function(m){var box=document.createElement("div");box.insertAdjacentHTML("afterbegin",m.html);var el=box.firstElementChild;
return{id:m.id,me:!!el&&el.classList.contains("me")}})}
function rwReconcile(msgs){var gone=rwRemoved(rwRows().map(function(x){return x.id}),msgs.map(function(x){return x.id}));
Array.from(c.querySelectorAll('.b[data-id]:not(.pend)')).forEach(function(x){if(gone.indexOf(x.dataset.id)>=0)x.remove()})}
var rwCuts={};
function rwCutKey(){return"mirror-rewind:"+P+":"+FEED}
function rwLoad(){var key=rwCutKey();if(Object.prototype.hasOwnProperty.call(rwCuts,key))return rwCuts[key];var s=null;
try{s=JSON.parse(sessionStorage.getItem(key)||"null")}catch(e){}if(s&&(!Array.isArray(s.ids)||!Array.isArray(s.users)))s=null;rwCuts[key]=s;return s}
function rwStore(s){var key=rwCutKey();rwCuts[key]=s;try{if(s)sessionStorage.setItem(key,JSON.stringify(s));else sessionStorage.removeItem(key)}catch(e){}}
function rwPaint(){if(!c)return;var s=rwLoad(),bar=c.querySelector(".rwfold");if(bar)bar.remove();
Array.from(c.querySelectorAll('.b[data-id]:not(.pend)')).forEach(function(x){x.classList.toggle("rwcut",!!s&&s.ids.indexOf(x.dataset.id)>=0)});
if(s&&!s.done){bar=document.createElement("div");bar.className="rwfold";bar.textContent="已回退（"+s.ids.length+" 条）";c.appendChild(bar)}}
function rwRemember(s){rwStore(s);rwPaint()}
hooks.push(function(d){var s=rwLoad();if(!s||!Array.isArray(d.msgs))return;var rows=rwFeedRows(d.msgs);s=rwAdvance(s,rows);
if(s.done&&!rows.some(function(x){return s.ids.indexOf(x.id)>=0}))s=null;rwStore(s);rwPaint()});
mounts.push(rwPaint);
"""
