package main

import "github.com/wailsapp/wails/v2/pkg/menu"

// 内置浏览器在 Windows 上还没做。
type lite struct{}

func (a *App) setupBrowser() {}

func (a *App) startBrowser() {}

func (a *App) visited(string) {}

func (a *App) reloadBrowser() bool { return false }

func browserMenu(*App, *menu.Menu) {}
