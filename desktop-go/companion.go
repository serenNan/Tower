package main

import (
	"context"
	"log"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"slices"
	"strings"
	"time"

	"github.com/wailsapp/wails/v2/pkg/menu"
	wruntime "github.com/wailsapp/wails/v2/pkg/runtime"

	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

const (
	watchEvery   = 5 * time.Second
	offlineAfter = 3 // 连着几次读不到才算断线，免得图标闪
)

// companion 在窗口之外陪着：定时看服务端有没有新通知、有几件事等你，弹系统通知、更新菜单栏图标。
type companion struct {
	app  *App
	wake chan struct{}

	// 换成函数是为了测试时不真弹
	send     func(core.Notice) error
	withdraw func(pane string) error
	focused  func() bool
	tray     func(show bool, count int, online, waiting bool, rows []core.TrayRow)

	server   string // 换了服务地址就从头比
	notices  core.NoticeTracker
	misses   int
	shown    trayState
	wait     core.Waitlist // 图标和附加功能共用一份
	inboxErr string        // 上次的错，一样的不反复记
}

type trayState struct {
	show, online bool
	running      int
	rows         []core.TrayRow
}

func newCompanion(app *App) *companion {
	c := &companion{app: app, wake: make(chan struct{}, 1), focused: webpatch.Focused, tray: webpatch.ShowTray, misses: offlineAfter}
	c.send = func(n core.Notice) error {
		if webpatch.Testing() {
			log.Printf("测试，不真弹通知: %s｜%s｜%s", n.Pane, n.Name, n.Body)
			return nil
		}
		return wruntime.SendNotification(app.ctx, wruntime.NotificationOptions{ID: core.SessionNoticeID(n.Pane),
			Title: n.Name, Body: n.Body, Data: map[string]interface{}{"path": core.SessionPath(n.Pane)}})
	}
	c.withdraw = func(pane string) error {
		if webpatch.Testing() {
			return nil
		}
		return wruntime.RemoveDeliveredNotification(app.ctx, core.SessionNoticeID(pane))
	}
	return c
}

func (c *companion) run(ctx context.Context) {
	tick := time.NewTicker(watchEvery)
	defer tick.Stop()
	for {
		c.once(ctx)
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		case <-c.wake:
		}
	}
}

// poke 让改过的开关马上生效。
func (c *companion) poke() {
	select {
	case c.wake <- struct{}{}:
	default:
	}
}

func (c *companion) once(ctx context.Context) {
	cfg, notify, tray := c.app.watchSettings()
	if cfg.ServerURL != c.server {
		c.server, c.notices, c.misses = cfg.ServerURL, core.NoticeTracker{}, offlineAfter
		c.wait = core.Waitlist{}
	}
	if notify {
		c.checkNotices(ctx, cfg)
	} else {
		c.notices = core.NoticeTracker{} // 关着的时候来的，打开后不补弹
	}
	w, online := core.Waitlist{}, false
	if tray || slices.ContainsFunc(c.app.extras, extra.watching) {
		w, online = c.waitlist(ctx, cfg)
	}
	c.checkTray(tray, w, online)
	for _, one := range c.app.extras {
		one.tick(ctx, cfg, w)
	}
}

func (c *companion) checkNotices(ctx context.Context, cfg core.Config) {
	now, err := core.FetchNotices(ctx, cfg)
	if err != nil {
		if err.Error() != c.inboxErr {
			log.Printf("读不到通知: %v", err)
		}
		c.inboxErr = err.Error()
		return
	}
	c.inboxErr = ""
	fresh, gone := c.notices.Update(now)
	for _, pane := range gone {
		if err := c.withdraw(pane); err != nil {
			log.Printf("看过的通知没撤掉: %v", err)
		}
	}
	if len(fresh) == 0 || c.focused() { // 正看着窗口，页面里的铃铛会提示
		return
	}
	locked := c.app.isOn(&c.app.locked)
	for _, n := range fresh {
		if locked { // 锁着时不露会话名和内容
			n.Name, n.Body = "Tower", "有会话等你看，解锁后再看"
		}
		if err := c.send(n); err != nil {
			log.Printf("通知没弹出来，下一轮再试: %v", err)
			c.notices.Forget(n.Pane)
		}
	}
}

// waitlist 读一次「在等你」；偶尔读不到先用上次的，连着几次才算断线。
func (c *companion) waitlist(ctx context.Context, cfg core.Config) (w core.Waitlist, online bool) {
	w, err := core.FetchWaitlist(ctx, cfg)
	if err == nil {
		c.misses, c.wait = 0, w
	} else if c.misses++; c.misses >= offlineAfter {
		c.wait = core.Waitlist{}
	}
	return c.wait, c.misses < offlineAfter
}

