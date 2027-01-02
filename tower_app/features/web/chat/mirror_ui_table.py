"""mirror_ui_table.py — 对话页 Markdown 表格常驻极简顶栏（行列计数、一键复制制表符表格、UTF-8 BOM 导出 CSV）。"""

TABLE_CSS = """.tw-box{margin:10px 0;border:1px solid var(--line);border-radius:var(--r);overflow:hidden;background:var(--card)}
.tw-box>.tw{margin:0;border:0;border-radius:0}
.tw-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:36px;padding:5px 10px;border-bottom:1px solid var(--line);background:color-mix(in srgb,var(--sunk) 72%,var(--bg))}
.tw-meta{font-size:var(--fz-xs);color:var(--mute);white-space:nowrap}
.tw-acts{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.tw-btn{display:inline-flex;align-items:center;gap:4px;min-height:30px;padding:0 10px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:500 var(--fz-xs)/1 var(--sans);cursor:pointer;white-space:nowrap}
.tw-btn:hover{background:var(--sel)}
.tw-btn.ok{border-color:var(--run);color:var(--run)}
.tw-btn svg{width:13px;height:13px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.tw-note{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 10px;border-bottom:1px solid var(--line);background:color-mix(in srgb,var(--run) 8%,var(--card));color:var(--fg);font:400 var(--fz-xs)/1.4 var(--sans)}
.tw-note-t{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tw-note-a{display:inline-flex;align-items:center;gap:6px;flex:none}
.tw-note-b{min-height:26px;padding:0 9px;border:1px solid var(--line);border-radius:var(--r-sm);background:var(--card);color:var(--fg);font:500 var(--fz-xs)/1 var(--sans);cursor:pointer;white-space:nowrap}
.tw-note-b:hover{background:var(--sel)}
.tw-note-x{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border:0;border-radius:var(--r-sm);background:transparent;color:var(--mute);cursor:pointer;padding:0}
.tw-note-x:hover{background:var(--sunk);color:var(--fg)}
@media (max-width:600px){
.tw-bar{padding:6px 8px}
.tw-btn{min-height:40px;padding:0 12px;font-size:var(--fz-s)}
.tw-note{flex-wrap:wrap;padding:8px}
.tw-note-b{min-height:40px;padding:0 12px;font-size:var(--fz-s)}
.tw-note-x{width:40px;height:40px}}"""

