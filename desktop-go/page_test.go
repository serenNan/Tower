package main

import (
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

func pageApp(t *testing.T, server string) (*App, *[]string) {
	t.Helper()
	t.Setenv("TOWER_URL", server)
	t.Setenv("HOME", t.TempDir())
	app, said := NewApp(t.TempDir()), &[]string{}
	app.runPage = func(which int, script string) { *said = append(*said, script) }
	app.pickDropped = func(which int, id, file string) { *said = append(*said, "选文件框 "+file) }
	return app, said
}

const dropAsk = `"id":"0123456789abcdef","pane":"w1:p1","name":"单.pdf","index":0,"count":1,"tok":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}`

func TestDropIsSentForThePage(t *testing.T) {
	refuse := false
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if refuse {
			http.Error(w, "", http.StatusForbidden)
			return
		}
		_, _ = io.WriteString(w, `{"path":"/tmp/单.pdf"}`)
	}))
	defer srv.Close()
	app, said := pageApp(t, srv.URL)
	file, page := filepath.Join(t.TempDir(), "单.pdf"), srv.URL+"/s/w1%3Ap1"
	_ = os.WriteFile(file, []byte("hello"), 0o600)
	last := func() string { return (*said)[len(*said)-1] }

	app.dropAsked(webpatch.MainPage, page, `{"op":"importDrop",`+dropAsk)
	if !strings.Contains(last(), `"ok":false`) {
		t.Errorf("没拖过就来要，不能给: %s", last())
	}
	app.drops.dropped(page, []string{file})
	app.dropAsked(webpatch.MainPage, page, `{"op":"importDrop",`+dropAsk)
	if want := `{"id":"0123456789abcdef","pane":"w1:p1","ok":true,"path":"/tmp/单.pdf","size":5}`; !strings.Contains(last(), want) {
		t.Errorf("得到 %s", last())
	}
	refuse = true
	app.dropAsked(webpatch.MainPage, page, `{"op":"importDrop",`+dropAsk)
	app.dropAsked(webpatch.MainPage, page, `{"op":"recover",`+dropAsk)
	if !strings.Contains((*said)[2], `"ok":false`) || last() != "选文件框 "+file {
		t.Errorf("传不成就弹选文件框: %v", *said)
	}
	app.dropAsked(webpatch.MainPage, srv.URL+"/s/别的", `{"op":"recover",`+dropAsk)
	if !strings.Contains(last(), "towerDropAccessCancel") {
		t.Errorf("换了会话就不弹: %s", last())
	}
	if len(app.drops.jobs) != 0 || len(app.drops.turn) != 0 {
		t.Error("传完要腾出位置")
	}
}

// 微信这类 App 的文件夹系统不让读：请用户选一次，选完接着传；一起拖的几个、以后再拖的都不再问
func TestDropFromAnotherAppAsksForItsFolderOnce(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { _, _ = io.WriteString(w, `{"path":"/tmp/单.pdf"}`) }))
	defer srv.Close()
	app, said := pageApp(t, srv.URL)
	home, page := os.Getenv("HOME"), srv.URL+"/s/w1%3Ap1"
	box := filepath.Join(home, "Library/Containers/com.example.chat/Data")
	file := filepath.Join(box, "Documents/单.pdf")
	_ = os.MkdirAll(filepath.Dir(file), 0o700)
	_ = os.WriteFile(file, []byte("hello"), 0)
	asked, yes := []string{}, false
	app.askFolder = func(_ int, folder, from string) bool {
		asked = append(asked, folder+" "+from)
		if yes {
			_ = os.Chmod(file, 0o600)
		}
		return yes
	}
	drop := func() string {
		app.drops.dropped(page, []string{file})
		app.dropAsked(webpatch.MainPage, page, `{"op":"importDrop",`+dropAsk)
		return (*said)[len(*said)-1]
	}
	if got := drop() + drop(); strings.Count(got, `"ok":false`) != 2 || len(asked) != 1 {
		t.Errorf("点了取消：这一把不再问第二次，照旧弹选文件框: %v %s", asked, got)
	}
	app.drops.refused, yes = time.Now().Add(-time.Minute), true
	if got := drop() + drop(); strings.Count(got, `"ok":true`) != 2 || len(asked) != 2 || asked[1] != box+" com.example.chat" {
		t.Errorf("选过一次就接着传，以后不再问: %v %s", asked, got)
	}
	// 框开久了才取消：照旧能弹选文件框；选成别的文件夹和没选一样
	_ = os.Chmod(file, 0)
	app.drops.refused = time.Time{}
	app.askFolder = func(int, string, string) bool {
		app.drops.last.At = time.Now().Add(-time.Minute)
		asked = append(asked, "")
		return true
	}
	got := drop() + drop()
	app.dropAsked(webpatch.MainPage, page, `{"op":"recover",`+dropAsk)
	if strings.Count(got, `"ok":false`) != 2 || len(asked) != 3 || (*said)[len(*said)-1] != "选文件框 "+file {
		t.Errorf("得到 %v %s %v", asked, got, *said)
	}
	app.drops.refused = time.Time{}
	outside := filepath.Join(home, "单.pdf")
	_ = os.WriteFile(outside, []byte("x"), 0)
	app.drops.dropped(page, []string{outside})
	app.dropAsked(webpatch.MainPage, page, `{"op":"importDrop",`+dropAsk)
	if len(asked) != 3 {
		t.Errorf("不在别的 App 文件夹里的，选文件夹没用，不问: %v", asked)
	}
}

