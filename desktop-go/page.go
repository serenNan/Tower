package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"log"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"sync"
	"time"

	"tower-lite/internal/core"
	"tower-lite/internal/webpatch"
)

// 会话网页来找外壳办的事：网页设置里的几块开关，读不了的拖入文件。

var errNotDropped = errors.New("对不上刚拖进来的文件")

// drops 记着用户刚拖进来的文件和正在传的几个。
type drops struct {
	mu   sync.Mutex
	last core.Drop
	jobs map[string]context.CancelFunc
	turn chan struct{} // 同时最多传三个

	asking  sync.Mutex // 一次拖好几个也只问一次
	refused time.Time  // 上次点取消的时候
}

func newDrops() *drops {
	return &drops{jobs: map[string]context.CancelFunc{}, turn: make(chan struct{}, 3)}
}

func (d *drops) dropped(page string, files []string) {
	d.mu.Lock()
	d.last = core.Drop{Page: page, Files: files, At: time.Now()}
	d.mu.Unlock()
}

func (d *drops) pick(ask core.DropAsk, page string) (string, bool) {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.last.Pick(ask, page, time.Now())
}

// renew 给这次拖进来的重新计时：刚才在等用户点框，不该算过期。
func (d *drops) renew(page, file string) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.last.Page == page && slices.Contains(d.last.Files, file) {
		d.last.At = time.Now()
	}
}

func (d *drops) begin(id string) context.Context {
	ctx, cancel := context.WithCancel(context.Background())
	d.mu.Lock()
	d.jobs[id] = cancel
	d.mu.Unlock()
	return ctx
}

func (d *drops) end(id string) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if cancel := d.jobs[id]; cancel != nil {
		cancel()
		delete(d.jobs, id)
	}
}

func (a *App) dropAsked(which int, page, raw string) {
	ask, err := core.ParseDropAsk(raw)
	if err != nil {
		log.Print(err)
		return
	}
	switch ask.Op {
	case "importCancel":
		a.drops.end(ask.ID)
	case "importDrop":
		result := struct {
			ID   string `json:"id"`
			Pane string `json:"pane"`
			OK   bool   `json:"ok"`
			Path string `json:"path"`
			Size int64  `json:"size"`
		}{ID: ask.ID, Pane: ask.Pane}
		result.Path, result.Size, err = a.sendDrop(which, ask, page)
		if result.OK = err == nil; !result.OK {
			webpatch.Note("拖进来的文件没读成，改用选文件框: " + bareError(err))
		}
		text, _ := json.Marshal(result)
		a.runPage(which, "window.towerDropImportResult&&window.towerDropImportResult("+string(text)+")")
	case "recover":
		if file, ok := a.drops.pick(ask, page); ok {
			a.pickDropped(which, ask.ID, file)
		} else {
			a.runPage(which, "window.towerDropAccessCancel&&window.towerDropAccessCancel("+quoteJS(ask.ID)+")")
		}
	}
}

func (a *App) sendDrop(which int, ask core.DropAsk, page string) (string, int64, error) {
	file, ok := a.drops.pick(ask, page)
	if !ok {
		return "", 0, errNotDropped
	}
	ctx := a.drops.begin(ask.ID)
	defer a.drops.end(ask.ID)
	path, size, err := a.upload(ctx, ask, file)
	if errors.Is(err, fs.ErrPermission) && a.askedFolder(ctx, which, page, file) {
		return a.upload(ctx, ask, file)
	}
	return path, size, err
}

// upload 排上队才传；等用户点框的时候不占名额，别的文件照传。
func (a *App) upload(ctx context.Context, ask core.DropAsk, file string) (string, int64, error) {
	select {
	case a.drops.turn <- struct{}{}:
	case <-ctx.Done():
		return "", 0, ctx.Err()
	}
	defer func() { <-a.drops.turn }()
	return a.config().Upload(ctx, ask, file)
}

// askedFolder 在系统不让读别的 App 存的文件时，请用户选一次那个 App 的文件夹；选过系统就一直记着，以后拖进来直接能读。
func (a *App) askedFolder(ctx context.Context, which int, page, file string) bool {
	home, _ := os.UserHomeDir()
	folder, from := core.GuardedFolder(home, file)
	if folder == "" {
		return false
	}
	a.drops.asking.Lock()
	defer a.drops.asking.Unlock()
	if core.Readable(file) { // 排队的时候前一个文件已经问到了
		return true
	}
	if ctx.Err() != nil || time.Since(a.drops.refused) < core.DropLasts {
		return false
	}
	yes := a.askFolder(which, folder, from)
	can := core.Readable(file) // 选成别的文件夹也读不了，和没选一样
	if !can {
		a.drops.refused = time.Now()
	}
	a.drops.renew(page, file)
	webpatch.Note(fmt.Sprintf("请用户选一次 %s 的文件夹: 选了 %v，现在读得了 %v", from, yes, can))
	return can
}

// bareError 去掉错误里的文件路径和网址，里面常有客户名、会话号。
func bareError(err error) string {
	if at := (*url.Error)(nil); errors.As(err, &at) {
		err = at.Err // 里面可能还裹着文件错误
	}
	if at := (*fs.PathError)(nil); errors.As(err, &at) {
		return at.Op + " " + at.Err.Error()
	}
	return err.Error()
}

// pageSaid 处理网页设置里那几块：先照办，再把现在的样子告诉网页。
func (a *App) pageSaid(raw string) {
	say, err := core.ParsePageSay(raw)
	if err != nil {
		log.Print(err)
		return
	}
	a.mu.Lock()
	tray := a.tray
	a.mu.Unlock()
	switch say.Type {
	case "menuBar":
		if on, change := say.Turn(tray); change {
			a.setTray(on)
		}
		a.tellSwitches()
	case "settings":
		a.openPrefs()
	case "appInfo":
		a.tellInfo("统计中…")
		a.tellInfo(core.Size(core.FolderSize(cacheDir())))
	default:
		if slices.ContainsFunc(a.extras, func(one extra) bool { return one.said(say) }) {
			a.tellSwitches()
		}
	}
}

// tellSwitches 让网页设置里的开关和实际一致；从别处拨的也要叫它一次。
func (a *App) tellSwitches() {
	a.mu.Lock()
	tray := map[string]bool{"visible": a.tray, "supported": true}
	a.mu.Unlock()
	text, _ := json.Marshal(tray)
	script := "window.tnMenuBar&&window.tnMenuBar(" + string(text) + ")"
	for _, one := range a.extras {
		script += ";" + one.switches()
	}
	a.runPage(webpatch.MainPage, script)
}

func (a *App) tellInfo(cache string) {
	text, _ := json.Marshal(map[string]any{"supported": true, "state": map[string]string{
		"server": a.config().ServerURL, "state": "已连接", "version": webpatch.BundleValue("CFBundleShortVersionString"), "cache": cache}})
	a.runPage(webpatch.MainPage, "window.tnApp&&window.tnApp("+string(text)+")")
}

// cacheDir 是系统网页组件放缓存的地方。
func cacheDir() string {
	base, err := os.UserCacheDir()
	id := webpatch.BundleValue("CFBundleIdentifier")
	if err != nil || id == "" {
		return ""
	}
	return filepath.Join(base, id)
}
