package main

import (
	"slices"
	"strings"

	wruntime "github.com/wailsapp/wails/v2/pkg/runtime"

	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

// 菜单栏图标点开后的那张菜单：有哪几行，点了做什么。

// trayPick 处理图标菜单里点的那一行。
func (a *App) trayPick(pick string) {
	switch pick {
	case webpatch.TrayShow:
		a.secondLaunch()
	case webpatch.TrayHide:
		a.setTray(false)
	case webpatch.TrayFloat:
		a.floatSession()
	case webpatch.BallHide:
		a.setBall(false)
	case webpatch.TrayRefresh:
		a.companion.poke()
	case webpatch.TrayBall:
		a.setBall(!a.isOn(&a.ball))
	case webpatch.TrayQuit:
		wruntime.Quit(a.ctx)
	default:
		if hub, ok := strings.CutPrefix(pick, core.TrayHubs); ok {
			a.setTrayHub(hub)
		} else if !slices.ContainsFunc(a.extras, func(one extra) bool { return one.pick(pick) }) {
			a.open(pick)
		}
	}
}

func (a *App) isOn(what *bool) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	return *what
}

// setTrayHub 换清单看哪一类，下次打开还是它。
func (a *App) setTrayHub(hub string) {
	if !slices.ContainsFunc(core.Hubs, func(one core.Hub) bool { return one.Key == hub }) {
		return
	}
	a.mu.Lock()
	a.trayHub = hub
	a.mu.Unlock()
	a.saved(a.updateSettings(func(s *core.Settings) { s.TrayHub = hub }))
	a.companion.poke()
}

// trayRows 是图标点开后的整张菜单：上面是清单，下面是常用的几项。
func (a *App) trayRows(w core.Waitlist, online bool) []core.TrayRow {
	a.mu.Lock()
	hub, ball, locked := a.trayHub, a.ball, a.locked
	a.mu.Unlock()
	if locked {
		return []core.TrayRow{{Label: "Tower 已上锁"}, {}, {Label: "打开 Tower", Path: webpatch.TrayShow}, {Label: "退出 Tower", Path: webpatch.TrayQuit}}
	}
	rows := append(core.TrayRows(w, online, hub),
		core.TrayRow{}, core.TrayRow{Label: "打开 Tower", Path: webpatch.TrayShow},
		core.TrayRow{Label: "当前会话放进浮窗", Path: webpatch.TrayFloat},
		core.TrayRow{Label: "刷新", Path: webpatch.TrayRefresh},
		core.TrayRow{}, core.TrayRow{Label: "悬浮小球", Path: webpatch.TrayBall, On: ball})
	for _, one := range a.extras {
		rows = append(rows, one.tray()...)
	}
	return append(rows,
		core.TrayRow{}, core.TrayRow{Label: "隐藏这个图标", Path: webpatch.TrayHide},
		core.TrayRow{Label: "退出 Tower", Path: webpatch.TrayQuit})
}
