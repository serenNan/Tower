"""番茄钟纯状态机（JS 字符串，无 DOM、无 IO、无 Timer）：输入 state + 事件 + now → 新 state。
单独拆出来是为了能用 node 直接跑单测（tests/test_mirror_ui_pomodoro.py），
主模块 mirror_ui_pomodoro.py 把它拼进 <head>，浏览器和 node 看到的是同一份逻辑。
约定：时间由外部传进来的 Date.now() 推进，睡眠恢复后 next tick 自然补时；
休息中途跳过 → 回工作相位但停住（running=false，等用户点开始）；
休息自然归零 → 停在休息相位的 done 态（遮罩不退，只认 next=下一轮开始计时 / hold=暂停停在工作相位），选完才回工作；
跨过 0 时只切一次相位，超出部分丢弃（不级联），与原 Swift 版 PomodoroEngine 一致。"""

CORE_JS = r'''(function(root){
var DW=25,DR=5,DI=5,MW=[1,90],MR=[1,30],MI=[3,60];
function num(v,lo,hi,d){v=Math.round(+v);return isNaN(v)?d:Math.min(hi,Math.max(lo,v))}
function cfg(c){c=c||{};return{work:num(c.work,MW[0],MW[1],DW),rest:num(c.rest,MR[0],MR[1],DR),idle:num(c.idle,MI[0],MI[1],DI)}}
function dur(s,ph){return (ph==='rest'?s.cfg.rest:s.cfg.work)*60}
function init(c){var k=cfg(c);return{phase:'work',cfg:k,remain:k.work*60,running:false,deadline:null,rounds:0,stamp:0,awake:false,awakeUntil:null,pending:null,done:false}}
function left(s,now){if(!s.running||s.deadline===null)return Math.max(0,Math.round(s.remain));return Math.max(0,Math.ceil((s.deadline-now)/1000))}
function fmt(n){n=Math.max(0,Math.round(+n||0));var m=Math.floor(n/60),x=n%60;return (m<10?'0':'')+m+':'+(x<10?'0':'')+x}
function copy(s){var k={},p;for(p in s){if(Object.prototype.hasOwnProperty.call(s,p))k[p]=s[p]}return k}
// 落盘前把版本号 +1：多标签同时写时，谁的版本号高谁的内容算数。
function stamp(s){s.stamp=Math.max(0,Math.round(+s.stamp||0))+1;return s}
// 回读磁盘：谁先进听谁的。同一 deadline 两个标签都算出 rest 时，两边轮数一样，并下去仍然只 +1 轮。
function reconcile(mine,disk){
  if(!disk||typeof disk!=='object')return mine;
  var ms=+mine.stamp||0,ds=+disk.stamp||0,mr=+mine.rounds||0,dr=+disk.rounds||0;
  if(ds!==ms)return ds>ms?disk:mine;
  // 版本号平手 = 两个标签从同一份各算了一次：轮数多的算先进，轮数也平手就听盘上的。
  if(dr!==mr)return dr>mr?disk:mine;
  // 本地刚算出 done、盘上还是到点前的旧态（同 stamp 同轮数）：必须本地赢，否则 done 落不了盘、每个 tick 反复重算。
  if(!!mine.done!==!!disk.done)return mine.done?mine:disk;
  return disk}
function enter(s,ph,now){if(s.pending){s.cfg=s.pending;s.pending=null}s.phase=ph;s.done=false;s.awake=false;s.awakeUntil=null;s.remain=dur(s,ph);
  if(ph==='rest')s.rounds=s.rounds+1;s.deadline=s.running?now+s.remain*1000:null;return s}
function advance(s,now){if(!s.running||s.deadline===null||now<s.deadline)return s;if(s.phase==='rest'){s=copy(s);s.running=false;s.deadline=null;s.remain=0;s.done=true;s.awake=false;s.awakeUntil=null;return s}return enter(copy(s),'rest',now)}
function expire(s,now){if(s.awake&&s.awakeUntil!==null&&now>=s.awakeUntil){s.awake=false;s.awakeUntil=null}return s}
function reduce(st,ev,now){var s=expire(copy(st),now),t=(ev&&ev.type)||'tick',d;
s=advance(s,now);
if(s.done&&t!=='next'&&t!=='hold'&&t!=='config')return s;
if(t==='start'){if(!s.running&&s.phase==='work'){s.running=true;s.deadline=now+s.remain*1000}}
else if(t==='pause'){if(s.phase!=='rest'&&s.running){s.remain=left(s,now);s.running=false;s.deadline=null}}
else if(t==='toggle'){if(s.phase!=='rest'){if(s.running){s.remain=left(s,now);s.running=false;s.deadline=null}else{s.running=true;s.deadline=now+s.remain*1000}}}
else if(t==='reset'){if(s.pending){s.cfg=s.pending;s.pending=null}s.phase='work';s.remain=s.cfg.work*60;s.running=false;s.deadline=null;s.awake=false;s.awakeUntil=null}
else if(t==='skip'){if(s.phase==='rest'){s=copy(s);s.running=false;s=enter(s,'work',now)}}
else if(t==='next'||t==='hold'){if(s.done){s=copy(s);s.running=t==='next';s=enter(s,'work',now)}}
else if(t==='activity'){if(s.phase==='rest'){s.awake=true;s.awakeUntil=now+s.cfg.idle*1000}}
else if(t==='config'){d=cfg(ev.cfg);if(s.running){s.pending=d}else{var fresh=s.remain===dur(s,s.phase);s.cfg=d;s.pending=null;s.remain=fresh?dur(s,s.phase):Math.min(s.remain,dur(s,s.phase))}}
return s}
function view(s,now){var l=left(s,now),d=dur(s,s.phase);return{left:l,text:fmt(l),phase:s.phase,running:s.running,rounds:s.rounds,
  overlay:s.phase==='rest'&&!s.awake,done:!!s.done,idle:s.cfg.idle,cfg:s.cfg,fraction:d>0?Math.min(1,Math.max(0,l/d)):0}}
function normalize(raw,c){var s=init(c),r=raw;
if(!r||typeof r!=='object')return s;
s.cfg=cfg(r.cfg||c);s.phase=r.phase==='rest'?'rest':'work';s.running=!!r.running;s.rounds=Math.max(0,Math.round(+r.rounds||0));
s.remain=Math.max(0,Math.round(+r.remain||0))||dur(s,s.phase);
s.stamp=Math.max(0,Math.round(+r.stamp||0));
s.deadline=(typeof r.deadline==='number'&&isFinite(r.deadline))?r.deadline:null;
s.awake=!!r.awake;s.awakeUntil=(typeof r.awakeUntil==='number'&&isFinite(r.awakeUntil))?r.awakeUntil:null;
s.pending=r.pending?cfg(r.pending):null;if(!s.running)s.deadline=null;
s.done=!!r.done&&s.phase==='rest'&&!s.running;if(s.done){s.remain=0;s.awake=false;s.awakeUntil=null}return s}
root.PomoCore={config:cfg,initial:init,reduce:reduce,view:view,fmt:fmt,left:left,normalize:normalize,stamp:stamp,reconcile:reconcile,DEF:{work:DW,rest:DR,idle:DI},RANGE:{work:MW,rest:MR,idle:MI}};
})(typeof globalThis!=='undefined'?globalThis:this);'''
