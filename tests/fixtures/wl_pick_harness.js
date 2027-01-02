// wlPicks / wlOverTag 的行为夹具：只造这俩函数用到的全局（WLW + .wrec a.wrn 列表 + wlOver/wlHub/WLTAG），
// 函数正文由用例从真实 wl.CORE 里切出来 eval，不另写一份实现。
var WLW={_a:[]};
WLW.querySelectorAll=function(sel){
 if(sel.indexOf("a.wrn")<0)return [];
 return WLW._a;
};
var wlHub="all",wlOver={},WLTAG={"urgent":0,"normal":1,"later":2},NOW=1000;
Date.now=function(){return NOW};
function mkrow(hub,tag,pane){return {dataset:{hub:hub,tag:tag,pane:pane},hidden:false}}
function rows(defs){WLW._a=defs.map(function(d){return mkrow(d[0],d[1],d[2])})}
