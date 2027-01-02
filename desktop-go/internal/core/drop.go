package core

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

const (
	DropLasts    = 30 * time.Second // 松手后这么久内页面来要才给
	dropTransfer = 5 * time.Minute  // 和页面自己等的时长一致
	dropMost     = 128
)

// Drop 是用户刚拖进来的文件，和当时那一页。
type Drop struct {
	Page  string
	Files []string
	At    time.Time
}

// DropAsk 是页面来要拖进来的第几个文件。
type DropAsk struct {
	Op    string `json:"op"` // importDrop 代读代传，recover 弹系统选文件框，另外两个是取消
	ID    string `json:"id"`
	Pane  string `json:"pane"`
	Name  string `json:"name"`
	Index int    `json:"index"`
	Count int    `json:"count"`
	Token string `json:"tok"`
}

var (
	dropID    = regexp.MustCompile(`^[0-9A-Za-z_-]{16,64}$`)
	dropToken = regexp.MustCompile(`^[0-9a-fA-F]{64}$`)
)

// ParseDropAsk 只认固定的几种请求；编号要原样写回页面脚本里，格式不对的一律不理。
func ParseDropAsk(raw string) (ask DropAsk, err error) {
	if err = json.Unmarshal([]byte(raw), &ask); err != nil {
		return ask, fmt.Errorf("拖文件的请求看不懂: %w", err)
	}
	if !dropID.MatchString(ask.ID) {
		return ask, errors.New("拖文件的请求编号不对")
	}
	return ask, nil
}

// Pick 核对页面要的就是这次拖进来的那个文件，返回它在哪。
func (d Drop) Pick(ask DropAsk, page string, now time.Time) (string, bool) {
	if d.Page == "" || page != d.Page || now.Sub(d.At) > DropLasts || len(d.Files) > dropMost {
		return "", false
	}
	if ask.Count != len(d.Files) || ask.Index < 0 || ask.Index >= len(d.Files) || filepath.Base(d.Files[ask.Index]) != ask.Name {
		return "", false
	}
	return d.Files[ask.Index], true
}

// Upload 把文件边读边传给这个会话，返回它在服务那边的位置。
func (c Config) Upload(ctx context.Context, ask DropAsk, file string) (path string, size int64, err error) {
	if ask.Pane == "" || !dropToken.MatchString(ask.Token) {
		return "", 0, errors.New("没有会话或口令")
	}
	ctx, cancel := context.WithTimeout(ctx, dropTransfer)
	defer cancel()
	before, err := os.Stat(file)
	if err != nil {
		return "", 0, err
	}
	if !before.Mode().IsRegular() || before.Size() == 0 { // 先看清再开：打开管道会一直等
		return "", 0, errors.New("不是普通文件，或者是空的")
	}
	f, err := os.Open(file)
	if err != nil {
		return "", 0, err
	}
	defer f.Close()
	size = before.Size()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.ServerURL+"/s/"+url.PathEscape(ask.Pane)+"/upload", io.LimitReader(f, size))
	if err != nil {
		return "", 0, err
	}
	req.ContentLength = size
	req.Header.Set("Origin", c.ServerURL)
	req.Header.Set("Content-Type", "application/octet-stream")
	req.Header.Set("X-Board-Token", ask.Token)
	req.Header.Set("X-Filename", strings.ReplaceAll(url.QueryEscape(ask.Name), "+", "%20"))
	c.authorize(req)
	resp, err := probeClient.Do(req)
	if err != nil {
		return "", 0, err
	}
	defer resp.Body.Close()
	var body struct {
		Path string `json:"path"`
	}
	if resp.StatusCode != http.StatusOK {
		return "", 0, fmt.Errorf("服务返回了 %d", resp.StatusCode)
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 1<<16)).Decode(&body) != nil || !strings.HasPrefix(body.Path, "/") {
		return "", 0, errors.New("服务没说传到了哪")
	}
	// 正传着被改写过，传上去的就不是用户拖的那份
	if after, err := os.Stat(file); err != nil || !os.SameFile(before, after) || after.Size() != size || !after.ModTime().Equal(before.ModTime()) {
		return "", 0, errors.New("传的时候文件被改过")
	}
	return body.Path, size, nil
}

// GuardedFolder 说这个文件是不是在别的 App 自己的文件夹里（系统默认不让外人读），是就返回要请用户选的那一层和那个 App 的标识。
func GuardedFolder(home, file string) (folder, app string) {
	for _, kind := range []string{"Containers", "Group Containers"} {
		base := filepath.Join(home, "Library", kind)
		inside, err := filepath.Rel(base, file)
		app, rest, deep := strings.Cut(inside, string(filepath.Separator))
		if home == "" || err != nil || !deep || app == ".." {
			continue
		}
		if kind == "Containers" && strings.HasPrefix(rest, "Data"+string(filepath.Separator)) {
			return filepath.Join(base, app, "Data"), app
		}
		return filepath.Join(base, app), app
	}
	return "", ""
}

// Readable 试着打开一下。
func Readable(file string) bool {
	f, err := os.Open(file)
	if err != nil {
		return false
	}
	_ = f.Close()
	return true
}
