package main

import (
	"context"
	"log"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/wailsapp/wails/v2/pkg/menu"
	"github.com/wailsapp/wails/v2/pkg/menu/keys"

	"tower-lite/internal/browser"
	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

// lite 是会话右侧的内置浏览器。规矩在 internal/browser，窗口在 internal/webpatch，这里只接线。
type lite struct {
	*browser.Browser
	agent     bool
	agentItem *menu.MenuItem
}

func (a *App) setupBrowser() {
	path := filepath.Join(os.TempDir(), "tower-lite-browser.json")
	if a.dir != "" {
		path = filepath.Join(a.dir, "browser.json")
	}
	b := browser.New(webpatch.Web{}, browser.Load(path), &webpatch.Keychain{})
	b.Server = func() string { return a.config().ServerURL }
	b.Fetch = func(ctx context.Context, path string) ([]byte, error) { return core.Get(ctx, a.config(), path) }
	b.Log = log.Printf
	b.Locked = func() bool { return a.isOn(&a.locked) }
	b.External = func(u *url.URL) bool {
		// 自动测试的演示网站开在本机
		return browser.External(u) || webpatch.Testing() && slices.Contains(strings.Split(os.Getenv("TOWER_LITE_TEST_SITES"), ","), u.Host)
	}
	// 这时测试屏还没认下，看有没有设
	if short, err := time.ParseDuration(os.Getenv("TOWER_LITE_TEST_HIDDEN")); err == nil && os.Getenv("TOWER_LITE_TEST_SCREEN") != "" {
		b.Hidden = short
	}
	webpatch.UseBrowser(b)
	// 原来的 Tower 装着时它在接 AI 的操作，两边都接会抢
	a.browser = lite{Browser: b, agent: choose(core.LoadSettings(a.dir).Agent, notifyByDefault())}
}

func (a *App) startBrowser() {
	home, err := os.UserHomeDir()
	if err == nil { // 和原来的 Tower 同一处，登过的网站接着用；自动测试的 HOME 是临时的
		webpatch.UseProfiles(filepath.Join(home, "Library", "Application Support", "Tower Chromium"))
		support := filepath.Join(home, "Library", "Application Support")
		b := a.browser.Browser
		b.Profiles = browser.ReadProfiles(support)
		b.Chrome = webpatch.Chrome{Folder: filepath.Join(support, "Google", "Chrome")}
		b.Float = func(pane string) { webpatch.ShowSession(a.config().ServerURL + "/s/" + url.PathEscape(pane)) }
		history := ""
		if a.dir != "" {
			history = filepath.Join(a.dir, "browser-history.json")
		}
		b.UseHistory(history, support)
		if err := b.Adopt(webpatch.OldBrowser()); err != nil {
			log.Printf("原来那个 Tower 的浏览器设置没接过来: %v", err)
		}
		if !webpatch.Testing() && choose(core.LoadSettings(a.dir).Bookmarks, true) {
			go b.SendBookmarks(a.ctx)
		}
	}
	if a.browser.agent {
		a.saved(a.browser.SetAgent(true))
	}
}

func (a *App) visited(path string) { a.browser.Visit(paneOf(path)) }

// paneOf：网址里的会话号有时写成 w1%3Ap1，认的时候要还原。
func paneOf(path string) string {
	pane, _ := url.PathUnescape(core.SessionPane(path))
	return pane
}

// reloadBrowser：正用着右侧网页时，刷新的是它。
func (a *App) reloadBrowser() bool {
	if !webpatch.BrowserFocused() {
		return false
	}
	a.browser.Pick("reload", 0, "")
	return true
}

func (a *App) toggleBrowser() {
	pane := paneOf(webpatch.PagePath())
	if pane == "" {
		a.tell("先打开一个会话", "网页跟着会话走，在左边点开一个会话再打开浏览器。")
		return
	}
	a.browser.Message("toggle", pane, "", nil)
}

func (a *App) setAgent(on bool) {
	if err := a.browser.SetAgent(on); err != nil {
		log.Printf("AI 操作网页没开成: %v", err)
		a.check(a.browser.agentItem, false)
		a.tell("没打开", "AI 操作网页没开成："+err.Error())
		return
	}
	a.saved(a.updateSettings(func(s *core.Settings) { s.Agent = &on }))
}

func browserMenu(app *App, view *menu.Menu) {
	view.AddSeparator()
	view.AddText("开关浏览器", keys.Combo("b", keys.CmdOrCtrlKey, keys.ShiftKey), func(*menu.CallbackData) { app.toggleBrowser() })
	view.AddText("输入网址", keys.CmdOrCtrl("l"), func(*menu.CallbackData) { webpatch.EditAddress() })
	app.browser.agentItem = view.AddCheckbox("让会话 AI 操作网页", app.browser.agent, nil, func(d *menu.CallbackData) { app.setAgent(d.MenuItem.Checked) })
}
