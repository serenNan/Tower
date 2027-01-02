package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"tower-lite/internal/core"
)

func newTestApp(t *testing.T) (*App, *httptest.Server) {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(`{"version":"v-1"}`))
	}))
	t.Cleanup(srv.Close)
	t.Setenv("TOWER_URL", "")
	app := NewApp(t.TempDir())
	app.ctx = context.Background()
	return app, srv
}

// save 当作在设置页只填一个地址。
func (a *App) save(server string) error { return a.SavePrefs([]string{server}, "", false) }

func TestSaveServerTakesEffectAndPersists(t *testing.T) {
	app, srv := newTestApp(t)
	if err := app.save("javascript:alert(1)"); err == nil {
		t.Fatal("非法地址应该报错")
	}
	if app.ServerURL() != core.DefaultServerURL {
		t.Fatalf("报错后不该改掉原地址: %s", app.ServerURL())
	}
	if err := app.save(srv.URL + "/随便"); err != nil {
		t.Fatal(err)
	}
	if st := app.CheckHealth(); !st.Ready || st.URL != srv.URL+"/s" {
		t.Fatalf("换地址后应连上新服务: %+v", st)
	}
	if got := NewApp(app.dir).ServerURL(); got != srv.URL {
		t.Fatalf("重开后地址没保留: %s", got)
	}
	if got := app.hooks().Decide(srv.URL+"/s", true, false); got != core.NavAllow {
		t.Fatalf("新地址的页面应留在窗口里: %v", got)
	}
}

// 断开前在哪一页，恢复后回哪一页；只回一次，下次照常进首页。
func TestResumeOnceAfterFailure(t *testing.T) {
	app, srv := newTestApp(t)
	if err := app.save(srv.URL); err != nil {
		t.Fatal(err)
	}
	app.loadFailed(srv.URL+"/s?id=7", "")
	if got := app.CheckHealth().URL; got != srv.URL+"/s?id=7" {
		t.Fatalf("应回到断开前那一页: %s", got)
	}
	if got := app.CheckHealth().URL; got != srv.URL+"/s" {
		t.Fatalf("第二次应进首页: %s", got)
	}
}

// 服务有响应、页面却一直打不开（证书、系统拦截）：第三次就停下，不能无限跳转。
func TestStopsLoopingWhenPageKeepsFailing(t *testing.T) {
	app, srv := newTestApp(t)
	if err := app.save(srv.URL); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		app.loadFailed(srv.URL+"/s", "证书无效")
		if !app.CheckHealth().Ready {
			t.Fatalf("第 %d 次失败还应自动重来", i+1)
		}
	}
	app.loadFailed(srv.URL+"/s", "证书无效")
	if st := app.CheckHealth(); st.Ready || !st.Stuck || !strings.Contains(st.Error, "证书无效") {
		t.Fatalf("应停下并说明原因: %+v", st)
	}
	app.Retry()
	if !app.CheckHealth().Ready {
		t.Fatal("手动重试后应再试一次")
	}
}

// 停下以后从菜单进页面成功了，隔一阵再断线，应照常自动恢复。
func TestOldStuckStateDoesNotLinger(t *testing.T) {
	app, srv := newTestApp(t)
	if err := app.save(srv.URL); err != nil {
		t.Fatal(err)
	}
	app.stuck = "上次停下的原因"
	app.loadFailed(srv.URL+"/s?id=7", "")
	if st := app.CheckHealth(); !st.Ready || st.URL != srv.URL+"/s?id=7" {
		t.Fatalf("应自动回到断开前那一页: %+v", st)
	}
}

func TestStopsReloadingAfterRepeatedCrashes(t *testing.T) {
	app, srv := newTestApp(t)
	if err := app.save(srv.URL); err != nil {
		t.Fatal(err)
	}
	if !app.crashed() || !app.crashed() || app.crashed() {
		t.Fatal("前两次崩溃应重开，第三次应停下")
	}
	if app.CheckHealth().Ready {
		t.Fatal("停下后不该自动再进")
	}
}

func TestSavingServerKeepsWindowSize(t *testing.T) {
	app, _ := newTestApp(t)
	if err := app.updateSettings(func(s *core.Settings) { s.Width, s.Height = 1500, 900 }); err != nil {
		t.Fatal(err)
	}
	if err := app.save("http://192.0.2.10:8792"); err != nil {
		t.Fatal(err)
	}
	if cfg := core.LoadConfig(app.dir); cfg.WindowWidth != 1500 || cfg.ServerURL != "http://192.0.2.10:8792" {
		t.Fatalf("两项设置互相覆盖了: %+v", cfg)
	}
}

// 只开着附加功能的窗口时，会话通知要照样代弹，不然就没人弹了。
func TestExtraWindowIsNotTower(t *testing.T) {
	const self, other, tower = 1, 2, 3
	for _, c := range []struct {
		pids []int
		want bool
	}{{nil, false}, {[]int{self}, false}, {[]int{self, other}, false}, {[]int{other, tower}, true}, {[]int{tower}, true}} {
		if got := towerOpen(c.pids, []int{self, other}); got != c.want {
			t.Errorf("%v: %v", c.pids, got)
		}
	}
	if !towerOpen([]int{tower}, []int{self, 0}) {
		t.Error("没开别的窗口时照旧")
	}
}
