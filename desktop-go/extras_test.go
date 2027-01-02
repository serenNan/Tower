package main

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/wailsapp/wails/v2/pkg/menu"

	"tower-lite/internal/core"
)

type fakeExtra struct {
	plain
	ticks []int
	want  bool
}

func (f *fakeExtra) menu(place menuPlace, view *menu.Menu) {
	if place == afterBrowser {
		view.AddText("演示功能", nil, nil)
	}
}
func (f *fakeExtra) tray() []core.TrayRow {
	return []core.TrayRow{{Label: "演示开关", Path: "#demo"}}
}
func (f *fakeExtra) pick(pick string) bool {
	f.want = f.want || pick == "#demo"
	return pick == "#demo"
}
func (f *fakeExtra) said(say core.PageSay) bool { return say.Type == "demo" }
func (f *fakeExtra) switches() string           { return "demo(1)" }
func (f *fakeExtra) watching() bool             { return f.want }
func (f *fakeExtra) tick(_ context.Context, _ core.Config, w core.Waitlist) {
	f.ticks = append(f.ticks, w.Running)
}

func saveOld(t *testing.T, dir, text string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, "settings.json"), []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
}

func TestExtraIsWiredIn(t *testing.T) {
	fake := &fakeExtra{}
	old := newExtras
	newExtras = []func(*App) extra{func(*App) extra { return fake }}
	t.Cleanup(func() { newExtras = old })
	c, _, _ := watching(t, &watchDemo{})
	app, said := c.app, []string{}
	app.runPage = func(_ int, script string) { said = append(said, script) }
	app.tray, app.notify = false, false

	c.once(context.Background())
	app.trayPick("#demo")
	c.once(context.Background())
	if len(fake.ticks) != 2 || fake.ticks[0] != 0 || fake.ticks[1] != 2 {
		t.Errorf("附加功能要看时才读「在等你」: %v", fake.ticks)
	}
	if app.last != "" {
		t.Errorf("附加功能办了的，不再当页面打开: %q", app.last)
	}
	rows := ""
	for _, row := range app.trayRows(core.Waitlist{}, true) {
		rows += row.Label + "|"
	}
	if !strings.Contains(rows, "悬浮小球|演示开关|") {
		t.Errorf("图标菜单: %s", rows)
	}
	app.pageSaid(`{"type":"demo","op":"show"}`)
	app.pageSaid(`{"type":"别的"}`)
	if len(said) != 1 || !strings.HasSuffix(said[0], ";demo(1)") {
		t.Errorf("归它的才回填: %v", said)
	}
	found := false
	for _, top := range buildMenu(app).Items {
		if top.SubMenu == nil { // 系统自带的那几个
			continue
		}
		for _, item := range top.SubMenu.Items {
			found = found || item.Label == "演示功能"
		}
	}
	if !found {
		t.Error("「显示」菜单里少了附加功能那一项")
	}
}
