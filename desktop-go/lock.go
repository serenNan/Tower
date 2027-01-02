package main

import (
	"errors"
	"time"

	"tower-lite/internal/webpatch"
)

const awayMost = 5 * time.Minute

var errNoPassword = errors.New("这台电脑没设登录密码，锁不上")

// cameBack 在切回 Tower 时问：离开得够久就要锁。
func (a *App) cameBack(away time.Duration) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.lockOn && away > awayMost {
		a.locked = true
		a.companion.poke() // 图标和附加功能的菜单里有会话名，马上收掉
	}
	return a.locked
}

// lockAtStart：开着上锁时，一启动先盖住。
func (a *App) lockAtStart() {
	a.mu.Lock()
	on := a.lockOn && webpatch.CanLock()
	a.locked = on
	a.mu.Unlock()
	if on {
		webpatch.Lock()
	}
}

func (a *App) unlocked() {
	a.mu.Lock()
	a.locked = false
	a.mu.Unlock()
	a.companion.poke()
}
