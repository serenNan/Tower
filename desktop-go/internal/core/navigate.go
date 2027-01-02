package core

import (
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// NavAction 是窗口里点开一个地址时的去向。
type NavAction int

const (
	NavBlock    NavAction = iota // 不打开
	NavAllow                     // 在本窗口打开
	NavExternal                  // 交给系统默认浏览器
)

// DecideNavigation 决定地址去哪：Tower 自己的页面留在窗口里，外链交给系统浏览器。
func DecideNavigation(cfg Config, raw string, mainFrame, newWindow bool) NavAction {
	u, err := url.Parse(raw)
	if err != nil {
		return NavBlock
	}
	if !newWindow && (!mainFrame || isShellPage(u) || cfg.sameServer(raw)) {
		return NavAllow
	}
	switch u.Scheme {
	case "http", "https", "mailto":
		return NavExternal
	}
	return NavBlock
}

// isShellPage 认出启动页（Mac 与 Windows 的内置地址不同）和页面自己生成的内容。
func isShellPage(u *url.URL) bool {
	switch u.Scheme {
	case "wails", "about", "blob":
		return true
	}
	return u.Scheme == "http" && u.Host == "wails.localhost"
}

// DownloadPath 给下载文件定位置：去掉名字里的目录部分，重名就加序号，不覆盖已有文件。
func DownloadPath(dir, name string) string {
	name = name[strings.LastIndexAny(name, `/\`)+1:]
	name = strings.TrimLeft(name, ".")
	if name == "" {
		name = "下载文件"
	}
	ext := filepath.Ext(name)
	stem := strings.TrimSuffix(name, ext)
	path := filepath.Join(dir, name)
	for i := 1; ; i++ {
		if _, err := os.Lstat(path); err != nil {
			return path
		}
		path = filepath.Join(dir, stem+" ("+strconv.Itoa(i)+")"+ext)
	}
}