func (c *companion) checkTray(show bool, w core.Waitlist, online bool) {
	next := trayState{show: show}
	if show {
		next.online, next.running, next.rows = online, w.Running, c.app.trayRows(w, online)
		if !reflect.DeepEqual(next, c.shown) {
			c.tray(true, w.Running, online, len(w.Items) > 0, next.rows)
		}
	} else if c.shown.show {
		c.tray(false, 0, false, false, nil)
	}
	c.shown = next
}

// allowNotices 向系统要通知权限；第一次会弹系统的询问框，要等用户点，别在界面线程里调。
// asked 表示用户刚打开开关：没给权限就告诉他去哪儿开，不能勾着却不弹。
func (a *App) allowNotices(asked bool) {
	ok := webpatch.Testing()
	if !ok {
		a.notifyOnce.Do(func() {
			wruntime.OnNotificationResponse(a.ctx, func(r wruntime.NotificationResult) {
				if path, _ := r.Response.UserInfo["path"].(string); r.Error == nil && path != "" {
					a.open(path)
				}
			})
			a.notifyErr = wruntime.InitializeNotifications(a.ctx)
		})
		err := a.notifyErr
		if err == nil {
			ok, err = wruntime.RequestNotificationAuthorization(a.ctx)
		}
		if !ok {
			log.Printf("系统没允许发通知: %v", err)
		}
	}
	a.mu.Lock()
	a.allowed = ok
	a.notify = a.notify && ok
	a.mu.Unlock()
	if !ok {
		a.check(a.notifyItem, false)
		if asked {
			a.tell("通知还没打开", "系统没允许 Tower 发通知。请到「系统设置 → 通知 → Tower」里允许，再回来打开这个开关。")
		}
	}
	a.companion.poke()
}

// tell 弹一句话说明；测试时只记日志，弹框不归虚拟屏管，会冒到用户的屏上。
func (a *App) tell(title, text string) {
	if webpatch.Testing() {
		log.Printf("测试，不弹框: %s｜%s", title, text)
		return
	}
	_, _ = wruntime.MessageDialog(a.ctx, wruntime.MessageDialogOptions{Type: wruntime.InfoDialog, Title: title, Message: text})
}

// check 把顶部菜单里的勾改成和实际一致。
func (a *App) check(item *menu.MenuItem, on bool) {
	if item != nil && item.Checked != on {
		item.Checked = on
		wruntime.MenuUpdateApplicationMenu(a.ctx)
	}
}

// watchSettings 返回这会儿的地址和两个开关；通知要等系统允许了才算开。
func (a *App) watchSettings() (cfg core.Config, notify, tray bool) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.cfg, a.notify && a.allowed, a.tray
}

func (a *App) setNotify(on bool) {
	a.mu.Lock()
	a.notify = on
	a.mu.Unlock()
	a.saved(a.updateSettings(func(s *core.Settings) { s.Notify = &on }))
	if on {
		go a.allowNotices(true)
	}
	a.companion.poke()
}

func (a *App) setTray(on bool) {
	a.mu.Lock()
	a.tray = on
	a.mu.Unlock()
	a.saved(a.updateSettings(func(s *core.Settings) { s.Tray = &on }))
	a.check(a.trayItem, on) // 从图标自己的菜单里关的，顶部菜单的勾也要去掉
	a.tellSwitches()
	a.companion.poke()
}

func (a *App) saved(err error) {
	if err != nil {
		log.Printf("设置没存下: %v", err)
	}
}

// open 把窗口叫出来并打开 Tower 的某一页。会话列表里有这条就替用户点它，走页面自己的快速切换；没有才整页打开。
func (a *App) open(path string) {
	a.mu.Lock()
	server, started := a.cfg.ServerURL, a.ctx != nil
	a.last = server + path // 还停在启动页（点通知才打开的程序，或服务断着）：连上后就去这一页
	a.mu.Unlock()
	if !started {
		return
	}
	a.secondLaunch()
	wruntime.WindowExecJS(a.ctx, `(function(server,path){var same=function(u){try{return decodeURIComponent(u)}catch(e){return u}},want=same(path);  // 各处给的地址有的转了冒号有的没转，解开再比
var row=location.origin===server&&Array.prototype.find.call(document.querySelectorAll("a[href]"),function(a){return same(a.getAttribute("href"))===want});
if(row)row.click();else if(location.origin===server)location.href=server+path})(`+quoteJS(server)+`,`+quoteJS(path)+`)`)
}

// notifyByDefault：另外装着一个 Tower 时它已经在弹了，默认不弹第二份；自己就是装着的那个就照常。
func notifyByDefault() bool {
	home, err := os.UserHomeDir()
	if err != nil || runtime.GOOS != "darwin" {
		return true
	}
	installed := filepath.Join(home, "Applications", "Tower.app")
	if self, err := os.Executable(); err == nil && strings.HasPrefix(self, installed+"/") {
		return true
	}
	_, err = os.Stat(installed)
	return err != nil
}
