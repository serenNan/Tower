package core

import (
	"net/url"
	"slices"
	"strings"
)

// extraPages 是附加功能自己的、也能从链接打开的页面。
var extraPages []string

// LinkPath 认出 towermirror://open?path=/s/… 这种链接要打开哪一页；不认识的返回空串。
func LinkPath(raw string) string {
	u, err := url.Parse(raw)
	if err != nil || !strings.HasPrefix(u.Scheme, "tower") || !strings.EqualFold(u.Host, "open") {
		return ""
	}
	path := u.Query().Get("path")
	page, _, _ := strings.Cut(path, "?")
	odd := func(r rune) bool { return r <= ' ' || r == 0x7f || r == '\\' }
	if strings.ContainsFunc(path, odd) || strings.Contains(strings.ToLower(page), "%2e") || !strings.HasPrefix(path, "/") || strings.HasPrefix(path, "//") || strings.Contains(path, "..") {
		return ""
	}
	if slices.Contains([]string{"/", "/s", "/docs", "/todo"}, page) || slices.Contains(extraPages, page) {
		return path
	}
	for _, under := range []string{"/s/", "/f/", "/docs/"} {
		if strings.HasPrefix(page, under) {
			return path
		}
	}
	return ""
}
