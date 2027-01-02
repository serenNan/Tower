package core

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDecideNavigation(t *testing.T) {
	cfg := Config{ServerURL: "http://127.0.0.1:8792"}
	cases := []struct {
		url               string
		mainFrame, newWin bool
		want              NavAction
	}{
		{"http://127.0.0.1:8792/s?id=1", true, false, NavAllow},
		{"wails://wails/", true, false, NavAllow},
		{"http://wails.localhost/", true, false, NavAllow},
		{"about:blank", true, false, NavAllow},
		{"blob:http://127.0.0.1:8792/x", true, false, NavAllow},
		{"https://example.com/", true, false, NavExternal},
		{"http://127.0.0.1.example.com:8792/", true, false, NavExternal},
		{"http://127.0.0.1:9999/", true, false, NavExternal},
		{"mailto:a@example.com", true, false, NavExternal},
		{"file:///etc/hosts", true, false, NavBlock},
		{"javascript:alert(1)", true, false, NavBlock},
		{"https://example.com/", false, false, NavAllow},
		{"https://example.com/", false, true, NavExternal},
		{"http://127.0.0.1:8792/doc", true, true, NavExternal},
		{"about:blank", true, true, NavBlock},
		{"file:///etc/hosts", false, true, NavBlock},
		{"::坏地址", true, true, NavBlock},
	}
	for _, c := range cases {
		if got := DecideNavigation(cfg, c.url, c.mainFrame, c.newWin); got != c.want {
			t.Errorf("DecideNavigation(%q, main=%v, new=%v) = %v; want %v", c.url, c.mainFrame, c.newWin, got, c.want)
		}
	}
}

// 用户带着默认端口填地址，浏览器报回来的地址不带端口，也要认得是自己的页面。
func TestDefaultPortIsSameServer(t *testing.T) {
	server, err := ParseServerURL("https://tower.example.com:443")
	if err != nil {
		t.Fatal(err)
	}
	for _, page := range []string{"https://tower.example.com/s", "https://tower.example.com:443/s"} {
		if got := DecideNavigation(Config{ServerURL: server}, page, true, false); got != NavAllow {
			t.Errorf("%s 应留在窗口里，得到 %v", page, got)
		}
	}
}

func TestResumeURLOnlySameServer(t *testing.T) {
	cfg := Config{ServerURL: "http://127.0.0.1:8792"}
	if got := cfg.ResumeURL("http://127.0.0.1:8792/s?id=7#x"); got != "http://127.0.0.1:8792/s?id=7#x" {
		t.Fatalf("应回到断开前那一页: %s", got)
	}
	for _, bad := range []string{"", "https://example.com/", "wails://wails/"} {
		if got := cfg.ResumeURL(bad); got != cfg.TargetURL() {
			t.Fatalf("%q 应回首页，得到 %s", bad, got)
		}
	}
}

func TestDownloadPath(t *testing.T) {
	dir := t.TempDir()
	if got := DownloadPath(dir, "报告.pdf"); got != filepath.Join(dir, "报告.pdf") {
		t.Fatal(got)
	}
	for _, name := range []string{"报告.pdf", "报告 (1).pdf"} {
		if err := os.WriteFile(filepath.Join(dir, name), nil, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	if got := DownloadPath(dir, "报告.pdf"); got != filepath.Join(dir, "报告 (2).pdf") {
		t.Fatal(got)
	}
	for raw, want := range map[string]string{"../../.zshrc": "zshrc", "a/b\\c.txt": "c.txt", "": "下载文件", "..": "下载文件"} {
		if got := DownloadPath(dir, raw); got != filepath.Join(dir, want) {
			t.Errorf("DownloadPath(%q) = %q; want %q", raw, got, want)
		}
	}
}
