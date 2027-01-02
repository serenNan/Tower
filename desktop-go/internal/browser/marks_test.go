//go:build darwin

package browser

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const someBookmarks = `{"roots":{"bookmark_bar":{"id":"1","name":"书签栏","children":[
{"id":"2","name":"示例","url":"https://example.com/?a=1&b=2"},
{"id":"3","name":"小脚本","url":"javascript:void(0)"},
{"id":"4","name":"资料","children":[{"id":"5","name":"","url":"https://docs.example.com/"}]}]}}}`

func TestMarksFollowChrome(t *testing.T) {
	c := &chrome{t: t, folder: t.TempDir()}
	file := filepath.Join(c.folder, "Default", "Bookmarks")
	_ = os.MkdirAll(filepath.Dir(file), 0o700)
	_ = os.WriteFile(file, []byte(someBookmarks), 0o600)
	b, f := bench(t, c)
	b.Fetch = func(context.Context, string) ([]byte, error) {
		return []byte(`{"tenants":[{"company":"甲公司","sites":[{"title":"系统","url":"http://10.0.0.8:8090/"},{"title":"坏","url":"file:///"}]}]}`), nil
	}
	_ = b.store.SetCompany("w1:p1", "甲公司")
	_ = b.store.SetOpen("w1:p1", true)
	b.Visit("w1:p1")
	names := func() string {
		f.mu.Lock()
		defer f.mu.Unlock()
		out := []string{}
		for _, m := range f.marks {
			out = append(out, m.Title)
			for _, one := range m.Children {
				out = append(out, "("+one.Title+")")
			}
		}
		return strings.Join(out, " ")
	}
	waitFor(t, "站点和书签", func() bool { return names() == "系统 示例 资料 (https://docs.example.com/)" })
	b.Pick("go", 0, "https://shop.example.com/")
	waitFor(t, "打开了", func() bool { return b.page(f.last().Current).Title != "" })
	b.Pick("star", 0, "")
	if !f.last().Starred || !strings.HasPrefix(names(), "系统 标题") {
		t.Error("加进常用站", names())
	}
	b.Pick("unstar", 0, "https://shop.example.com/")
	if f.last().Starred || strings.Contains(names(), "标题") {
		t.Error("去掉常用站", names())
	}
	_ = os.WriteFile(file, []byte(strings.Replace(someBookmarks, "示例", "改过", 1)), 0o600)
	_ = os.Chtimes(file, time.Now(), time.Now().Add(time.Second))
	waitFor(t, "跟着 Chrome 变", func() bool { return strings.Contains(names(), "改过") })
}

func TestSuggestFromHistory(t *testing.T) {
	b, f := bench(t, nil)
	support := t.TempDir()
	_ = os.MkdirAll(filepath.Join(support, "TowerProfileHistory"), 0o700)
	_ = os.WriteFile(filepath.Join(support, "TowerProfileHistory", "Profile 1.json"), []byte(`[{"url":"https://a.example.com/","title":"甲站","visitCount":3,"lastVisitTime":1},{"url":"https://b.example.com/","title":"乙站","visitCount":9,"lastVisitTime":1}]`), 0o600)
	b.Profiles = Profiles{Default: "甲公司", Profiles: map[string]string{"甲公司": "Profile 1"}}
	path := filepath.Join(t.TempDir(), "h.json")
	b.UseHistory(path, support)
	_ = b.store.SetOpen("w1:p1", true)
	b.Visit("w1:p1")
	b.Pick("go", 0, "https://new.example.com/?token=abc")
	waitFor(t, "记下去过的", func() bool { raw, _ := os.ReadFile(path); return strings.Contains(string(raw), "new.example.com") })
	if raw, _ := os.ReadFile(path); strings.Contains(string(raw), "abc") {
		t.Error("网址里的口令不能存", string(raw))
	}
	b.Pick("typed", 0, "EXAMPLE")
	if len(f.found) != 3 || f.found[0].Title != "乙站" || f.found[1].Title != "甲站" {
		t.Error(f.found)
	}
	_ = b.store.SetCompany("w1:p1", "乙公司")
	b.Pick("typed", 0, "example")
	if len(f.found) != 0 {
		t.Error("各家公司分开", f.found)
	}
}

func TestDarkSwitch(t *testing.T) {
	b, f := bench(t, nil)
	_ = b.store.SetOpen("w1:p1", true)
	b.Visit("w1:p1")
	if !f.last().Dark {
		t.Error("默认跟旧版一样是深的")
	}
	b.Pick("dark", 0, "")
	if f.last().Dark || !strings.Contains(strings.Join(f.did, " "), "bright close") {
		t.Error("关掉后开着的网页要重新载入", f.did)
	}
}

func TestSendBookmarksToPhones(t *testing.T) {
	file := filepath.Join(t.TempDir(), "Bookmarks")
	_ = os.WriteFile(file, []byte(someBookmarks), 0o600)
	devices := `{"result":{"devices":[{"hardwareProperties":{"reality":"physical","deviceType":"iPhone","udid":"PHONE-1"},"connectionProperties":{"pairingState":"paired"}},
{"hardwareProperties":{"reality":"physical","deviceType":"appleWatch","udid":"WATCH"},"connectionProperties":{"pairingState":"paired"}},
{"hardwareProperties":{"reality":"virtual","deviceType":"iPhone","udid":"SIM"},"connectionProperties":{"pairingState":"paired"}}]}}`
	sent, body, down := []string{}, "", true
	p := &phones{file: file, log: t.Logf, sent: map[string][]byte{}, run: func(args ...string) error {
		if args[0] == "list" {
			return os.WriteFile(args[len(args)-1], []byte(devices), 0o600)
		}
		if down {
			return os.ErrDeadlineExceeded
		}
		raw, _ := os.ReadFile(args[10])
		sent, body = append(sent, args[4]), string(raw)
		return nil
	}}
	now := time.Now()
	p.check(now)
	down = false
	p.check(now.Add(time.Minute))
	if len(sent) != 0 {
		t.Error("没送成要歇一会儿再试")
	}
	p.check(now.Add(11 * time.Minute))
	p.check(now.Add(2 * time.Hour))
	if strings.Join(sent, " ") != "PHONE-1" || !strings.Contains(body, `"url":"https://example.com/?a=1&b=2"`) || !strings.Contains(body, `{"children":[{"id":"5","title":"","url":"https://docs.example.com/"}],"id":"4","title":"资料"}`) {
		t.Error("只送真机，送过的不重送", sent, body)
	}
}
