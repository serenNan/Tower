package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"sync/atomic"
	"testing"

	"tower-lite/internal/core"
)

type watchDemo struct {
	inbox string
	down  atomic.Bool
}

func (d *watchDemo) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	switch {
	case d.down.Load():
		http.Error(w, "停了", http.StatusServiceUnavailable)
	case r.URL.Path == "/notify-inbox":
		fmt.Fprintf(w, `{"items":[%s]}`, d.inbox)
	default:
		fmt.Fprint(w, `{"running":2,"items":[{"pane":"w1:p1","title":"演示"}]}`)
	}
}

func watching(t *testing.T, d *watchDemo) (c *companion, sent *[]string, trays *[]bool) {
	t.Helper()
	srv := httptest.NewServer(d)
	t.Cleanup(srv.Close)
	t.Setenv("TOWER_URL", srv.URL)
	t.Setenv("HOME", t.TempDir())
	app := NewApp(t.TempDir())
	app.notify, app.allowed, app.tray = true, true, true
	sent, trays = &[]string{}, &[]bool{}
	c = app.companion
	c.focused = func() bool { return false }
	c.send = func(n core.Notice) error { *sent = append(*sent, n.ID); return nil }
	c.withdraw = func(pane string) error { *sent = append(*sent, "撤"+pane); return nil }
	c.tray = func(show bool, _ int, online, _ bool, _ []core.TrayRow) { *trays = append(*trays, show && online) }
	return c, sent, trays
}

func TestCompanionNotifiesOnlyWhatIsNew(t *testing.T) {
	d := &watchDemo{inbox: `{"id":"1","pane":"a"}`}
	c, sent, _ := watching(t, d)
	ctx := context.Background()
	c.once(ctx)
	d.inbox = `{"id":"2","pane":"b"},{"id":"1","pane":"a"}`
	c.once(ctx)
	c.focused = func() bool { return true }
	d.inbox = `{"id":"3","pane":"c"}`
	c.once(ctx)
	c.focused = func() bool { return false }
	c.once(ctx)
	if got := fmt.Sprint((*sent)[0]); got != "2" || len(*sent) != 3 {
		t.Errorf("只弹 2；正看着窗口时来的不弹、之后也不补；a、b 看过要撤: %v", *sent)
	}
}

func TestCompanionSurvivesOutage(t *testing.T) {
	d := &watchDemo{inbox: `{"id":"1","pane":"a"}`}
	c, sent, trays := watching(t, d)
	ctx := context.Background()
	c.once(ctx)
	c.once(ctx)
	d.down.Store(true)
	for range 4 {
		c.once(ctx)
	}
	d.down.Store(false)
	c.once(ctx)
	if len(*sent) != 0 {
		t.Errorf("断一下线不该撤也不该重弹: %v", *sent)
	}
	if want := []bool{true, false, true}; !reflect.DeepEqual(*trays, want) {
		t.Errorf("没变化不重画，断线、恢复各画一次: %v", *trays)
	}
}

func TestCompanionSwitches(t *testing.T) {
	d := &watchDemo{}
	c, sent, trays := watching(t, d)
	ctx := context.Background()
	c.once(ctx)
	c.app.notify, c.app.tray = false, false
	c.once(ctx)
	d.inbox = `{"id":"9","pane":"z"}`
	c.once(ctx)
	c.app.notify = true
	c.once(ctx)
	if len(*sent) != 0 {
		t.Errorf("关着时来的，打开后不补弹: %v", *sent)
	}
	if want := []bool{true, false}; !reflect.DeepEqual(*trays, want) {
		t.Errorf("关掉图标只拿掉一次: %v", *trays)
	}
}

func TestCompanionRetriesFailedNotice(t *testing.T) {
	d := &watchDemo{}
	c, _, _ := watching(t, d)
	tries := 0
	c.send = func(core.Notice) error {
		if tries++; tries == 1 {
			return errors.New("系统忙")
		}
		return nil
	}
	c.once(context.Background())
	d.inbox = `{"id":"1","pane":"a"}`
	for range 3 {
		c.once(context.Background())
	}
	if tries != 2 {
		t.Errorf("没弹成要再试，弹成了就停，共试了 %d 次", tries)
	}
}

// 点通知才打开的程序：窗口还没起来，先记下，连上后直接去那一页。
func TestOpenBeforeStartup(t *testing.T) {
	_, _, _ = watching(t, &watchDemo{})
	app := NewApp(t.TempDir())
	app.open("/s/w1%3Ap1")
	if want := app.cfg.ServerURL + "/s/w1%3Ap1"; app.cfg.ResumeURL(app.last) != want {
		t.Errorf("连上后去 %q", app.last)
	}
}

func TestSwitchDefaults(t *testing.T) {
	yes, no := true, false
	if !choose(&yes, false) || choose(&no, true) || !choose(nil, true) {
		t.Error("选过的听用户的，没选过用默认")
	}
}

// 锁着时照样提醒，但不露是哪个会话、说了什么。
func TestCompanionHidesWordsWhenLocked(t *testing.T) {
	d := &watchDemo{}
	c, _, _ := watching(t, d)
	said := ""
	c.send = func(n core.Notice) error { said += n.Name + n.Body; return nil }
	c.once(context.Background())
	d.inbox = `{"id":"1","pane":"a","name":"甲会话","body":"机密"}`
	c.app.locked = true
	c.once(context.Background())
	if said == "" || strings.Contains(said, "甲会话") || strings.Contains(said, "机密") {
		t.Errorf("锁着时弹的: %q", said)
	}
}
