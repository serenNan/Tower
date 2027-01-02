package browser

import (
	"context"
	_ "embed"
	"slices"
	"time"
)

//go:embed page_using.js
var usingJS string

// watchHidden 每分钟看一次有没有该放掉的网页。
func (b *Browser) watchHidden() {
	b.resting.Do(func() {
		go func() {
			for range time.Tick(min(time.Minute, b.Hidden/2)) {
				b.rest(time.Now())
			}
		}()
	})
}

func (b *Browser) rest(now time.Time) {
	b.keep(now)
	b.mu.Lock()
	var due []int
	for id, p := range b.pages {
		if p.shown.IsZero() {
			p.shown = now
		}
		if now.Sub(p.shown) >= b.Hidden {
			due = append(due, id)
		}
	}
	b.mu.Unlock()
	if len(due) == 0 || b.stage.Sounding() { // 分不清是哪一页在出声，就都先留着
		return
	}
	for _, id := range due {
		if b.wanted(id, now) {
			continue
		}
		if b.using(id) {
			b.stay(now, &Tab{ID: id}) // 过十分钟再问，不每分钟去吵它
			continue
		}
		b.drawing.Lock() // 问的那一会儿用户可能又打开了；重画也要这把锁，不会和它撞上
		if !b.wanted(id, now) {
			b.drop(id)
			b.Log("收着没用的网页放掉了一个，再打开时重新载入")
		}
		b.drawing.Unlock()
	}
}

// stay 让这几个网页从 now 起再留十分钟。
func (b *Browser) stay(now time.Time, tabs ...*Tab) {
	b.mu.Lock()
	defer b.mu.Unlock()
	for _, t := range tabs {
		if p := b.pages[t.ID]; p != nil {
			p.shown = now
		}
	}
}

// listen 换上新页面时开始留意用户打没打字。
func (b *Browser) listen(id int) {
	ctx, stop := context.WithTimeout(context.Background(), 3*time.Second)
	defer stop()
	_, _ = b.stage.Run(ctx, id, usingJS, map[string]any{"watch": true, "quiet": true})
}

// keep 给正开着的那个会话的网页记上时间，十分钟从收起那会儿算起。
func (b *Browser) keep(now time.Time) {
	b.mu.Lock()
	pane := b.pane
	b.mu.Unlock()
	if pane == "" || !b.store.Open(pane) {
		return
	}
	b.stay(now, b.store.Group(pane).Tabs...)
}

// wanted 说这个网页还要不要：会话正开着面板、AI 十分钟内用过、还在下载东西。
func (b *Browser) wanted(id int, now time.Time) bool {
	g, ok := b.store.Holder(id)
	open := ok && b.store.Open(g.Pane)
	here := ok && b.store.Group(g.Pane).Index(id) >= 0 // 换过公司的，原来那家的标签不算开着
	b.mu.Lock()
	defer b.mu.Unlock()
	p, s := b.pages[id], b.sessions[g.Pane]
	return p == nil || open && here && b.pane == g.Pane ||
		ok && s != nil && (s.busy || !s.used.IsZero() && now.Sub(s.used) < idle) ||
		slices.ContainsFunc(p.files, func(f *file) bool { return f.state == "started" })
}

// using 问网页自己还在不在用；问不出来也算在用。
func (b *Browser) using(id int) bool {
	if p := b.page(id); p.URL == "" {
		return p.going != "" // 还没打开过的，网址只在这里有，放掉就没了
	}
	ctx, stop := context.WithTimeout(context.Background(), 3*time.Second)
	defer stop()
	said, err := b.stage.Run(ctx, id, usingJS, map[string]any{"watch": false, "quiet": true})
	return err != nil || said != "false"
}
