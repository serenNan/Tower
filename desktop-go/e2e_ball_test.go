//go:build darwin && e2e

package main

import (
	"strings"
	"testing"
)

// 假的小球网页：把外壳告诉它的话都记下来。
const ballEar = `document.body.innerHTML='<div style="position:fixed;left:50%;top:50%;width:44px;height:44px;background:#d55;border-radius:50%"></div>';
var say=function(m){webkit.messageHandlers.towerBall.postMessage(m)},big=0;
window.__tnFloat={move:function(){},leave:function(){},beat:function(v){if(v>.5&&!big){big=1;fetch("/beat?big")}if(v>0&&v<.5&&big===1){big=2;fetch("/beat?small")}}};
say({op:"ready",ball:44});`

// 放歌：网页收到大小，音符飘出来；关了开关就不再飘。
func TestMacBallMusic(t *testing.T) {
	d := &demo{ball: ballEar, script: `setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["music",""])},1500)`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "网页里的球跟着动", func() bool { return d.count("/beat?big") == 1 })
	waitFor(t, "音符飘出来，点得穿", func() bool { return strings.Contains(logs(), "音符飘出来了，点得穿: 1") })
}

func TestMacBallMusicOff(t *testing.T) {
	d := &demo{ball: ballEar, settings: `{"ballMusic":false}`, script: `setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["music",""]);setTimeout(function(){fetch("/done")},2600)},1500)`}
	_, logs := launch(t, d)
	waitFor(t, "放完了", func() bool { return d.count("/done") == 1 })
	if d.count("/beat?big") != 0 || strings.Contains(logs(), "音符") {
		t.Error("关着不该动", logs())
	}
}

// 挡住按钮就滑开，鼠标走了再滑回来；让开的地方不记成新位置。
func TestMacBallDodge(t *testing.T) {
	d := &demo{ball: ballEar, script: `setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["dodge",""])},1500)`}
	home, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs())
		}
	}()
	spots := func() (all []string) {
		for _, line := range strings.Split(logs(), "\n") {
			if _, rest, ok := strings.Cut(line, "球心 "); ok {
				if at := strings.Fields(rest)[0]; len(all) == 0 || all[len(all)-1] != at {
					all = append(all, at)
				}
			}
		}
		return all
	}
	waitFor(t, "让开又回来", func() bool { s := spots(); return len(s) == 3 && s[0] == s[2] })
	if strings.Contains(settings(home), "ballPlace") {
		t.Error("让开不算用户挪了位置")
	}
}

// 球外透明的地方点得到下面，球上照样接得住。
func TestMacBallClickThrough(t *testing.T) {
	d := &demo{ball: ballEar, script: `setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["touch",""])},2000)`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs())
		}
	}()
	waitFor(t, "只有球上算它的", func() bool {
		return strings.Contains(logs(), "角上: 0 球上: 1 再到角上: 0 走远: 0 还穿着: 0")
	})
}

// 进语音页，小球放大着飞到中间；出来再缩着飞回去。
func TestMacBallFlight(t *testing.T) {
	d := &demo{ball: ballEar, script: `document.body.insertAdjacentHTML("beforeend","<tower-voice>球</tower-voice>");var root=document.documentElement;
window.__tnBall={veil:function(on){this.veiled=on;fetch("/veil?"+on+location.pathname)},layoutReady:true};
if(location.pathname==="/voice"){document.body.innerHTML='<style>*{margin:0}</style><div id="orb" style="position:fixed;left:200px;top:200px;width:200px;height:200px"><div id="ball" style="width:180px;height:180px;background:#5a5;border-radius:50%"></div></div>';
fetch("/expect?"+!!sessionStorage.getItem("tower.voice.fly"));__tnBall.veil(true);setTimeout(function(){location.href="/s?back"},2200)}
else if(!location.search)setTimeout(function(){location.href="/voice"},1500);
else setTimeout(function(){fetch("/inner?"+getComputedStyle(document.querySelector("tower-voice")).visibility)},1500)`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "先跟新页面打招呼", func() bool { return d.count("/expect?true") == 1 })
	waitFor(t, "飞进去，落地才露出大球", func() bool { return strings.Count(logs(), "Tower 小球飞") >= 1 && d.count("/veil?false/voice") >= 1 })
	waitFor(t, "飞回来", func() bool { return strings.Count(logs(), "Tower 小球飞") == 2 })
	waitFor(t, "回来后页面里那颗藏着", func() bool { return d.count("/inner?hidden") == 1 })
}
