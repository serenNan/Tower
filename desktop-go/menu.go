package main

import (
	"encoding/json"
	"runtime"

	"github.com/wailsapp/wails/v2/pkg/menu"
	"github.com/wailsapp/wails/v2/pkg/menu/keys"
)

func buildMenu(app *App) *menu.Menu {
	m := menu.NewMenu()
	if runtime.GOOS == "darwin" {
		m.Append(menu.AppMenu())
	}
	m.Append(menu.EditMenu()) // 没有它，⌘C/⌘V/⌘A/⌘Z 在网页里都不灵
	view := m.AddSubmenu("显示")
	view.AddText("会话列表", keys.Combo("h", keys.CmdOrCtrlKey, keys.ShiftKey), func(*menu.CallbackData) { app.goHome() })
	view.AddText("刷新", keys.CmdOrCtrl("r"), func(*menu.CallbackData) { app.reload() })
	view.AddSeparator()
	app.notifyItem = view.AddCheckbox("系统通知", app.notify, nil, func(d *menu.CallbackData) { app.setNotify(d.MenuItem.Checked) })
	if runtime.GOOS == "darwin" {
		app.trayItem = view.AddCheckbox("菜单栏图标", app.tray, nil, func(d *menu.CallbackData) { app.setTray(d.MenuItem.Checked) })
	}
	if runtime.GOOS == "darwin" {
		app.ballItem = view.AddCheckbox("悬浮小球", app.ball, nil, func(d *menu.CallbackData) { app.setBall(d.MenuItem.Checked) })
		view.AddCheckbox("小球跟着音乐动", app.music, nil, func(d *menu.CallbackData) { app.setBallMusic(d.MenuItem.Checked) })
		view.AddCheckbox("小球挡住东西时让开", app.dodge, nil, func(d *menu.CallbackData) { app.setBallDodge(d.MenuItem.Checked) })
		app.extraMenu(afterBall, view)
		view.AddSeparator()
		view.AddText("把当前会话放进浮窗", keys.Combo("o", keys.CmdOrCtrlKey, keys.ShiftKey), func(*menu.CallbackData) { app.floatSession() })
	}
	browserMenu(app, view)
	app.extraMenu(afterBrowser, view)
	view.AddSeparator()
	view.AddText("设置…", keys.CmdOrCtrl(","), func(*menu.CallbackData) { go app.openPrefs() })
	if runtime.GOOS == "darwin" {
		m.Append(menu.WindowMenu())
	}
	return m
}

func (a *App) extraMenu(place menuPlace, view *menu.Menu) {
	for _, one := range a.extras {
		one.menu(place, view)
	}
}

func quoteJS(s string) string {
	raw, _ := json.Marshal(s) // 字符串不会编码失败
	return string(raw)
}
