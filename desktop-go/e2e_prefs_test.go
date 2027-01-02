//go:build darwin && e2e

package main

import (
	"strings"
	"testing"
)

// 上锁：启动就盖住；取消了还盖着，再点才放开；离开久了又锁。
func TestMacLock(t *testing.T) {
	d := &demo{settings: `{"lock":true}`, script: `var tell=function(a,b){webkit.messageHandlers.towerTestPanel.postMessage([a,b])},wait=function(n){return new Promise(function(r){setTimeout(r,n)})};
if(location.pathname==="/s")location.href="/s/w1%3Ap5";else(async function(){await wait(800);tell("menu","开关浏览器");await wait(1200);tell("lock","0");await wait(900);for(var i=0;i<30&&document.visibilityState!=="visible";i++)await wait(100);fetch("/seen?"+document.visibilityState);tell("lock","100");tell("lock","400");await wait(900);tell("lock","0")})()`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "一启动就盖住，锁着时打开浏览器面板也盖得住", func() bool {
		return strings.Contains(logs(), "浏览器面板 1") && strings.Contains(logs(), "盖着: 1，网页藏着: 1")
	})
	waitFor(t, "头一次取消", func() bool { return strings.Contains(logs(), "解锁: 0") })
	waitFor(t, "再点就开", func() bool { return strings.Contains(logs(), "解锁: 1") && d.count("/seen?visible") == 1 })
	waitFor(t, "离开久了又锁、又解", func() bool { return strings.Count(logs(), "解锁: 1") == 2 })
}

// 菜单里打开设置，关掉后回到原来那一页。
func TestMacPrefsReturn(t *testing.T) {
	d := &demo{script: `if(location.pathname==="/s")location.href="/s/w1%3Ap5";else if(!sessionStorage.once){sessionStorage.once=1;setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["menu","设置…"])},600)}`}
	_, logs := launch(t, d, "TOWER_LITE_TEST_PREFS=1")
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "设置页里有地址", func() bool { return strings.Contains(logs(), "设置页: 设置 1 http://127.0.0.1:") })
	waitFor(t, "取消后回到原来那个会话", func() bool { return d.count("/s/w1%3Ap5") == 2 })
}

// 清除令牌后，网页手里不能还留着能过关的小票。
func TestMacTokenForgotten(t *testing.T) {
	d := &demo{script: `setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["token",""])},600)`}
	_, logs := launch(t, d)
	waitFor(t, "给过一张", func() bool { return strings.Contains(logs(), "小票给了: 1") })
	waitFor(t, "收回了", func() bool { return strings.Contains(logs(), "小票收回后: 0") })
}
