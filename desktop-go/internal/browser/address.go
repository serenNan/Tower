// Package browser 是内置浏览器里不碰窗口的那部分：标签和公司登录空间、AI 的通信口、动作规矩、账号和遮密码。
package browser

import (
	"net"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"unicode"
)

// WebURL 只认 http 和 https。
func WebURL(text string) *url.URL {
	u, err := url.Parse(text)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" {
		return nil
	}
	return u
}

var (
	scheme   = regexp.MustCompile(`^[a-zA-Z][a-zA-Z0-9+.-]*:`)
	hostPort = regexp.MustCompile(`^[^/:]+:[0-9]+([/?#]|$)`)
	public   = regexp.MustCompile(`^(?:[a-z0-9-]+\.)+[a-z][a-z-]*$`)
	secret   = regexp.MustCompile(`(?i)([?&#;](?:[^=&#;]*(?:token|secret|pass|pwd|session|signature|credential|auth|ticket|otp|verif|captcha|card|cvv|cvc|code|pin|api_?key|access_?key)[^=&#;]*|sid|sig|key|jwt|state|nonce))=[^&#;]*`)
)

// Resolve 把地址栏里输入的东西变成网址：缺协议的补上，不像网址的拿去搜索。
func Resolve(input string) string {
	text := strings.TrimSpace(input)
	if text == "" {
		return ""
	}
	guess := WebURL("https://" + strings.TrimPrefix(text, "//"))
	named := guess != nil && (strings.Contains(guess.Hostname(), ".") || guess.Hostname() == "localhost" || strings.Contains(guess.Hostname(), ":"))
	if scheme.MatchString(text) && !(hostPort.MatchString(text) && named) {
		if u := WebURL(text); u != nil {
			return u.String()
		}
		return ""
	}
	if named && !strings.ContainsFunc(text, unicode.IsSpace) {
		return guess.String()
	}
	return "https://www.google.com/search?q=" + url.QueryEscape(text)
}

// External 说的是不是外面的网站：本机、内网和 Tower 自己的页面都不算。
func External(u *url.URL) bool {
	host := strings.ToLower(u.Hostname())
	if !public.MatchString(host) || net.ParseIP(host) != nil {
		return false
	}
	for _, end := range []string{".local", ".localhost", ".internal", ".lan"} {
		if strings.HasSuffix(host, end) {
			return false
		}
	}
	return true
}

// Target 核对 AI 给的网址，不合规矩返回 nil。
func Target(text string) *url.URL {
	odd := func(r rune) bool { return unicode.IsSpace(r) || unicode.IsControl(r) || r == '\\' }
	if len(text) > 4096 || strings.ContainsFunc(text, odd) || strings.Contains(text, "%00") {
		return nil
	}
	u := WebURL(text)
	if u == nil || u.User != nil {
		return nil
	}
	if port := u.Port(); port != "" {
		if n, err := strconv.Atoi(port); err != nil || n < 1 || n > 65535 {
			return nil
		}
	}
	u.Host = strings.ToLower(u.Host)
	if u.Path == "" {
		u.Path = "/"
	}
	return u
}

// Display 是给 AI 看的网址：登录令牌一类的参数只留名字，代填过的密码出现在哪都遮。
func Display(address string, mask *Mask) string {
	return cut(secret.ReplaceAllString(mask.HideURL(address), "$1=…"), 1000)
}

// Site 是网址里认网站的那部分：协议、主机、端口。
func Site(address string) string {
	u := WebURL(address)
	if u == nil {
		return ""
	}
	return strings.ToLower(u.Scheme + "://" + u.Host)
}

// Host 给界面和日志用。
func Host(address string) string {
	if u := WebURL(address); u != nil {
		return u.Hostname()
	}
	return ""
}

func cut(text string, most int) string {
	if runes := []rune(text); len(runes) > most {
		return string(runes[:most])
	}
	return text
}
