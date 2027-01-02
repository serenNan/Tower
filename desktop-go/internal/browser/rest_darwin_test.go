package browser

import (
	"slices"
	"testing"
	"time"
)

func TestHiddenPagesLetGo(t *testing.T) {
	open := func(t *testing.T) (*Browser, *fake, int) {
		b, f, _ := setup(t)
		b.sessions["w1:p1"].used = time.Time{}
		_ = b.store.SetOpen("w1:p1", true)
		b.Render()
		b.Pick("go", 0, "https://a.example.com")
		id := b.store.Group("w1:p1").Tab().ID
		waitFor(t, "网页载好", func() bool { p := b.page(id); return p.URL != "" && !p.Loading })
		b.rest(time.Now()) // 每分钟那一遍，记下正开着
		return b, f, id
	}
	live := func(b *Browser, id int) bool { b.mu.Lock(); defer b.mu.Unlock(); return b.pages[id] != nil }
	later := func(b *Browser, after time.Duration) { b.rest(time.Now().Add(after)) }

	t.Run("开着的不放", func(t *testing.T) {
		b, _, id := open(t)
		later(b, time.Hour)
		if !live(b, id) {
			t.Error("正看着的网页被放掉了")
		}
	})
	for name, hide := range map[string]func(*Browser){
		"收起":     func(b *Browser) { b.Pick("hide", 0, "") },
		"切到别的会话": func(b *Browser) { b.Visit("w1:p2") },
	} {
		t.Run(name, func(t *testing.T) {
			b, f, id := open(t)
			later(b, time.Hour) // 开了一小时才收起，十分钟从收起算
			hide(b)
			start := time.Hour
			later(b, start+9*time.Minute)
			if !live(b, id) {
				t.Fatal("没到十分钟就放了")
			}
			later(b, start+11*time.Minute)
			if live(b, id) || !slices.Contains(f.did, "close") {
				t.Fatal("过了十分钟还留着", f.did)
			}
			f.did = nil
			_ = b.store.SetOpen("w1:p1", true)
			b.Visit("")
			b.Visit("w1:p1")
			if !slices.Contains(f.did, "open https://a.example.com") {
				t.Error("再打开要回到原来的网址", f.did)
			}
		})
	}
	for name, busy := range map[string]func(*Browser, *fake, int){
		"网页说还在用": func(_ *Browser, f *fake, _ int) { f.using = "true" },
		"问不出来":   func(_ *Browser, f *fake, _ int) { f.using = "" },
		"AI 刚用过": func(b *Browser, _ *fake, _ int) { b.sessions["w1:p1"].used = time.Now().Add(time.Hour) },
		"有声音":    func(_ *Browser, f *fake, _ int) { f.sound = true },
		"正在下载":   func(b *Browser, _ *fake, id int) { b.Downloaded(id, "/tmp/甲.zip", "started") },
	} {
		t.Run(name, func(t *testing.T) {
			b, f, id := open(t)
			b.Pick("hide", 0, "")
			busy(b, f, id)
			later(b, time.Hour)
			if !live(b, id) {
				t.Error("还在用着就放掉了")
			}
		})
	}
	t.Run("AI 用完归还，从那时算起", func(t *testing.T) {
		b, f, id := open(t)
		b.OpenURL("https://b.example.com")
		other := b.store.Group("w1:p1").Tab().ID
		b.Pick("hide", 0, "")
		b.mu.Lock()
		for _, p := range b.pages {
			p.shown = time.Now().Add(-time.Hour)
		}
		b.mu.Unlock()
		s := b.sessions["w1:p1"]
		b.handle(s, Request{Pane: "w1:p1", SID: "s1", Action: "snapshot"})
		b.handle(s, Request{Pane: "w1:p1", SID: "s1", Action: "release"})
		_ = b.store.SetOpen("w1:p1", false)
		later(b, 5*time.Minute)
		if !live(b, id) || !live(b, other) {
			t.Error("AI 刚归还就放掉了", f.did)
		}
	})
	t.Run("留下的过十分钟才再问", func(t *testing.T) {
		b, f, _ := open(t)
		b.Pick("hide", 0, "")
		n := 0
		f.using, f.asked = "true", func() { n++ }
		later(b, time.Hour)
		later(b, time.Hour+time.Minute)
		later(b, time.Hour+11*time.Minute)
		if n != 2 {
			t.Error("问了", n, "次")
		}
	})
	t.Run("问的时候又打开了", func(t *testing.T) {
		b, f, id := open(t)
		b.Pick("hide", 0, "")
		f.asked = func() { _ = b.store.SetOpen("w1:p1", true); b.Render() }
		later(b, time.Hour)
		if !live(b, id) {
			t.Error("用户已经又打开了")
		}
	})
}