TABLE_JS = r"""
// ---- Markdown 表格顶栏：行列数 + 复制自动分列（TSV）+ UTF-8 BOM 导出 CSV ----
var TBL_IC_CP='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
var TBL_IC_DL='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 10l5 5 5-5"/><path d="M12 15V3"/></svg>';
var TBL_IC_X='<svg width="13" height="13" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3 3l8 8M11 3l-8 8"/></svg>';
function tblCellText(el){return String(el&&(el.innerText!=null?el.innerText:el.textContent)||"").replace(/\r\n/g,"\n").trim()}
function tblMatrix(tbl){var trs=tbl?tbl.querySelectorAll("tr"):[];
return Array.prototype.map.call(trs,function(tr){return Array.prototype.map.call(tr.querySelectorAll("th,td"),tblCellText)})}
function tblTSV(tbl){return tblMatrix(tbl).map(function(r){return r.map(function(c){return c.replace(/\r?\n+/g," ").replace(/\t/g," ")}).join("\t")}).join("\n")}
function tblCSVCell(s){s=String(s);return /[",\r\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s}
function tblCSV(tbl){return tblMatrix(tbl).map(function(r){return r.map(tblCSVCell).join(",")}).join("\n")}
function tblStamp(){var d=new Date(),p=function(n){return n<10?"0"+n:""+n};
return d.getFullYear()+p(d.getMonth()+1)+p(d.getDate())+"-"+p(d.getHours())+p(d.getMinutes())+p(d.getSeconds())}
function tblToken(){var f=document.getElementById("say");return (document.body&&document.body.dataset&&document.body.dataset.csrf)||(f&&f.dataset&&f.dataset.tok)||""}
function tblExportCSV(tbl,fname){var csv=tblCSV(tbl);if(!csv)return false;
var blob=new Blob(["\uFEFF"+csv],{type:"text/csv;charset=utf-8;"}),url=URL.createObjectURL(blob),a=document.createElement("a");
a.href=url;a.download=fname||("tower-table-"+tblStamp()+".csv");a.style.display="none";document.body.appendChild(a);a.click();a.remove();
setTimeout(function(){try{URL.revokeObjectURL(url)}catch(e){}},1000);return true}
function tblNote(box,text,revealName){if(!box)return;
var old=box.querySelector(".tw-note");if(old){clearTimeout(old._t);old.remove()}
var bar=box.querySelector(".tw-bar"),n=document.createElement("div");n.className="tw-note";n.setAttribute("role","status");
var t=document.createElement("span");t.className="tw-note-t";t.textContent=text;t.title=text;
var a=document.createElement("span");a.className="tw-note-a";
if(revealName){
  var rb=document.createElement("button");rb.type="button";rb.className="tw-note-b";rb.textContent="在访达中显示";
  rb.addEventListener("click",function(){
    var tok=tblToken();if(!tok)return;
    fetch("/table/reveal",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify({name:revealName})}).catch(function(){});
  });
  a.appendChild(rb);
}
var x=document.createElement("button");x.type="button";x.className="tw-note-x";x.setAttribute("aria-label","关闭提示");x.innerHTML=TBL_IC_X;
x.addEventListener("click",function(){clearTimeout(n._t);n.remove()});
a.appendChild(x);n.appendChild(t);n.appendChild(a);
if(bar&&bar.nextSibling)box.insertBefore(n,bar.nextSibling);else box.appendChild(n);
n._t=setTimeout(function(){if(n.parentNode)n.remove()},8000)}
function tblHandleCSV(tbl,box,btn){var csv=tblCSV(tbl);if(!csv)return;
var fname="tower-table-"+tblStamp()+".csv",tok=tblToken();
if(!tok||window.__shareInit){if(tblExportCSV(tbl,fname)){tblFlash(btn,"✓ 已开始下载",true);tblNote(box,"已开始下载："+fname)}return}
btn.disabled=true;
fetch("/table/export",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify({csv:csv,filename:fname})})
.then(function(r){return r.ok?r.json():null})
.then(function(d){
  btn.disabled=false;
  if(d&&d.ok&&d.mode==="saved"){
    tblFlash(btn,"✓ 已保存",true);
    var loc=d.display_path||d.path||("下载文件夹/"+d.name);
    tblNote(box,"已保存到 "+loc+(d.revealed?"（已在访达中打开）":""),d.name);
    return;
  }
  var useName=(d&&d.name)||fname;
  if(tblExportCSV(tbl,useName)){tblFlash(btn,"✓ 已开始下载",true);tblNote(box,"已开始下载："+useName)}
})
.catch(function(){
  btn.disabled=false;
  if(tblExportCSV(tbl,fname)){tblFlash(btn,"✓ 已开始下载",true);tblNote(box,"已开始下载："+fname)}
})}
function tblFlash(btn,txt,ok){if(!btn)return;var prev=btn._orig||btn.innerHTML;btn._orig=prev;clearTimeout(btn._ft);
if(ok)btn.classList.add("ok");btn.textContent=txt;
btn._ft=setTimeout(function(){btn.classList.remove("ok");btn.innerHTML=prev},1500)}
function tblDecorate(root){if(!root||!root.querySelectorAll)return;
Array.prototype.forEach.call(root.querySelectorAll(".tw"),function(w){
if(!w||!w.parentNode||(w.parentNode.classList&&w.parentNode.classList.contains("tw-box")))return;
var tbl=w.querySelector("table");if(!tbl)return;
var allTr=tbl.querySelectorAll("tr"),bodyTr=tbl.querySelectorAll("tbody tr");
if(!allTr||!allTr.length)return;
var rows=bodyTr&&bodyTr.length?bodyTr.length:allTr.length;
var cols=allTr[0].querySelectorAll("th,td").length;
if(!cols)return;
var box=document.createElement("div");box.className="tw-box";
var bar=document.createElement("div");bar.className="tw-bar";
bar.innerHTML='<span class="tw-meta">'+rows+' 行 × '+cols+' 列</span>'+
  '<span class="tw-acts"><button type="button" class="tw-btn" data-tw="tsv">'+TBL_IC_CP+'复制表格</button>'+
  '<button type="button" class="tw-btn" data-tw="csv">'+TBL_IC_DL+'导出 CSV</button></span>';
w.parentNode.insertBefore(box,w);box.appendChild(bar);box.appendChild(w)})}
if(!window.__tnTblClick){window.__tnTblClick=1;
document.addEventListener("click",function(e){var b=e.target&&e.target.closest?e.target.closest(".tw-btn[data-tw]"):null;if(!b)return;
var box=b.closest(".tw-box"),tbl=box&&box.querySelector("table");if(!tbl)return;
if(b.dataset.tw==="csv"){tblHandleCSV(tbl,box,b);return}
var tsv=tblTSV(tbl);if(!tsv)return;
if(typeof tnCopy==="function"){tnCopy(tsv).then(function(){tblFlash(b,"✓ 已复制",true)},function(){tblFlash(b,"复制失败",false)})}})}
"""
