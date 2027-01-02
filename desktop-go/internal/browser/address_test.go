package browser

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

func TestResolve(t *testing.T) {
	for input, want := range map[string]string{
		"":                       "",
		" example.com ":          "https://example.com",
		"example.com:8443/a":     "https://example.com:8443/a",
		"localhost:8792":         "https://localhost:8792",
		"http://10.0.0.2:8090/x": "http://10.0.0.2:8090/x",
		"javascript:alert(1)":    "",
		"file:///etc/hosts":      "",
		"订舱 怎么填":                 "https://www.google.com/search?q=%E8%AE%A2%E8%88%B1+%E6%80%8E%E4%B9%88%E5%A1%AB",
		"golang":                 "https://www.google.com/search?q=golang",
	} {
		if got := Resolve(input); got != want {
			t.Errorf("%q: 得到 %q，应是 %q", input, got, want)
		}
	}
}

func TestTargetAndExternal(t *testing.T) {
	for input, want := range map[string]bool{
		"https://example.com": true, "http://a.example.com:8080/x?y=1": true,
		"http://localhost/": false, "http://127.0.0.1:8792/": false, "http://192.168.1.2/": false, "http://nas.local/": false,
		"https://[::1]/": false, "https://user:pw@example.com/": false, "https://exa mple.com": false, "https://example.com\\@evil.com": false,
		"https://example.com:0/": false, "https://example.com/%00": false, "ftp://example.com": false, "http://2130706433/": false,
	} {
		u := Target(input)
		if got := u != nil && External(u); got != want {
			t.Errorf("%q: 得到 %v", input, got)
		}
	}
	if got := Target("HTTPS://Example.COM").String(); got != "https://example.com/" {
		t.Error(got)
	}
}

func TestDisplayHidesTokens(t *testing.T) {
	mask := &Mask{}
	mask.Add("Demo#77pw")
	got := Display("https://a.example.com/in?user=demo&access_token=abc123&next=Demo%2377pw#id_token=zzz", mask)
	if got != "https://a.example.com/in?user=demo&access_token=…&next=…#id_token=…" {
		t.Error(got)
	}
}

func TestMask(t *testing.T) {
	m := &Mask{}
	for _, w := range []string{`De"mo 1&x`, "123456", "abc", "ab"} {
		m.Add(w)
	}
	for text, want := range map[string]string{
		`是 De"mo 1&x 吗`:              "是 … 吗",
		`de\"mo   1&amp;X`:           "…",
		`q=De%22mo+1%26x&b`:          "q=…&b",
		`De\u0022mo 1\u0026x`:        "…",
		"单号 9123456789 不算":           "单号 9123456789 不算",
		"码是123456。":                  "码是…。",
		"%20123456 和 0123456 123456": "%20… 和 0123456 …",
		"abcd abc ab":                "abcd … ab",
	} {
		if got := m.Hide(text); got != want {
			t.Errorf("%q → %q，应是 %q", text, got, want)
		}
	}
	if got := m.Bare("https://me:Secret77@a.example.com/x?a=1"); got != "https://a.example.com/x?a=1" {
		t.Error("写在网址里的账号密码不能存", got)
	}
	if got := m.Bare("https://a.example.com/x?p=123456"); got != "https://a.example.com/x" {
		t.Error(got)
	}
	if got := m.Bare("https://a.example.com/123456/?p=1"); got != "https://a.example.com/" {
		t.Error(got)
	}
	reply := Reply{"ref": "123456:1", "title": "123456", "items": []map[string]any{{"name": "x 123456", "ref": "123456:2"}}, "tabs": []any{map[string]any{"url": "abc"}}}
	m.HideAll(reply)
	raw, _ := json.Marshal(reply)
	if got := string(raw); got != `{"items":[{"name":"x …","ref":"123456:2"}],"ref":"123456:1","tabs":[{"url":"…"}],"title":"…"}` {
		t.Error(got)
	}
	var none *Mask
	if none.Hide("x") != "x" || strings.Contains(m.Pattern(), "\n") {
		t.Error("空的遮盖不该改字")
	}
}

func TestStore(t *testing.T) {
	path := t.TempDir() + "/lite/browser.json"
	s := Load(path)
	g := s.Group("w1:p1")
	first := g.Tab().ID
	s.Update(first, "https://a.example.com/", "甲")
	second := s.Add(first, "https://b.example.com/", true)
	holder, ok := s.Holder(second)
	if s.Group("w1:p1").Tab().ID != second || !ok || holder.Pane != "w1:p1" {
		t.Fatal("新标签没选中")
	}
	s.Select(first)
	third := s.Add(first, "", true)
	if s.Group("w1:p1").Index(third) != 1 {
		t.Error("新标签要排在当前标签后面")
	}
	s.Close(first)
	if s.Group("w1:p1").Tab().ID != third {
		t.Error("关掉前面的标签，选中的不该变")
	}
	if s.Add(second, "", false); s.Group("w1:p1").Tab().ID != third {
		t.Error("后台开的标签不该抢过去")
	}
	if err := s.SetCompany("w1:p1", "甲公司"); err != nil {
		t.Fatal(err)
	}
	other := s.Group("w1:p1")
	if len(other.Tabs) != 1 || other.Tab().URL != "" {
		t.Error("换公司要换一组标签")
	}
	s.Update(other.Tab().ID, "https://c.example.com/", "")
	space := s.Space("甲公司")
	if space == s.Space("乙公司") || len(space) != 36 {
		t.Error("登录空间要各是各的")
	}
	_ = s.SetStopped("w1:p1", "s1", true)
	_ = s.SetOpen("w1:p1", true)

	again := Load(path)
	if name, chosen := again.Company("w1:p1"); name != "甲公司" || !chosen || again.Space("甲公司") != space || !again.Open("w1:p1") {
		t.Error("重开后没记住公司")
	}
	if got := again.Group("w1:p1").Tab().URL; got != "https://c.example.com/" {
		t.Error("重开后标签没了", got)
	}
	if !again.Stopped("w1:p1", "s1") || again.Stopped("w1:p1", "s2") {
		t.Error("停用只对当时那个会话")
	}
	if gone := again.Prune(nil); gone != nil {
		t.Error("空名单不能清")
	}
	if gone := again.Prune([]string{"w1:p2"}); len(gone) != 4 || again.Open("w1:p1") {
		t.Error("没清干净", gone)
	}
	only := again.Group("w1:p2")
	old := only.Tab().ID
	again.Close(old)
	only = again.Group("w1:p2")
	if len(only.Tabs) != 1 || only.Tab().ID == old || only.Current != 0 {
		t.Error("最后一个关掉要留空白的", only)
	}
	for range MostTabs * 2 {
		again.Add(again.Group("w1:p2").Tab().ID, "", true)
	}
	if n := len(again.Group("w1:p2").Tabs); n != MostTabs {
		t.Error("标签没封顶", n)
	}
	if !reflect.DeepEqual(Load(t.TempDir()+"/没有").Prune([]string{"x"}), []int(nil)) {
		t.Error("空的也要能用")
	}
}
