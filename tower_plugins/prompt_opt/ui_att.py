"""ui_att.py — 待发附件采集与轻量化压缩（拼入 prompt_opt/ui.py 闭包，读取同闭包 atts，不改动核心附件模块）。"""

ATT_HELPER_JS = r"""
var PO_MAX_ATT=8,PO_MAX_IMG=3,PO_MAX_TXT=3,PO_IMG_DIM=768,PO_IMG_MAX_B64=360000,PO_TXT_BYTES=4096,PO_TXT_CHARS=1500;
var PO_TXT_EXT_RE=/\.(txt|md|markdown|py|js|mjs|cjs|ts|tsx|jsx|json|yaml|yml|toml|ini|cfg|conf|sh|zsh|bash|css|scss|less|html|htm|xml|csv|tsv|log|sql|go|rs|java|c|cc|cpp|h|hpp|rb|php|swift|kt|vue|svelte)$/i;

function poAttList(){
  return (typeof atts!=="undefined"&&Array.isArray(atts))?atts:[];
}
function poAttCount(){
  return poAttList().length;
}
function poAttSig(){
  var list=poAttList();
  if(!list.length)return "";
  var parts=[];
  for(var i=0;i<list.length;i++){
    var a=list[i],af=a&&a.f;
    parts.push((af&&af.name||"")+":"+(af&&af.size||0)+":"+(af&&af.type||"")+":"+(a&&a.rev||0));
  }
  return parts.join("|");
}
function poIsImgFile(file){
  if(!file)return false;
  return /^image\//i.test(file.type||"")||/\.(png|jpe?g|webp|gif)$/i.test(file.name||"");
}
function poIsTxtFile(file){
  if(!file||!file.size||file.size>2097152)return false;
  if(/^text\/|^application\/(json|xml|javascript|x-yaml|toml)/i.test(file.type||""))return true;
  return PO_TXT_EXT_RE.test(file.name||"");
}
function poShrinkImg(a){
  return new Promise(function(resolve){
    if(!a||!a.f||a.bad||typeof Image==="undefined"||typeof document==="undefined"){resolve("");return}
    var src=a.url||"",ownUrl=false;
    if(!src&&typeof URL!=="undefined"&&URL.createObjectURL){
      try{src=URL.createObjectURL(a.f);ownUrl=true}catch(e){resolve("");return}
    }
    if(!src){resolve("");return}
    var done=false;
    function finish(val){
      if(done)return;
      done=true;
      if(ownUrl){try{URL.revokeObjectURL(src)}catch(e){}}
      resolve(val||"");
    }
    var im=new Image();
    var timer=setTimeout(function(){finish("")},3000);
    im.onload=function(){
      clearTimeout(timer);
      try{
        var w=im.naturalWidth||im.width||0,h=im.naturalHeight||im.height||0;
        if(!w||!h){finish("");return}
        var scale=Math.min(1,PO_IMG_DIM/Math.max(w,h));
        var cw=Math.max(1,Math.round(w*scale)),ch=Math.max(1,Math.round(h*scale));
        var cv=document.createElement("canvas");cv.width=cw;cv.height=ch;
        var ctx=cv.getContext("2d");
        if(!ctx){finish("");return}
        ctx.fillStyle="#ffffff";ctx.fillRect(0,0,cw,ch);
        ctx.drawImage(im,0,0,cw,ch);
        var url=cv.toDataURL("image/jpeg",0.68);
        if(url.length>PO_IMG_MAX_B64)url=cv.toDataURL("image/jpeg",0.48);
        finish(url.length<=PO_IMG_MAX_B64?url:"");
      }catch(e){finish("")}
    };
    im.onerror=function(){clearTimeout(timer);finish("")};
    im.src=src;
  });
}
function poReadTxtSnippet(file){
  if(!file||!file.slice)return Promise.resolve("");
  try{
    var slice=file.slice(0,PO_TXT_BYTES);
    var p=typeof slice.text==="function"
      ?slice.text()
      :new Promise(function(ok,no){
        if(typeof FileReader==="undefined"){ok("");return}
        var r=new FileReader();r.onload=function(){ok(String(r.result||""))};r.onerror=function(){no(r.error)};r.readAsText(slice);
      });
    return Promise.resolve(p).then(function(txt){
      if(!txt||txt.indexOf("\x00")>=0)return "";
      return String(txt).trim().slice(0,PO_TXT_CHARS);
    }).catch(function(){return ""});
  }catch(e){return Promise.resolve("")}
}
function poCollectAttachments(){
  var list=poAttList().slice(0,PO_MAX_ATT);
  if(!list.length)return Promise.resolve([]);
  var imgLeft=PO_MAX_IMG,txtLeft=PO_MAX_TXT;
  var jobs=list.map(function(a){
    var af=a&&a.f;
    if(!af)return Promise.resolve(null);
    var isImg=poIsImgFile(af),isTxt=!isImg&&poIsTxtFile(af);
    var meta={name:String(af.name||"附件").slice(0,120),kind:isImg?"image":(isTxt?"text":"file"),mime:String(af.type||"").slice(0,64),size:Number(af.size||0)||0};
    if(isImg&&!a.bad&&imgLeft>0){
      imgLeft--;
      return poShrinkImg(a).then(function(u){if(u)meta.data_url=u;return meta});
    }
    if(isTxt&&!a.bad&&txtLeft>0){
      txtLeft--;
      return poReadTxtSnippet(af).then(function(s){if(s)meta.snippet=s;return meta});
    }
    return Promise.resolve(meta);
  });
  return Promise.all(jobs).then(function(items){return items.filter(Boolean)});
}
"""
