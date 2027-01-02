package core

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const askID, askToken = "0123456789abcdef", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

func TestDropPickOnlyWhatWasDropped(t *testing.T) {
	now := time.Now()
	d := Drop{Page: "http://tower.test/s/w1", Files: []string{"/a/甲.pdf", "/b/乙.pdf"}, At: now}
	good := DropAsk{Name: "乙.pdf", Index: 1, Count: 2}
	if file, ok := d.Pick(good, d.Page, now); !ok || file != "/b/乙.pdf" {
		t.Fatalf("该给的没给: %q", file)
	}
	for why, try := range map[string]func() bool{
		"换了会话": func() bool { _, ok := d.Pick(good, "http://tower.test/s/w2", now); return ok },
		"过了时间": func() bool { _, ok := d.Pick(good, d.Page, now.Add(time.Minute)); return ok },
		"名字不对": func() bool { _, ok := d.Pick(DropAsk{Name: "甲.pdf", Index: 1, Count: 2}, d.Page, now); return ok },
		"个数不对": func() bool { _, ok := d.Pick(DropAsk{Name: "乙.pdf", Index: 1, Count: 1}, d.Page, now); return ok },
		"序号越界": func() bool { _, ok := d.Pick(DropAsk{Name: "乙.pdf", Index: 2, Count: 2}, d.Page, now); return ok },
		"没拖过":  func() bool { _, ok := Drop{}.Pick(good, "", now); return ok },
	} {
		if try() {
			t.Errorf("%s，不该给", why)
		}
	}
}

func TestDropAskChecksID(t *testing.T) {
	if _, err := ParseDropAsk(`{"op":"importDrop","id":"0123456789');alert(1)//"}`); err == nil {
		t.Error("编号会写进页面脚本，不能放过")
	}
	if ask, err := ParseDropAsk(`{"op":"recover","id":"` + askID + `","index":1}`); err != nil || ask.Index != 1 {
		t.Errorf("正常的要认: %v", err)
	}
}

func TestUploadStreamsTheFile(t *testing.T) {
	file := filepath.Join(t.TempDir(), "报价 单.pdf")
	_ = os.WriteFile(file, []byte("hello"), 0o600)
	var seen, body string
	change := false
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		body = string(raw)
		seen = strings.Join([]string{r.URL.EscapedPath(), r.Header.Get("Origin"), r.Header.Get("X-Board-Token"), r.Header.Get("X-Filename")}, " ")
		if change {
			_ = os.WriteFile(file, []byte("changed"), 0o600)
		}
		_, _ = io.WriteString(w, `{"path":"/tmp/x.pdf"}`)
	}))
	defer srv.Close()
	cfg := Config{ServerURL: srv.URL}
	ask := DropAsk{Pane: "w1:p1", Name: "报价 单.pdf", Token: askToken}
	path, size, err := cfg.Upload(context.Background(), ask, file)
	if err != nil || path != "/tmp/x.pdf" || size != 5 || body != "hello" {
		t.Fatalf("没传对: %q %d %q %v", path, size, body, err)
	}
	if want := "/s/w1:p1/upload " + srv.URL + " " + askToken + " %E6%8A%A5%E4%BB%B7%20%E5%8D%95.pdf"; seen != want {
		t.Errorf("得到 %q\n应是 %q", seen, want)
	}
	change = true
	if _, _, err := cfg.Upload(context.Background(), ask, file); err == nil {
		t.Error("传的时候被改过，不能算成")
	}
	if _, _, err := cfg.Upload(context.Background(), ask, t.TempDir()); err == nil {
		t.Error("文件夹不能传")
	}
}

func TestGuardedFolder(t *testing.T) {
	for file, want := range map[string]string{
		"/Users/a/Library/Containers/com.example.chat/Data/Documents/x/单.pdf": "/Users/a/Library/Containers/com.example.chat/Data",
		"/Users/a/Library/Containers/com.example.chat/单.pdf":                  "/Users/a/Library/Containers/com.example.chat",
		"/Users/a/Library/Group Containers/g.example/x/单.pdf":                 "/Users/a/Library/Group Containers/g.example",
		"/Users/a/Library/Containers/单.pdf":                                   "",
		"/Users/a/Library/ContainersX/com.example.chat/单.pdf":                 "",
		"/Users/a/Downloads/单.pdf":                                            "",
	} {
		if got, _ := GuardedFolder("/Users/a", file); got != want {
			t.Errorf("%s 得到 %q，要 %q", file, got, want)
		}
	}
	if got, _ := GuardedFolder("", "/Library/Containers/a/b"); got != "" {
		t.Errorf("不知道个人文件夹在哪就不猜: %q", got)
	}
}
