package main

import (
	"context"

	"github.com/wailsapp/wails/v2/pkg/menu"

	"tower-lite/internal/core"
)

// 附加功能：自己用的、不想放进仓库的。实现 extra，在 init 里加进 newExtras，源码放主仓库的
// .local/private/desktop-go/，own.sh 接进来，编译时带 -tags own。仓库里一个也没有，不带也照常能用。

type menuPlace int

const (
	afterBall    menuPlace = iota // 「显示」菜单里小球那几行后面，只有 Mac 有
	afterBrowser                  // 浏览器那几行后面
)

type extra interface {
	start()                                                     // 窗口起来了
	menu(place menuPlace, view *menu.Menu)                      // 往「显示」菜单里加几行
	tray() []core.TrayRow                                       // 图标菜单里加几行，在「悬浮小球」后面
	pick(pick string) bool                                      // 菜单里点的那一行归自己就办了，返回 true
	said(say core.PageSay) bool                                 // 网页设置发来的话归自己就办了，返回 true
	switches() string                                           // 一句脚本，告诉网页设置自己的开关现在什么样
	watching() bool                                             // 这会儿要不要读「在等你」
	tick(ctx context.Context, cfg core.Config, w core.Waitlist) // 每几秒一次；开关、地址、上锁变了也会马上来一次
}

// plain 什么都不做；附加功能嵌进去，只写自己要的那几样。
type plain struct{}

func (plain) start()                                           {}
func (plain) menu(menuPlace, *menu.Menu)                       {}
func (plain) tray() []core.TrayRow                             { return nil }
func (plain) pick(string) bool                                 { return false }
func (plain) said(core.PageSay) bool                           { return false }
func (plain) switches() string                                 { return "" }
func (plain) watching() bool                                   { return false }
func (plain) tick(context.Context, core.Config, core.Waitlist) {}

var (
	newExtras     []func(*App) extra
	extraCommands = map[string]func() int{} // 程序带着这个参数启动，就只干这一件，返回退出码
	extraPIDs     []func() int              // 和主窗口是同一个程序、但不算主窗口的那些进程
)
