package core

import (
	"os"
	"path/filepath"
	"testing"
)

func TestParseServerURL(t *testing.T) {
	good := map[string]string{
		"http://127.0.0.1:18792/extra/": "http://127.0.0.1:18792",
		" https://tower.example.com ":   "https://tower.example.com",
		"192.0.2.10:8792":               "http://192.0.2.10:8792",
		"HTTP://Tower.Local:8792":       "http://tower.local:8792",
		"https://tower.example.com:443": "https://tower.example.com",
		"http://tower.example.com:80/":  "http://tower.example.com",
		"http://tower.example.com:8080": "http://tower.example.com:8080",
		"http://[::1]:80":               "http://[::1]",
	}
	for raw, want := range good {
		got, err := ParseServerURL(raw)
		if err != nil || got != want {
			t.Errorf("ParseServerURL(%q) = %q, %v; want %q", raw, got, err, want)
		}
	}
	for _, raw := range []string{"", "javascript:alert(1)", "file:///etc/hosts", "ftp://x", "http://", "http://user:pw@host:1"} {
		if got, err := ParseServerURL(raw); err == nil {
			t.Errorf("ParseServerURL(%q) 应该报错，得到 %q", raw, got)
		}
	}
}

func TestLoadConfigPriority(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("TOWER_URL", "")
	if got := LoadConfig(dir).TargetURL(); got != "http://127.0.0.1:8792/s" {
		t.Fatalf("默认地址不对: %s", got)
	}
	if err := (Settings{ServerURL: "http://192.0.2.10:8792"}).Save(dir); err != nil {
		t.Fatal(err)
	}
	if got := LoadConfig(dir).ServerURL; got != "http://192.0.2.10:8792" {
		t.Fatalf("应读到保存的地址: %s", got)
	}
	t.Setenv("TOWER_URL", "http://127.0.0.1:18792")
	if got := LoadConfig(dir).ServerURL; got != "http://127.0.0.1:18792" {
		t.Fatalf("环境变量应优先: %s", got)
	}
	t.Setenv("TOWER_URL", "javascript:alert(1)")
	if got := LoadConfig(dir).ServerURL; got != "http://192.0.2.10:8792" {
		t.Fatalf("环境变量非法时应退回保存的地址: %s", got)
	}
}

func TestSettingsBrokenFileAndWindowSize(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, settingsFile), []byte("{坏的"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("TOWER_URL", "")
	cfg := LoadConfig(dir)
	if cfg.ServerURL != DefaultServerURL || cfg.WindowWidth != DefaultWidth || cfg.WindowHeight != DefaultHeight {
		t.Fatalf("坏文件应回到默认: %+v", cfg)
	}
	if err := (Settings{Width: 1500, Height: 900}).Save(dir); err != nil {
		t.Fatal(err)
	}
	if cfg = LoadConfig(dir); cfg.WindowWidth != 1500 || cfg.WindowHeight != 900 {
		t.Fatalf("窗口大小没记住: %+v", cfg)
	}
	if err := (Settings{Width: 10, Height: 99999}).Save(dir); err != nil {
		t.Fatal(err)
	}
	if cfg = LoadConfig(dir); cfg.WindowWidth != DefaultWidth || cfg.WindowHeight != DefaultHeight {
		t.Fatalf("离谱的窗口大小应忽略: %+v", cfg)
	}
}

// 附加功能存的项，换成不带附加功能的那份打开、改了别的设置，也要原样留着。
func TestSettingsKeepUnknownItems(t *testing.T) {
	dir := t.TempDir()
	old := `{"ball":true,"width":1500,"Width":1600,"demo":{"on":true},"list":[1,2]}`
	if err := os.WriteFile(filepath.Join(dir, settingsFile), []byte(old), 0o600); err != nil {
		t.Fatal(err)
	}
	s := LoadSettings(dir)
	s.Ball, s.Width = nil, 1400
	s.SetExtra("width", 1) // 和自己的项重名不算
	if err := s.Save(dir); err != nil {
		t.Fatal(err)
	}
	s = LoadSettings(dir)
	var demo struct{ On bool }
	var list []int
	s.Extra("demo", &demo)
	s.Extra("list", &list)
	if !demo.On || len(list) != 2 || s.Width != 1400 || s.Ball != nil {
		t.Errorf("%+v %v %+v", demo, list, s)
	}
}
