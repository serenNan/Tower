"""头像跟进会话：打开机器人时标题栏用它的头像，别的会话收到机器人来信时色块换成它的头像。

头像直接从左侧列表照搬，换风格、换状态时跟着变；嵌入页没有左侧列表，照旧显示色块。"""

CSS = """
.bt-face{flex:none;display:inline-grid;place-items:center;vertical-align:middle}.bt-face svg{flex:none;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
:is(.hl,#sw):has(>.bt-face)>.dot{display:none}
.bt-face>.bt-av.bt-av.bt-av{width:28px;height:28px}.bt-face>.bt-av.k-line svg{width:15px;height:15px}.bt-face>.bt-av.s-run.k-bubble.k-bubble::before{width:8px;height:8px;inset:auto -1px 0 auto}
.chat .b.peer.pline .pa.bt-face{background:none}.pa.bt-face>.bt-av.bt-av.bt-av{width:24px;height:24px}.pa.bt-face>.bt-av.k-line svg{width:13px;height:13px}
"""

JS = r"""
(function(){
  if(!sl||!document.body.hasAttribute("data-list"))return;
  var uid=0,watch=null;
  function list(){return [].map.call(sl.querySelectorAll(".bots [data-bot]"),function(a){var n=a.querySelector(".nm");return{id:a.dataset.bot,pane:a.dataset.pid||"",name:n?n.textContent:"",tip:a.title.split("，")[0],el:a.querySelector(".bt-av")}}).filter(function(b){return b.el})}
  function copy(b,mail){  // 来信不带状态：那是它当时发的，旁边另有状态字
    var k=mail?"mail":"head";if(b[k])return b[k];var n=b.el.cloneNode(true);n.querySelectorAll(mail?".n,.bt-moon":".n").forEach(function(x){x.remove()});
    if(mail)n.classList.remove("s-run","s-slp","s-off");return b[k]=n.outerHTML}
  function put(at,b,mail){var h=copy(b,mail);if(at._face===h)return;at._face=h;at.classList.add("bt-face");
    at.innerHTML=h.split("bq-"+b.id).join("bqf"+ ++uid)}  // 编号另起：和左侧重名时，左侧一藏起来这边就没颜色了
  function paint(){
    var bots=list(),me=P&&bots.filter(function(b){return b.pane===P})[0];
    document.querySelectorAll("#main .head .hl,#sw").forEach(function(box){var at=box.querySelector(":scope>.bt-face");
      if(!me){if(at)at.remove();return}
      if(!at){at=document.createElement("span");at.setAttribute("role","img");box.insertBefore(at,box.querySelector(":scope>.dot,:scope>.nm")||box.firstChild)}
      if(at.title!==me.tip){at.title=me.tip;at.setAttribute("aria-label",me.tip)}put(at,me)});  // 状态圆点藏了，状态文字由头像带着
    if(c)c.querySelectorAll(".b.peer.pline").forEach(function(row){var at=row.querySelector(".pa"),w=row.querySelector(".who"),p=row.querySelector(".pp");if(!at||!w)return;
      var n=w.dataset.from,id=p?p.textContent.trim():"",b=bots.filter(function(x){return x.name===n})[0]||id&&bots.filter(function(x){return x.pane===id})[0];if(b)put(at,b,true)})}
  var see=new MutationObserver(paint),top=document.getElementById("sw");see.observe(sl,{childList:true});if(top)see.observe(top,{childList:true});  // 手机顶栏会单独重写，不发 tower-painted
  document.addEventListener("tower-painted",paint);
  mounts.push(function(){if(watch)watch.disconnect();if(c){watch=new MutationObserver(paint);watch.observe(c,{childList:true})}paint()});
  paint();
})();
"""
