"""SID 就绪状态变化复用既有软切；无新增轮询。"""
CSS = """@media(max-width:600px){
.sublist .identity-pending .tx{flex-direction:column;gap:0;overflow:hidden}
.sublist .identity-pending .nm{overflow:hidden;text-overflow:ellipsis;max-width:100%}
.sublist .identity-pending .sm{white-space:normal;max-width:100%}
}"""

JS = r'''
var identitySwitching=false;
mounts.push(function(){identitySwitching=false});
hooks.push(function(d){
  if(!c||!c.dataset||typeof d.identity_pending!=="boolean"||identitySwitching)return;
  var pending=c.dataset.identityPending==="1";
  if(pending!==d.identity_pending){identitySwitching=true;go("/s/"+encodeURIComponent(P),false,null)}
});
'''
