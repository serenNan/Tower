"""主窗口和会话浮窗各开着一页同一个会话：一边打的字，另一边跟着变，免得发两遍或丢半句。"""

JS = r"""
(function(){
  if(typeof BroadcastChannel==='undefined'||!/TowerLite\//.test(navigator.userAgent))return;
  const line=new BroadcastChannel('tower-draft');
  const box=()=>P&&t&&t.isConnected?t:null;
  function tell(){
    line.postMessage({key:dk(),text:t.value});
  }
  document.addEventListener('input',e=>{if(box()&&e.target===t&&!e.isComposing)tell()});
  document.addEventListener('compositionend',e=>{if(box()&&e.target===t)setTimeout(()=>{if(box())tell()})});
  document.addEventListener('submit',e=>{if(e.target===f&&t.value)setTimeout(()=>{if(box())tell()})},true);      // 要赶在页面清空输入框之前看；空着按回车不算发
  line.onmessage=e=>{
    const got=e.data||{};
    if(!box()||got.key!==dk())return;
    if(got.ask){if(t.value)tell();return}
    if(typeof got.text!=='string'||got.text===t.value||document.hasFocus()&&document.activeElement===t)return;
    t.value=got.text;
    try{got.text?sessionStorage.setItem(got.key,got.text):sessionStorage.removeItem(got.key)}catch(x){}
    grow();ready();
  };
  mounts.push(()=>{if(box()&&!t.value)line.postMessage({key:dk(),ask:true})});
})();
"""
