package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"tower-lite/internal/core"
)

func TestPrefsKeepsSeveralServers(t *testing.T) {
	app, srv := newTestApp(t)
	if err := app.SavePrefs([]string{srv.URL, "", "http://tower.test:8792/"}, "", true); err != nil {
		t.Fatal(err)
	}
	p := NewApp(app.dir).Prefs()
	if strings.Join(p.Servers, " ") != srv.URL+" http://tower.test:8792" || p.Current != srv.URL || !p.Lock {
		t.Errorf("重开后要都在: %+v", p)
	}
	if err := app.SavePrefs([]string{"http://tower.test:8792", "ftp://坏的"}, "", false); err == nil || app.config().ServerURL != srv.URL || !app.lockOn {
		t.Errorf("有写错的就一样都不改: %v %s", err, app.config().ServerURL)
	}
}

// 正用着的连不上时，自己换到另一个能用的，并记住。
func TestSeeksAnotherServer(t *testing.T) {
	app, _ := newTestApp(t)
	good := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { _, _ = io.WriteString(w, `{"version":"1"}`) }))
	defer good.Close()
	dead := httptest.NewServer(http.NotFoundHandler())
	if err := app.SavePrefs([]string{dead.URL, good.URL}, "", false); err != nil {
		t.Fatal(err)
	}
	dead.Close()
	_ = app.CheckHealth()
	for end := time.Now().Add(5 * time.Second); app.config().ServerURL != good.URL && time.Now().Before(end); time.Sleep(10 * time.Millisecond) {
	}
	if st := app.CheckHealth(); !st.Ready || st.URL != good.URL+"/s" {
		t.Fatalf("没换过去: %+v", st)
	}
	for end := time.Now().Add(time.Second); app.seeking.Load() && time.Now().Before(end); time.Sleep(10 * time.Millisecond) {
	}
	if got := core.LoadSettings(app.dir).ServerURL; got != good.URL {
		t.Errorf("没记住: %s", got)
	}
}

func TestLocksAfterBeingAway(t *testing.T) {
	app, _ := pageApp(t, "http://127.0.0.1:1")
	if app.cameBack(time.Hour) {
		t.Error("没打开上锁，不锁")
	}
	app.lockOn = true
	if app.cameBack(4 * time.Minute) {
		t.Error("离开不到五分钟，不锁")
	}
	if !app.cameBack(6*time.Minute) || !app.cameBack(0) {
		t.Error("离开久了要锁，没解开前一直锁着")
	}
	w := core.Waitlist{Running: 1}
	if rows := app.trayRows(w, true); len(rows) != 4 || rows[0].Label != "Tower 已上锁" {
		t.Errorf("锁着时菜单里不能有会话: %v", rows)
	}
	app.unlocked()
	if rows := app.trayRows(w, true); app.locked || rows[0].Label == "Tower 已上锁" {
		t.Error("解锁后照旧")
	}
}

// 每个地址都写死成环境变量那一个时，不去试别的。
func TestEnvironmentPinsServer(t *testing.T) {
	app, _ := pageApp(t, "http://tower.test")
	_ = app.updateSettings(func(s *core.Settings) { s.Servers = []string{"http://a.test", "http://b.test"} })
	if got := app.serverList(); len(got) != 1 || got[0] != os.Getenv("TOWER_URL") {
		t.Errorf("得到 %v", got)
	}
}
