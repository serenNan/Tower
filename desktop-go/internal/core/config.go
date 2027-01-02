// Package core 是与窗口框架无关的底座：以后换框架，这里原样保留。
package core

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"strings"
)

const (
	DefaultServerURL = "http://127.0.0.1:8792"
	DefaultWidth     = 1280
	DefaultHeight    = 840
	MinWidth         = 420
	MinHeight        = 600

	startPath    = "/s"
	settingsFile = "settings.json"
	maxSide      = 10000
)

// Config 是本次运行用的配置。
type Config struct {
	ServerURL    string
	Token        string // 公网令牌，只发给 https 地址
	WindowWidth  int
	WindowHeight int
}

// Settings 是存在本机的设置，下次打开接着用。
type Settings struct {
	ServerURL string   `json:"serverUrl,omitempty"`
	Servers   []string `json:"servers,omitempty"` // 能用的几个地址，连不上时换着试
	Lock      bool     `json:"lock,omitempty"`    // 启动时、离开五分钟后要验指纹或密码
	Width     int      `json:"width,omitempty"`
	Height    int      `json:"height,omitempty"`
	Notify    *bool    `json:"notify,omitempty"` // 没选过就按默认
	Tray      *bool    `json:"tray,omitempty"`
	TrayHub   string   `json:"trayHub,omitempty"` // 菜单栏清单只看哪一类
	Ball      *bool    `json:"ball,omitempty"`
	BallMusic *bool    `json:"ballMusic,omitempty"` // 小球跟着音乐动，没写就动
	BallDodge *bool    `json:"ballDodge,omitempty"` // 小球挡住东西时自己让开，没写就不让
	BallPlace *Place   `json:"ballPlace,omitempty"` // 没拖过就放默认位置
	Agent     *bool    `json:"agent,omitempty"`     // 让会话 AI 操作网页
	Bookmarks *bool    `json:"bookmarks,omitempty"` // 书签送到已配对的手机，没写就送

	more map[string]json.RawMessage // 文件里上面没有的项：附加功能存的，或者新版本写的，存的时候原样带回去
}

// SettingsDir 返回当前用户的设置目录。
func SettingsDir() (string, error) {
	base, err := os.UserConfigDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(base, "TowerLite"), nil
}

// LoadSettings 读设置；没有或读坏了就当没设过。
func LoadSettings(dir string) Settings {
	var s Settings
	raw, err := os.ReadFile(filepath.Join(dir, settingsFile))
	if err != nil || json.Unmarshal(raw, &s) != nil || json.Unmarshal(raw, &s.more) != nil {
		return Settings{}
	}
	return s
}

// Extra 读附加功能存的一项；没存过就不动 into。
func (s Settings) Extra(key string, into any) {
	if raw, ok := s.more[key]; ok {
		_ = json.Unmarshal(raw, into)
	}
}

// SetExtra 存附加功能的一项。名字不能和上面已有的重。
func (s *Settings) SetExtra(key string, value any) {
	raw, err := json.Marshal(value)
	if err != nil {
		return
	}
	if s.more == nil {
		s.more = map[string]json.RawMessage{}
	}
	s.more[key] = raw
}

// all 是要写进文件的全部：自己这几项，加上认不得的。
func (s Settings) all() (map[string]json.RawMessage, error) {
	raw, err := json.Marshal(s)
	if err != nil {
		return nil, err
	}
	all := map[string]json.RawMessage{}
	if err := json.Unmarshal(raw, &all); err != nil {
		return nil, err
	}
	for key, value := range s.more {
		if !ownKeys[strings.ToLower(key)] { // 读的时候不分大小写，写回去就会盖掉新值
			all[key] = value
		}
	}
	return all, nil
}

var ownKeys = func() map[string]bool {
	keys := map[string]bool{}
	for _, field := range reflect.VisibleFields(reflect.TypeFor[Settings]()) {
		if name, _, _ := strings.Cut(field.Tag.Get("json"), ","); name != "" {
			keys[strings.ToLower(name)] = true
		}
	}
	return keys
}()

// Save 先写临时文件再换上，中途退出不会留半截。
func (s Settings) Save(dir string) error {
	all, err := s.all()
	if err != nil {
		return err
	}
	raw, err := json.MarshalIndent(all, "", "  ")
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	tmp := filepath.Join(dir, settingsFile+".tmp")
	if err := os.WriteFile(tmp, raw, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, filepath.Join(dir, settingsFile))
}

// LoadConfig 的服务地址按「环境变量 TOWER_URL > 存下的设置 > 本机默认」取第一个合法的。
func LoadConfig(dir string) Config {
	saved := LoadSettings(dir)
	cfg := Config{ServerURL: DefaultServerURL, WindowWidth: DefaultWidth, WindowHeight: DefaultHeight}
	for _, raw := range []string{os.Getenv("TOWER_URL"), saved.ServerURL} {
		if server, err := ParseServerURL(raw); err == nil {
			cfg.ServerURL = server
			break
		}
	}
	if saved.Width >= MinWidth && saved.Width <= maxSide && saved.Height >= MinHeight && saved.Height <= maxSide {
		cfg.WindowWidth, cfg.WindowHeight = saved.Width, saved.Height
	}
	return cfg
}

// ParseServerURL 把用户填的地址整理成 scheme://host[:port]，只认 http(s)。
func ParseServerURL(raw string) (string, error) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return "", errors.New("请填写服务地址")
	}
	if !strings.Contains(raw, "://") {
		raw = guessScheme(raw) + "://" + raw
	}
	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil {
		return "", errors.New("地址格式不对，例如 http://192.0.2.10:8792")
	}
	return origin(u), nil
}

// 没写开头的：公网中转的域名只有加密的能进，其余按局域网算
func guessScheme(raw string) string {
	host, _, _ := strings.Cut(strings.ToLower(raw), "/")
	if strings.HasSuffix(host, ".trycloudflare.com") || strings.HasSuffix(host, ".ts.net") {
		return "https"
	}
	return "http"
}

// origin 按浏览器的写法整理：小写、去掉默认端口，否则会把自己的页面认成外链。
func origin(u *url.URL) string {
	host := strings.ToLower(u.Host)
	switch u.Scheme {
	case "http":
		host = strings.TrimSuffix(host, ":80")
	case "https":
		host = strings.TrimSuffix(host, ":443")
	}
	return u.Scheme + "://" + host
}

// authorize 给公网地址带上令牌；局域网和本机不带。
func (c Config) authorize(req *http.Request) {
	if c.Token != "" && req.URL.Scheme == "https" && c.sameServer(req.URL.String()) {
		req.Header.Set("Authorization", "Bearer "+c.Token)
	}
}

// TargetURL 是连上以后打开的会话首页。
func (c Config) TargetURL() string { return c.ServerURL + startPath }

// ResumeURL 优先回到断开前那一页；不是本服务的地址就回首页。
func (c Config) ResumeURL(last string) string {
	if c.sameServer(last) {
		return last
	}
	return c.TargetURL()
}

func (c Config) sameServer(raw string) bool {
	u, err := url.Parse(raw)
	return err == nil && u.Host != "" && origin(u) == c.ServerURL
}
