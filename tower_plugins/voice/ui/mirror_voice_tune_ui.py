"""声音大小、说话快慢：用户嘴上说一声就改，快慢在语音设置里也能拖；每台设备自己记着，合成时带上。"""
import json

from tower_plugins.voice.talk.voice_tune import RANGE

LOW, HIGH = RANGE['pace']
ROW = (f'<div class="row"><span>语速</span><input id="pace" type="range" min="{LOW}" max="{HIGH}" step="5" value="0" aria-label="语速"><b id="paceNote">正常</b>'
       '<small id="paceHint">下一句生效，也能说「慢一点」</small><button id="paceBack">恢复正常</button></div>')
# 只有语音页有这条；嘴上说「慢一点」也会变，每次刷新照记着的画
PANEL_JS = r'''
const paceBar=byId('pace');
function showPace(){
 const now=manner().pace||0,words=now?(now>0?'快 ':'慢 ')+Math.abs(now)+'%':'正常';
 paceBar.value=now;paceBar.setAttribute('aria-valuetext',words);byId('paceNote').textContent=words;byId('paceBack').disabled=!now;
}
paceBar.oninput=()=>{remember('pace',Number(paceBar.value));showPace()};
byId('paceBack').onclick=()=>{remember('pace',0);showPace()};
'''

JS = 'const SPAN='+json.dumps(RANGE)+r''';
const manner=()=>Object.fromEntries(Object.keys(SPAN).map(key=>[key,Number(recall(key))||0]).filter(([,value])=>value));      // 没调过的不带
// 返回有没有真的变：已经到头了要换句话说。什么都没带是恢复正常
function retune(change){
 const now=manner(),keys=Object.keys(change);if(!keys.length){for(const key in SPAN)remember(key,0);return true}
 return keys.map(key=>{const [low,high]=SPAN[key],value=Math.max(low,Math.min(high,(now[key]||0)+change[key]));if(value===(now[key]||0))return false;remember(key,value);return true}).some(Boolean);
}
// 它念的时候只附和一声，不是要打断：接着念。它在问话、或有事等着点头时，「好」「对」是回答；拿不准就当回答
const ASKS=/[？?]|要不要|[行好对能可是]不[行好对能可是]|你来?定(?:吧|$|[。，,；;])|说一声|[行好]的话|[可同][以意]的话|确认(?:一下|吗)|发给哪|哪(?:个|一[个条家])|(?:行|对|可以|发|好)吗/;
// 念到哪了：到正念的这一句为止，后面的问题用户还没听到
const uttered=()=>{if(!player)return '';const near=Math.round(saying.length*(player.currentTime/player.duration||0))+4,end=saying.slice(near).search(/[。！!？?]/);return end<0?saying:saying.slice(0,near+end+1)};
const nodding=text=>!waiting&&!ASKS.test(uttered())&&/^(?:嗯|哦|噢|喔|好的?|对|是的?|ok)(?:嗯|哦|好的?|对|是的?|[\s，,。.！!~])*$/i.test(text.trim());
'''