// 一次拖好几个：只问一次，选完全都传上去；等用户点的时候别的文件照传
func TestManyDropsAskOnce(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { _, _ = io.WriteString(w, `{"path":"/tmp/x"}`) }))
	defer srv.Close()
	app, _ := pageApp(t, srv.URL)
	page, results := srv.URL+"/s/w1%3Ap1", make(chan string, 9)
	app.runPage = func(_ int, script string) { results <- script }
	box := filepath.Join(os.Getenv("HOME"), "Library/Containers/com.example.chat/Data")
	_ = os.MkdirAll(box, 0o700)
	files := []string{filepath.Join(t.TempDir(), "普通.txt")}
	_ = os.WriteFile(files[0], []byte("x"), 0o600)
	for i := range 5 {
		files = append(files, filepath.Join(box, fmt.Sprintf("%d.txt", i)))
		_ = os.WriteFile(files[i+1], []byte("x"), 0)
	}
	asked, click := make(chan bool, 9), make(chan bool)
	app.askFolder = func(int, string, string) bool {
		asked <- true
		<-click
		for _, f := range files {
			_ = os.Chmod(f, 0o600)
		}
		return true
	}
	app.drops.dropped(page, files)
	send := func(i int) {
		app.dropAsked(webpatch.MainPage, page, fmt.Sprintf(`{"op":"importDrop","id":"0123456789abcde%d","pane":"w1:p1","name":%q,"index":%d,"count":6,"tok":%q}`, i, filepath.Base(files[i]), i, strings.Repeat("a", 64)))
	}
	for i := 1; i < 6; i++ {
		go send(i)
	}
	<-asked
	time.Sleep(100 * time.Millisecond) // 五个都走到等框那一步
	go send(0)
	select {
	case got := <-results:
		if !strings.Contains(got, `abcde0"`) || !strings.Contains(got, `"ok":true`) {
			t.Errorf("等着点框时普通文件该照传: %s", got)
		}
	case <-time.After(3 * time.Second):
		t.Error("等着点框时把别的文件也挡住了")
	}
	close(click)
	for range 5 {
		if got := <-results; !strings.Contains(got, `"ok":true`) {
			t.Errorf("选完都该传上去: %s", got)
		}
	}
	if len(asked) != 0 {
		t.Error("只该问一次")
	}
}

func TestBareError(t *testing.T) {
	_, open := os.Open("/没有/客户名.pdf")
	_, get := http.Get("http://127.0.0.1:1/s/w1%3Ap1/upload")
	for _, err := range []error{open, get, &url.Error{Op: "Post", URL: "http://a/s/1", Err: open}} {
		if got := bareError(err); strings.Contains(got, "客户名") || strings.Contains(got, "/s/") || got == "" {
			t.Errorf("日志里不该有路径和网址: %s", got)
		}
	}
}

func TestPageSettings(t *testing.T) {
	app, said := pageApp(t, "http://127.0.0.1:1")
	app.tray = true
	app.pageSaid(`{"type":"menuBar","op":"query"}`)
	if want := `tnMenuBar({"supported":true,"visible":true})`; !strings.Contains((*said)[0], want) {
		t.Errorf("得到 %s", (*said)[0])
	}
	app.pageSaid(`{"type":"menuBar","op":"hide"}`)
	if s := core.LoadSettings(app.dir); app.tray || *s.Tray {
		t.Errorf("网页里拨的开关要生效并存下: %v", app.tray)
	}
	*said = nil
	app.pageSaid(`{"type":"appInfo","op":"query"}`)
	if len(*said) != 2 || !strings.Contains((*said)[0], "统计中") || !strings.Contains((*said)[1], `"cache":"0 KB"`) || !strings.Contains((*said)[1], "http://127.0.0.1:1") {
		t.Errorf("得到 %v", *said)
	}
	*said = nil
	app.pageSaid(`{"type":"别的"}`)
	app.pageSaid(`坏的`)
	if len(*said) != 0 {
		t.Errorf("不认识的不理: %v", *said)
	}
}

func TestTrayMenu(t *testing.T) {
	app, _ := pageApp(t, "http://127.0.0.1:1")
	app.ball = true
	w := core.Waitlist{}
	app.trayPick(core.TrayHubs + "personal")
	if app.trayHub != "personal" || core.LoadSettings(app.dir).TrayHub != "personal" {
		t.Errorf("看哪一类要记住: %q", app.trayHub)
	}
	app.trayPick(core.TrayHubs + "没有这类")
	if app.trayHub != "personal" {
		t.Error("不认识的类别不收")
	}
	marks := map[string]bool{}
	for _, row := range app.trayRows(w, true) {
		marks[row.Label+row.Path] = row.On
	}
	if !marks["悬浮小球"+webpatch.TrayBall] {
		t.Errorf("勾要和实际一致: %v", marks)
	}
	if _, ok := marks["刷新"+webpatch.TrayRefresh]; !ok {
		t.Error("少了刷新")
	}
}
