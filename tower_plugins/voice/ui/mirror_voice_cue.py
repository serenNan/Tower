"""说完那一声提示音：告诉用户「听到了、去办了」。声音用电话那边用户选定的同一个文件，换文件两边一起换。"""
import os
from pathlib import Path

JS = r'''
const cue=byId('cue'),chimes={};let nativeCue=false;      // nativeCue：App 能自己放，不和它的麦克风抢
const readyChime=(name='')=>chimes[name]||=fetch('/voice/cue'+(name&&'?name='+name)).then(res=>res.ok?res.blob():null).catch(()=>chimes[name]=null);
// name='wake'：叫到小克那一声，和说完那声不一样
async function ring(name){
 if(!cue.checked)return;
 const since=Date.now(),blob=await readyChime(name);if(!blob||Date.now()-since>1500)return;      // 取得太慢就算了，别响在回答中间
 if(nativeCue)return NATIVE.postMessage({op:'cue',audio:base64(new Uint8Array(await blob.arrayBuffer()))}).catch(()=>{});
 const one=new Audio(URL.createObjectURL(blob));one.volume=.6;one.onended=()=>URL.revokeObjectURL(one.src);one.play()?.catch(()=>{});
}
cue.onchange=()=>{remember('cue',cue.checked?'1':'0');if(cue.checked)ring()};
'''


def sound(name=''):
    """提示音文件的内容；没有就返回 None，页面照常只是不响。"""
    path = Path(os.getenv('TOWER_VOICE_CUE') or Path.home()/'.config/clawd-tg'/('wake.wav' if name == 'wake' else 'filler.wav'))
    return path.read_bytes() if path.is_file() and path.stat().st_size < 1_000_000 else None
