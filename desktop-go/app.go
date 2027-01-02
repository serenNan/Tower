package main

import (
	"context"
	_ "embed"
	"log"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/wailsapp/wails/v2/pkg/menu"
	wruntime "github.com/wailsapp/wails/v2/pkg/runtime"

	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

//go:embed external_links.js
var externalLinksJS string

// App 只把窗口事件接到 internal/core，不放业务逻辑。
type App struct {
	ctx context.Context
	dir string // 设置目录，空串表示拿不到，本次不存

	trusted string // 启动时的服务地址，见 domReady

	mu   sync.Mutex
	cfg  core.Config
	last string // 打不开的那一页，恢复后接着打开

	failures core.Limiter // 页面连着打不开的次数
	crashes  core.Limiter // 网页进程连着崩溃的次数
	stuck    string       // 不为空：服务正常但页面就是打不开，停在启动页等用户处理

	companion    *companion
	notify, tray bool
	ball         bool
	music, dodge bool // 小球：跟着音乐动、自己让开
	allowed      bool // 系统给了通知权限
	notifyOnce   sync.Once
	notifyErr    error
	notifyItem   *menu.MenuItem // 顶部菜单里的几个开关
	trayItem     *menu.MenuItem
	ballItem     *menu.MenuItem
	seeking      atomic.Bool // 正换着试别的地址
	lockOn       bool        // 用户打开了上锁
	locked       bool        // 这会儿锁着
	trayHub      string      // 菜单栏清单只看哪一类

	drops       *drops
	runPage     func(which int, script string) // 换成函数是为了测试时不真开网页
	pickDropped func(which int, id, file string)
	askFolder   func(which int, folder, from string) bool

	browser lite
	extras  []extra

	saving sync.Mutex // 设置文件一次只让一处改
}

func NewApp(dir string) *App {
	cfg := core.LoadConfig(dir)
	limit := core.Limiter{Max: 3, Window: time.Minute}
	a := &App{dir: dir, cfg: cfg, trusted: cfg.ServerURL, failures: limit, crashes: limit}
	saved := core.LoadSettings(dir)
	a.notify, a.tray = choose(saved.Notify, notifyByDefault()), runtime.GOOS == "darwin" && choose(saved.Tray, true)
	// 小球：原来的 Tower 装着时桌面上已经有一份了
	onMac := runtime.GOOS == "darwin"
	a.ball = onMac && choose(saved.Ball, notifyByDefault())
	a.music, a.dodge = choose(saved.BallMusic, true), choose(saved.BallDodge, false)
	a.trayHub = saved.TrayHub
	a.lockOn = onMac && saved.Lock
	a.drops, a.runPage, a.pickDropped, a.askFolder = newDrops(), webpatch.RunPage, webpatch.PickDropped, webpatch.AskFolder
	a.companion = newCompanion(a)
	a.setupBrowser()
	for _, build := range newExtras {
		a.extras = append(a.extras, build(a))
	}
	return a
}

func choose(saved *bool, fallback bool) bool {
	if saved != nil {
		return *saved
	}
	return fallback
}

func (a *App) config() core.Config {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.cfg
}

// startup 里再设一次大小：Mac 建窗口时按不含标题栏算，存的却是含标题栏的，不补会每开一次高一截。
func (a *App) startup(ctx context.Context) {
	a.mu.Lock()
	a.ctx = ctx
	a.mu.Unlock()
	a.lockAtStart()
	cfg := a.config()
	wruntime.WindowSetSize(ctx, cfg.WindowWidth, cfg.WindowHeight)
	if a.notify {
		go a.allowNotices(false)
	}
	place := core.LoadSettings(a.dir)
	for _, one := range a.extras {
		one.start()
	}
	webpatch.SetBallMusic(a.music)
	webpatch.SetBallDodge(a.dodge)
	webpatch.ShowBall(a.ball, cfg.ServerURL, place.BallPlace)
	a.startBrowser()
	go a.companion.run(ctx)
}

// CheckHealth 由启动页每秒调用；就绪时附上该打开的地址。
func (a *App) CheckHealth() core.HealthStatus {
	st := core.ProbeHealth(a.ctx, a.config())
	if !st.Ready {
		a.seek()
		return st
	}
	if cfg := a.config(); cfg.Token != "" && core.IsPublic(cfg.ServerURL) {
		webpatch.TokenCookie(cfg.ServerURL, cfg.Token)
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.stuck != "" {
		st.Ready, st.Stuck, st.Error = false, true, a.stuck
		return st
	}
	st.URL, a.last = a.cfg.ResumeURL(a.last), ""
	return st
}

// Retry 由「立即重试」调用：不管之前失败过几次，再给一次机会。
func (a *App) Retry() {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.clearFailures()
}

func (a *App) clearFailures() {
	a.stuck = ""
	a.failures.Reset()
	a.crashes.Reset()
}

// ServerURL 给启动页显示当前地址。
func (a *App) ServerURL() string { return a.config().ServerURL }

func (a *App) updateSettings(change func(*core.Settings)) error {
	if a.dir == "" {
		return nil
	}
	a.saving.Lock()
	defer a.saving.Unlock()
	s := core.LoadSettings(a.dir)
	change(&s)
	return s.Save(a.dir)
}

func (a *App) hooks() webpatch.Hooks {
	return webpatch.Hooks{
		Decide: func(url string, mainFrame, newWindow bool) core.NavAction {
			return core.DecideNavigation(a.config(), url, mainFrame, newWindow)
		},
		DownloadPath: func(name string) string {
			home, err := os.UserHomeDir()
			if err != nil {
				home = os.TempDir()
			}
			return core.DownloadPath(filepath.Join(home, "Downloads"), name)
		},
		LoadFailed: a.loadFailed,
		Crashed:    a.crashed,
		TrayPick:   a.trayPick,
		Moved:      a.moved,
		Visited:    a.visited,
		Said:       a.pageSaid,
		Dropped:    a.drops.dropped,
		CameBack:   a.cameBack,
		Unlocked:   a.unlocked,
		DropAsked:  a.dropAsked,
	}
}

// PageFailed 由启动页在 Windows 上调用：那边只有页面自己知道是从出错页退回来的。
func (a *App) PageFailed() { a.loadFailed("", "") }

func (a *App) loadFailed(url, reason string) {
	log.Printf("页面打不开，回启动页等服务恢复: %s %s", url, reason)
	a.mu.Lock()
	defer a.mu.Unlock()
	a.last, a.stuck = url, ""
	if a.failures.Hit(time.Now()) {
		a.stuck = strings.TrimSpace("服务有响应，但页面打不开。" + reason)
	}
}

func (a *App) crashed() bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.crashes.Hit(time.Now()) {
		return true
	}
	log.Print("网页进程一分钟内连崩三次，停在启动页")
	a.stuck = "页面反复崩溃，已停止自动重开。"
	return false
}

// domReady 只为 Windows 补两件事（Mac 由 webpatch 处理）：
// 打不开的页面在那边也算「加载完」，认出浏览器自带的出错页就回启动页；外链改由系统浏览器打开。
func (a *App) domReady(ctx context.Context) {
	if runtime.GOOS != "windows" {
		return
	}
	wruntime.WindowExecJS(ctx, `if(location.protocol==="chrome-error:")location.href="http://wails.localhost/#failed"`)
	// 只有启动时那个地址的页面能给外壳发消息；中途换过地址就先用自带的小窗，重开后恢复
	if a.config().ServerURL == a.trusted {
		wruntime.WindowExecJS(ctx, externalLinksJS)
	}
}

// goHome 回会话列表。
func (a *App) goHome() {
	wruntime.WindowExecJS(a.ctx, "location.href="+quoteJS(a.config().TargetURL()))
}

func (a *App) reload() {
	if !a.reloadBrowser() {
		wruntime.WindowExecJS(a.ctx, "location.reload()")
	}
}

// beforeClose 记住窗口大小；全屏和最大化时的尺寸不记。
func (a *App) beforeClose(ctx context.Context) bool {
	if wruntime.WindowIsNormal(ctx) {
		w, h := wruntime.WindowGetSize(ctx)
		if err := a.updateSettings(func(s *core.Settings) { s.Width, s.Height = w, h }); err != nil {
			log.Printf("窗口大小没存下: %v", err)
		}
	}
	return false
}

func (a *App) secondLaunch() {
	wruntime.Show(a.ctx) // 关窗只是藏起来，先整个叫回来
	wruntime.WindowUnminimise(a.ctx)
	wruntime.WindowShow(a.ctx)
}
