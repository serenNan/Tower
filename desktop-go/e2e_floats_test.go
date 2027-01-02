//go:build darwin && e2e

package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// 小球网页：载好、展开、拖到屏幕右上角外面、要主窗口打开一页，最后点「隐藏」。
const ballDemo = `document.body.innerHTML='<div style="position:fixed;left:50%;top:50%;width:44px;height:44px;background:#d55;border-radius:50%"></div>';
document.documentElement.style.background="none";
var say=function(m){webkit.messageHandlers.towerBall.postMessage(m)},wait=function(n){return new Promise(function(r){setTimeout(r,n)})};
window.__tnFloat={move:function(at){fetch("/moved?"+at.map(function(v){return v.toFixed(2)}).join())},leave:function(){}};
(async function(){say({op:"nonsense"});say({op:"ready",ball:44});await wait(400);
say({op:"box",ball:44,typing:false,menu:false,box:[400,60,300,200]});await wait(400);
say({op:"box",ball:44,typing:false,menu:false});await wait(200);
webkit.messageHandlers.towerTestDrag.postMessage([5000,5000]);await wait(600);
fetch("/mic?"+await navigator.mediaDevices.getUserMedia({audio:true}).then(function(){return 1},function(){return 0}));
say({op:"open",path:"/s/w1%3Ap9"});await wait(1200);
say({op:"reset"});say({op:"box",ball:44,typing:false,menu:false});await wait(600);
webkit.messageHandlers.towerTestDrag.postMessage([5000,5000]);await wait(600);say({op:"hide"})})()`

func TestMacFloatingBall(t *testing.T) {
	// 主窗口里那颗：悬浮的在就藏起来，悬浮的收了又露出来
	d := &demo{ball: ballDemo, script: `document.body.insertAdjacentHTML("beforeend","<tower-voice>球</tower-voice>");var last="";setInterval(function(){
var now=getComputedStyle(document.querySelector("tower-voice")).visibility+(localStorage.getItem("tower.voice.out")||"0");if(now!==last)fetch("/inner?"+(last=now)+location.pathname)},50)`}
	home, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "小球载好", func() bool { return strings.Contains(logs(), "悬浮小球好了") })
	top := func() int { return d.count("/moved?0.50,0.05") + d.count("/moved?0.50,0.06") } // 菜单栏高矮随屏幕变
	waitFor(t, "默认在屏幕上方正中", func() bool { return top() == 1 })
	waitFor(t, "展开时窗口变大", func() bool { return strings.Contains(logs(), "小球窗口 380x") })
	waitFor(t, "拖出屏幕要拉回右上角", func() bool { return d.count("/moved?0.96,0.05") >= 1 })
	waitFor(t, "麦克风给小球", func() bool { return d.count("/mic?1") == 1 })
	waitFor(t, "页面里那颗藏起来", func() bool { return d.count("/inner?hidden1/s") == 1 })
	waitFor(t, "交给主窗口打开", func() bool { return d.count("/s/w1%3Ap9") == 1 })
	waitFor(t, "放回原处时紧接着又摆一次，网页也要知道球在哪", func() bool { return top() == 2 })
	waitFor(t, "隐藏后页面里那颗露出来", func() bool { return d.count("/inner?visible0/s/w1%3Ap9") >= 1 })
	for _, want := range []string{`"ball": false`, `"ballPlace"`} {
		waitFor(t, "记住 "+want, func() bool { return strings.Contains(settings(home), want) })
	}
}

func saveSettings(t *testing.T, home, text string) {
	t.Helper()
	dir := filepath.Join(home, "Library", "Application Support", "TowerLite")
	if text == "" {
		return
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "settings.json"), []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
}

func settings(home string) string {
	files, _ := filepath.Glob(filepath.Join(home, "Library", "Application Support", "*", "*.json"))
	var all []byte
	for _, f := range files {
		raw, _ := os.ReadFile(f)
		all = append(all, raw...)
	}
	return string(all)
}

