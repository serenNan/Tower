// Package webpatch 补上 Wails v2 在 Mac 网页窗口里没做的几件事：
// 外链交给系统浏览器、下载落到「下载」文件夹、服务断开时回启动页、网页进程被系统回收后重开。
// 另外放几样 Wails 没有的：菜单栏图标、悬浮小球、会话浮窗，以及只在虚拟屏上开窗的测试模式。
// Windows 的 WebView2 自带新窗口和下载，不用补。
package webpatch

import (
	"time"

	"tower-lite/internal/core"
)

// Hooks 是补丁要问窗口壳的几件事。
type Hooks struct {
	Decide       func(url string, mainFrame, newWindow bool) core.NavAction
	DownloadPath func(name string) string
	LoadFailed   func(url, reason string)
	Crashed      func() (reload bool)                 // 网页进程没了；返回 false 表示别再重开，回启动页
	TrayPick     func(pick string)                    // 图标、小球的菜单里点了什么：下面几个、core 里 # 开头的，或者页面路径
	Visited      func(path string)                    // 主窗口换到了哪一页；不是 Tower 的页面时是空的
	Said         func(raw string)                     // 网页设置里那几块发来的话
	Dropped      func(page string, files []string)    // 用户往网页里拖了文件
	DropAsked    func(which int, page, raw string)    // 网页读不了拖进来的文件，来找外壳
	CameBack     func(away time.Duration) (lock bool) // 切回 Tower 了，离开了这么久
	Unlocked     func()
	Moved        func(place *core.Place) // 小球被拖到了新位置；空的是放回原处
}

const (
	TrayShow  = "#show"
	TrayHide  = "#hide"
	TrayQuit  = "#quit"
	BallHide  = "#ball-hide"
	TrayFloat = "#float" // 把当前会话放进浮窗

	TrayRefresh = "#refresh"
	TrayBall    = "#ball" // 开着就关，关着就开
)

// RunPage 的第一个参数。
const (
	MainPage  = 0
	FloatPage = 1
)
