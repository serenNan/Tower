// Tower 桌面壳：Mac 与 Windows 通用的轻量桌面壳，网页和插件全部来自本机 Tower 服务。
package main

import (
	"embed"
	"fmt"
	"log"
	"os"
	"runtime"
	"slices"
	"strconv"
	"time"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	"github.com/wailsapp/wails/v2/pkg/options/mac"

	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

//go:embed frontend
var assets embed.FS

func main() {
	if len(os.Args) == 2 && extraCommands[os.Args[1]] != nil {
		os.Exit(extraCommands[os.Args[1]]())
	}
	if len(os.Args) == 3 && (os.Args[1] == "--reminder-notify" || os.Args[1] == "--session-notify") {
		os.Exit(postFor(os.Args[1], os.Args[2]))
	}
	dir, err := core.SettingsDir()
	if err != nil {
		log.Printf("找不到设置目录，本次设置不保存: %v", err)
	}
	app := NewApp(dir)
	if err := webpatch.Install(app.hooks()); err != nil {
		log.Fatal(err)
	}
	opts := windowOptions(app)
	// 设了但是空的也算测试：漏填屏号时要拒绝，不能照常开到用户的屏上
	if screen, testing := os.LookupEnv("TOWER_LITE_TEST_SCREEN"); testing {
		id, err := strconv.ParseUint(screen, 10, 32)
		if err == nil {
			err = webpatch.TestOn(uint32(id))
		}
		if err != nil {
			log.Fatalf("测试屏 %s 不能用: %v", screen, err)
		}
		// 单独的身份：不然会把用户正开着的那个叫到最前面
		opts.SingleInstanceLock.UniqueId = fmt.Sprintf("tower-lite-test-%d", os.Getpid())
	}
	if slices.ContainsFunc(app.serverList(), core.IsPublic) { // 用不上就不去开钥匙串
		app.cfg.Token = webpatch.ReadToken()
	}
	if err := wails.Run(opts); err != nil {
		log.Fatal(err)
	}
}

// postFor 替服务端弹一条。打了回执才算数：提醒没回执过会儿再试。
func postFor(kind, raw string) int {
	read := core.ReadSessionNotice
	if kind == "--reminder-notify" {
		read = func(raw string) (core.Banner, error) { return core.ReadReminder(raw, time.Now()) }
	}
	n, err := read(raw)
	if err != nil {
		log.Printf("通知没弹: %v", err)
		return 2
	}
	code := 0
	if kind == "--reminder-notify" || !leaveSession() {
		code = webpatch.PostNotice(n)
	}
	if code == 0 {
		fmt.Println(n.Receipt)
	}
	return code
}

// leaveSession：窗口开着时会话通知由它自己弹；用户关掉了通知就都不弹。
func leaveSession() bool {
	dir, err := core.SettingsDir()
	others := []int{os.Getpid()}
	for _, pid := range extraPIDs {
		others = append(others, pid())
	}
	return towerOpen(webpatch.OpenPIDs(), others) || err == nil && !choose(core.LoadSettings(dir).Notify, true)
}

// towerOpen 看主窗口开着没有：自己不算；附加功能另起的窗口是同一个程序，但它不管通知，也不算。
func towerOpen(pids, others []int) bool {
	return slices.ContainsFunc(pids, func(pid int) bool { return !slices.Contains(others, pid) })
}

func windowOptions(app *App) *options.App {
	cfg := app.config()
	return &options.App{
		Title:            "Tower",
		Width:            cfg.WindowWidth,
		Height:           cfg.WindowHeight,
		MinWidth:         core.MinWidth,
		MinHeight:        core.MinHeight,
		Menu:             buildMenu(app),
		AssetServer:      &assetserver.Options{Assets: assets},
		BackgroundColour: options.NewRGB(25, 25, 27),
		OnStartup:        app.startup,
		OnDomReady:       app.domReady,
		OnBeforeClose:    app.beforeClose,
		// Mac 上关窗只是藏起来，通知和菜单栏图标照常；Windows 没有托盘，关窗就退出
		HideWindowOnClose: runtime.GOOS == "darwin",
		SingleInstanceLock: &options.SingleInstanceLock{
			UniqueId:               "tower-lite",
			OnSecondInstanceLaunch: func(options.SecondInstanceData) { app.secondLaunch() },
		},
		Bind:                   []interface{}{app},
		BindingsAllowedOrigins: allowedOrigins(app),
		Mac: &mac.Options{
			TitleBar: mac.TitleBarHidden(), // 内容顶到最上面，让位和拖动见 webpatch/titlebar.js
			Preferences: &mac.Preferences{
				ApplicationNameForUserAgent:     "TowerLite/0.1",
				FullscreenEnabled:               mac.Enabled,
				EnableAutoplayWithoutUserAction: mac.Enabled, // 语音页念回复时不用先点一下
			},
			OnUrlOpen: func(raw string) {
				if path := core.LinkPath(raw); path != "" {
					go app.open(path)
				}
			},
			DisableEscapeExitsFullscreen: true, // Esc 留给网页关弹窗
			About:                        &mac.AboutInfo{Title: "Tower", Message: "Tower 的轻量桌面壳"},
		},
	}
}

// allowedOrigins：Windows 的会话页要能把外链交给系统浏览器；Mac 用不着，就不放开。
func allowedOrigins(app *App) string {
	if runtime.GOOS == "windows" {
		return app.trusted
	}
	return ""
}