// 小球那一页没有（插件关了）：不出小窗，页面里那颗照常。
func TestMacBallMissing(t *testing.T) {
	d := &demo{script: `document.body.insertAdjacentHTML("beforeend","<tower-voice>球</tower-voice>");setTimeout(function(){fetch("/inner?"+getComputedStyle(document.querySelector("tower-voice")).visibility)},1500)`}
	_, logs := launch(t, d)
	waitFor(t, "说明没载成", func() bool { return strings.Contains(logs(), "没载成，每 10 秒再试: HTTP 404") })
	waitFor(t, "页面里那颗还在", func() bool { return d.count("/inner?visible") == 1 })
}

// 网页打开了却一直没好（脚本坏了）：页面里那颗不能一直藏着。
func TestMacBallNeverReady(t *testing.T) {
	d := &demo{ball: `throw new Error("坏了")`, script: `document.body.insertAdjacentHTML("beforeend","<tower-voice>球</tower-voice>");
var last="";setInterval(function(){var now=getComputedStyle(document.querySelector("tower-voice")).visibility;if(now!==last)fetch("/inner?"+(last=now))},50)`}
	_, logs := launch(t, d)
	waitFor(t, "说明没载成", func() bool {
		return strings.Contains(logs(), "没载成，每 10 秒再试: 网页打开了但一直没准备好")
	})
	waitFor(t, "页面里那颗露出来", func() bool { return d.count("/inner?visible") >= 1 })
}

// 小球好过一次，网页自己刷新后坏了，也要让页面里那颗顶上。
func TestMacBallBreaksOnReload(t *testing.T) {
	d := &demo{ball: `if(sessionStorage.once)throw new Error("坏了");sessionStorage.once=1;webkit.messageHandlers.towerBall.postMessage({op:"ready",ball:44});setTimeout(function(){location.reload()},1500)`,
		script: `document.body.insertAdjacentHTML("beforeend","<tower-voice>球</tower-voice>");var n=0,last="";setInterval(function(){
var now=getComputedStyle(document.querySelector("tower-voice")).visibility;if(now!==last)fetch("/inner?"+(++n)+(last=now))},50)`}
	_, logs := launch(t, d)
	waitFor(t, "先是好的，页面里那颗藏着", func() bool { return strings.Contains(logs(), "悬浮小球好了") && d.count("/inner?1hidden") == 1 })
	waitFor(t, "刷新后坏了就露出来", func() bool { return d.count("/inner?2visible") == 1 })
}

func TestMacSessionFloat(t *testing.T) {
	d := &demo{script: `if(location.pathname==="/s")location.href="/s/w1%3Ap5";else if(window.webkit&&webkit.messageHandlers.towerTestPick)setTimeout(function(){webkit.messageHandlers.towerTestPick.postMessage("#float")},500);
else fetch("/float?"+innerWidth+location.pathname)`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "浮窗里是同一个会话", func() bool { return d.count("/float?460/s/w1%3Ap5") == 1 })
	waitFor(t, "窗口开着", func() bool { return strings.Contains(logs(), "会话浮窗开着: 1") })
	time.Sleep(300 * time.Millisecond)
	if strings.Contains(logs(), "虚拟屏") {
		t.Error(logs())
	}
}

// 没开着会话就放浮窗：说一声，不开空窗。测试时这句话不能弹到用户屏上。
func TestMacSessionFloatNeedsSession(t *testing.T) {
	d := &demo{script: `setTimeout(function(){webkit.messageHandlers.towerTestPick.postMessage("#float")},500)`}
	_, logs := launch(t, d)
	waitFor(t, "只记日志不弹框", func() bool { return strings.Contains(logs(), "测试，不弹框: 先打开一个会话") })
	if strings.Contains(logs(), "会话浮窗开着") {
		t.Error("不该开空窗")
	}
}
