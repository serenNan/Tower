package main

import (
	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

// 浮在主窗口外面的两样：语音小球、会话浮窗。窗口本身在 internal/webpatch，这里管开关和记住。

func (a *App) setBall(on bool) {
	a.mu.Lock()
	a.ball = on
	server := a.cfg.ServerURL
	a.mu.Unlock()
	a.saved(a.updateSettings(func(s *core.Settings) { s.Ball = &on }))
	a.check(a.ballItem, on) // 从小球自己的菜单里关的，顶部菜单的勾也要去掉
	webpatch.ShowBall(on, server, core.LoadSettings(a.dir).BallPlace)
	a.companion.poke()
}

// setBallMusic、setBallDodge 是小球的两个小开关。
func (a *App) setBallMusic(on bool) {
	webpatch.SetBallMusic(on)
	a.saved(a.updateSettings(func(s *core.Settings) { s.BallMusic = &on }))
}

func (a *App) setBallDodge(on bool) {
	webpatch.SetBallDodge(on)
	a.saved(a.updateSettings(func(s *core.Settings) { s.BallDodge = &on }))
}

// moved 记住小球被拖到了哪儿。
func (a *App) moved(place *core.Place) {
	a.saved(a.updateSettings(func(s *core.Settings) { s.BallPlace = place }))
}

// floatSession 把主窗口正看着的会话放进浮窗；没开着会话就说一声。
func (a *App) floatSession() {
	if pane := core.SessionPane(webpatch.PagePath()); pane != "" {
		webpatch.ShowSession(a.config().ServerURL + "/s/" + pane)
		return
	}
	a.secondLaunch()
	a.tell("先打开一个会话", "在左边点开一个会话，再把它放进浮窗。")
}
