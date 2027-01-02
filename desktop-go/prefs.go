package main

import (
	"context"
	"log"
	"os"
	"runtime"
	"slices"
	"time"

	wruntime "github.com/wailsapp/wails/v2/pkg/runtime"

	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

// 设置页的几项。页面在程序自己的启动页里，令牌只从那里进，读不出来。

// Prefs 是设置页打开时要显示的。
type Prefs struct {
	Servers []string `json:"servers"`
	Current string   `json:"current"`
	Mac     bool     `json:"mac"` // 下面几项只有 Mac 有
	Token   bool     `json:"token"`
	Lock    bool     `json:"lock"`
	CanLock bool     `json:"canLock"`
	Notice  string   `json:"notice"` // on、off、ask；空的是读不到
	Cache   string   `json:"cache"`
}

// Prefs 给设置页读现在的样子。
func (a *App) Prefs() Prefs {
	saved := core.LoadSettings(a.dir)
	p := Prefs{Servers: a.serverList(), Current: a.config().ServerURL, Mac: runtime.GOOS == "darwin", Token: a.config().Token != "", Lock: saved.Lock}
	if p.Mac {
		p.CanLock, p.Notice = webpatch.CanLock(), webpatch.NoticeState()
		p.Cache = core.Size(core.FolderSize(cacheDir()))
	}
	return p
}

// SavePrefs 存设置页改的；token 是空的就不动，要清掉另点清除。
func (a *App) SavePrefs(servers []string, token string, lock bool) error {
	list, err := core.CleanServers(servers)
	if err != nil {
		return err
	}
	if token != "" {
		if err := a.saveToken(token); err != nil {
			return err
		}
	}
	if lock && !core.LoadSettings(a.dir).Lock && !webpatch.CanLock() {
		return errNoPassword
	}
	if a.config().Token == "" && slices.ContainsFunc(list, core.IsPublic) { // 以前存过的接着用
		a.mu.Lock()
		a.cfg.Token = webpatch.ReadToken()
		a.mu.Unlock()
	}
	if now := a.config().ServerURL; !slices.Contains(list, now) {
		a.useServer(list[0])
	}
	a.mu.Lock()
	a.lockOn = lock
	a.clearFailures()
	a.mu.Unlock()
	return a.updateSettings(func(s *core.Settings) { s.Servers, s.Lock, s.ServerURL = list, lock, a.config().ServerURL })
}

// ClearToken 删掉存着的公网令牌，网页手里的那张小票也收回。
func (a *App) ClearToken() error {
	webpatch.ForgetToken()
	return a.saveToken("")
}

func (a *App) saveToken(token string) error {
	if err := webpatch.SaveToken(token); err != nil {
		return err
	}
	a.mu.Lock()
	a.cfg.Token = token
	a.mu.Unlock()
	return nil
}

// ClearCache 清网页缓存，登录和草稿不动；返回清完还剩多少。
func (a *App) ClearCache() string {
	webpatch.ClearCache()
	return core.Size(core.FolderSize(cacheDir()))
}

// NoticeSettings：还没问过就问一次，问过了就打开系统设置里那一页。返回新的状态。
func (a *App) NoticeSettings() string {
	if webpatch.NoticeState() == "ask" {
		a.allowNotices(false)
	} else {
		webpatch.OpenNoticeSettings()
	}
	return webpatch.NoticeState()
}

// serverList 是能换着用的几个地址；用环境变量指定了就只用那一个。
func (a *App) serverList() []string {
	now := a.config().ServerURL
	if os.Getenv("TOWER_URL") != "" {
		return []string{now}
	}
	list := core.LoadSettings(a.dir).Servers
	if list == nil {
		list, _ = core.CleanServers(append([]string{now}, webpatch.OldServers()...)) // 原来那个 Tower 里填过的接着用
	}
	if !slices.Contains(list, now) {
		list = append([]string{now}, list...)
	}
	return list
}

// seek 在后台换着试其余的地址，找到就换过去；启动页下一次探测就会连上。
func (a *App) seek() {
	list := a.serverList()
	if len(list) < 2 || !a.seeking.CompareAndSwap(false, true) {
		return
	}
	go func() {
		defer a.seeking.Store(false)
		cfg := a.config()
		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		found := core.PickServer(ctx, cfg, list)
		if found == "" || found == cfg.ServerURL || a.config().ServerURL != cfg.ServerURL {
			return
		}
		log.Print("现在的地址连不上，换到另一个能用的")
		a.useServer(found)
		a.saved(a.updateSettings(func(s *core.Settings) { s.ServerURL = found }))
	}()
}

// useServer 换成这个地址；小球和浮窗里还是旧地址的页面，也要换。
func (a *App) useServer(server string) {
	a.mu.Lock()
	changed := a.cfg.ServerURL != server
	a.cfg.ServerURL = server
	ball := a.ball
	a.mu.Unlock()
	webpatch.ShowBall(ball, server, core.LoadSettings(a.dir).BallPlace)
	if changed {
		webpatch.CloseSession()
		a.companion.poke()
	}
}

// openPrefs 打开设置页；关掉后回到这会儿那一页。
func (a *App) openPrefs() {
	if path := webpatch.PagePath(); path != "" {
		a.mu.Lock()
		a.last = a.cfg.ServerURL + path
		a.mu.Unlock()
	}
	a.secondLaunch()
	wruntime.WindowExecJS(a.ctx, "location.href="+quoteJS(shellPage("#edit")))
}

func shellPage(why string) string {
	if runtime.GOOS == "windows" {
		return "http://wails.localhost/" + why
	}
	return "wails://wails/" + why
}
