package browser

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

// fake 是假网页：记下叫它做了什么，脚本的回答由测试定。
type fake struct {
	b            *Browser
	quiet        bool // 打开网址后什么也不报，由测试自己来
	mu           sync.Mutex
	did          []string
	panel        Panel
	answer       func(id int, name string, args map[string]any) any
	ask          func(user, password, what string)
	fresh        map[int]bool // 已经放进脚本的
	logins       map[string][]Cookie
	marks, found []Mark
	using        string // 问网页还在不在用时怎么答；空的是答不上来
	asked        func()
	sound        bool
}

func (f *fake) note(what string) { f.mu.Lock(); f.did = append(f.did, what); f.mu.Unlock() }
func (f *fake) last() Panel      { f.mu.Lock(); defer f.mu.Unlock(); return f.panel }

func (f *fake) Open(id int, space, address string) {
	f.note("open " + address)
	if address == "" || f.quiet {
		return
	}
	go func() {
		if strings.Contains(address, "broken") {
			f.b.Changed(id, "fail", "找不到服务器", PageState{URL: address})
			return
		}
		f.b.Changed(id, "commit", "", PageState{URL: address, Loading: true})
		f.b.Changed(id, "finish", "", PageState{URL: address, Title: "标题 Secret#99"})
	}()
}
func (f *fake) Go(id int, step string) {
	f.note(step)
	at := f.b.page(id).PageState
	go f.b.Changed(id, "commit", "", at)
}
func (f *fake) Close(id int)                 { f.note("close") }
func (f *fake) Offer(id int, files []string) { f.note("offer " + strings.Join(files, ",")) }
func (f *fake) Show(p Panel)                 { f.mu.Lock(); f.panel = p; f.mu.Unlock() }
func (f *fake) Shot(context.Context, int, string) (int, int, error) {
	return 0, 0, errors.New("没有")
}
func (f *fake) AskLogin(site, user, note string, known bool, done func(string, string, string)) {
	f.note("ask " + site + " " + user + " " + note)
	f.ask = done
}
func (f *fake) Confirm(title, text, yes string, done func(bool)) {
	f.note("confirm " + title)
	go done(true)
}
func (f *fake) Mouse(_ context.Context, _ int, x, y float64, press bool) error {
	f.note(fmt.Sprintf("mouse %v,%v %v", x, y, press))
	return nil
}
func (f *fake) Marks(m []Mark)             { f.mu.Lock(); f.marks = m; f.mu.Unlock() }
func (f *fake) Suggest(_ string, m []Mark) { f.mu.Lock(); f.found = m; f.mu.Unlock() }
func (f *fake) Dark(on bool)               { f.note(map[bool]string{true: "dark", false: "bright"}[on]) }
func (f *fake) Sounding() bool             { return f.sound }
func (f *fake) CloseLogins(space string)   { f.note("saved " + space) }

// Logins 像内核那样：一样的那条就换掉，过期的就删掉，一批里有坏的整批不要。
func (f *fake) Logins(_ context.Context, space, method, args string) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.logins == nil {
		f.logins = map[string][]Cookie{}
	}
	if method == "Network.setCookies" {
		var in struct{ Cookies []Cookie }
		_ = json.Unmarshal([]byte(args), &in)
		for _, c := range in.Cookies {
			if c.Name == "bad" {
				return "", errors.New("不收")
			}
		}
		for _, c := range in.Cookies {
			if c.URL != "" {
				c.Domain, c.URL = Host(c.URL), ""
			}
			f.logins[space] = slices.DeleteFunc(f.logins[space], func(old Cookie) bool { return old.key() == c.key() })
			if c.Expires != 1 {
				f.logins[space] = append(f.logins[space], c)
			}
		}
	}
	raw, _ := json.Marshal(map[string]any{"cookies": f.logins[space]})
	return string(raw), nil
}
func (f *fake) Run(ctx context.Context, id int, script string, args map[string]any) (string, error) {
	if strings.HasPrefix(script, "return document.readyState") {
		return "true", nil
	}
	if script == usingJS {
		if args["watch"] == true {
			return "false", nil
		}
		if f.asked != nil {
			f.asked()
		}
		if f.using == "" {
			return "", errors.New("没回应")
		}
		return f.using, nil
	}
	if strings.HasPrefix(script, "const q=") {
		f.note("submit " + strings.Join(args["values"].([]string), "|"))
		return map[bool]string{true: `"ready"`, false: `"sent"`}[args["probe"] == true], nil
	}
	if strings.Contains(script, "halt=true") {
		f.note("halt")
		return "null", nil
	}
	name, _ := args["name"].(string)
	if name == "" {
		f.mu.Lock()
		f.fresh[id] = true
		f.mu.Unlock()
		return "null", nil
	}
	f.mu.Lock()
	ready := f.fresh[id]
	f.mu.Unlock()
	if !ready {
		return `"__missing__"`, nil
	}
	var said any = map[string]any{"ok": true}
	switch name {
	case "fresh":
		said = []any{}
	case "title":
		said = "标题"
	}
	if f.answer != nil {
		if own := f.answer(id, name, args["args"].(map[string]any)); own != nil {
			said = own
		}
	}
	if wait, ok := said.(chan struct{}); ok {
		select {
		case <-wait:
			said = map[string]any{"ok": true}
		case <-ctx.Done():
			return "", ctx.Err()
		}
	}
	raw, _ := json.Marshal(said)
	return string(raw), nil
}

type memory map[string][]byte

func (m memory) Names() (all []string) {
	for name := range m {
		all = append(all, name)
	}
	return all
}
func (m memory) Read(name string) []byte { return m[name] }
func (m memory) Write(name string, data []byte) error {
	if data == nil {
		delete(m, name)
	} else {
		m[name] = data
	}
	return nil
}

const directory = `{"view":{"session":{"pane":"w1:p1","sid":"s1"},"candidates":[{"pane":"w1:p1","sid":"s1"},{"pane":"w1:p2","sid":"s2"}]}}`

func setup(t *testing.T) (*Browser, *fake, func(Request) Reply) {
	t.Helper()
	f := &fake{fresh: map[int]bool{}, using: "false"}
	b := New(f, Load(shortDir(t)+"/browser.json"), memory{})
	f.b = b
	b.Server = func() string { return "http://tower.example.com:8792" }
	b.Fetch = func(_ context.Context, path string) ([]byte, error) {
		if path == "/tenant-sites" {
			return []byte(`{"tenants":[{"company":"乙公司"},{"company":"甲公司"}]}`), nil
		}
		return []byte(directory), nil
	}
	s := &session{sid: "s1", stop: func() {}}
	b.sessions["w1:p1"], b.agent = s, true
	b.Visit("w1:p1")
	return b, f, func(r Request) Reply {
		r.Pane, r.SID = "w1:p1", "s1"
		return b.handle(s, r)
	}
}

func problem(r Reply) string { text, _ := r["error"].(string); return text }

func TestAgentNavigates(t *testing.T) {
	b, f, do := setup(t)
	if r := do(Request{Action: "snapshot"}); !strings.Contains(problem(r), "空白页") || !strings.Contains(r["notice"].(string), "没选公司") {
		t.Error(r)
	}
	if !f.last().Open || f.last().Agent != "active" {
		t.Error("AI 开始用网页时要展开面板", f.last())
	}
	for _, bad := range []string{"http://127.0.0.1:8792/", "http://nas.local/", "https://a:b@example.com/"} {
		if r := do(Request{Action: "navigate", URL: bad}); r["ok"] != false {
			t.Error(bad, r)
		}
	}
	r := do(Request{Action: "navigate", URL: "https://a.example.com/in?token=abc"})
	if r["ok"] != true || r["url"] != "https://a.example.com/in?token=…" || r["title"] != "标题" {
		t.Error(r)
	}
	if r := do(Request{Action: "navigate", URL: "https://broken.example.com/"}); problem(r) != "网页打不开：找不到服务器" {
		t.Error(r)
	}
	if r := do(Request{Action: "back"}); problem(r) != "已经是最早的一页" {
		t.Error(r)
	}
	if r := do(Request{Action: "new_tab", URL: "https://b.example.com/"}); r["ok"] != true || len(b.store.Group("w1:p1").Tabs) != 2 {
		t.Error(r)
	}
	if r := do(Request{Action: "tab", Text: "3"}); r["ok"] != false {
		t.Error(r)
	}
	if r := do(Request{Action: "tab", Text: "1"}); r["ok"] != true || b.store.Group("w1:p1").Current != 0 {
		t.Error(r)
	}
	// 网站把 AI 带到内网：不给碰；用户自己打开过的内网网站可以
	lan := "http://192.0.2.7/admin"
	b.Changed(b.store.Group("w1:p1").Tab().ID, "commit", "", PageState{URL: lan})
	for _, act := range []Request{{Action: "snapshot"}, {Action: "click", Ref: "abc123:1"}, {Action: "wait", Text: "x"}, {Action: "screenshot"}, {Action: "reload"}} {
		if r := do(act); r["ok"] != false || !strings.Contains(problem(r), "内网") {
			t.Error(act.Action, r)
		}
	}
	b.Pick("go", 0, lan)
	time.Sleep(50 * time.Millisecond)
	if r := do(Request{Action: "snapshot"}); r["ok"] != true {
		t.Error("用户自己打开的内网网站要能用", r)
	}
	f.answer = func(_ int, name string, _ map[string]any) any {
		if name == "act" { // 点了一下，跳到了另一个内网地址
			b.Changed(b.store.Group("w1:p1").Tab().ID, "commit", "", PageState{URL: "http://192.0.2.8/"})
		}
		return nil
	}
	if r := do(Request{Action: "click", Ref: "abc123:1"}); r["appeared"] != nil || !strings.Contains(fmt.Sprint(r["note"]), "内网") {
		t.Error("跳过去之后不能再读", r)
	}
	f.answer = nil
	// 用户自己打开的 Tower 页面，AI 不能碰
	b.OpenURL("http://tower.example.com:8792/s")
	time.Sleep(50 * time.Millisecond)
	if r := do(Request{Action: "navigate", URL: "http://TOWER.example.com:8792/s"}); r["ok"] != false {
		t.Error("服务地址是外网域名时，也不能让 AI 打开 Tower", r)
	}
	if r := do(Request{Action: "snapshot"}); !strings.Contains(problem(r), "Tower 自己的页面") {
		t.Error(r)
	}
}

func TestAgentCompany(t *testing.T) {
	b, _, do := setup(t)
	if r := do(Request{Action: "company"}); len(r["companies"].([]string)) != 2 {
		t.Error(r)
	}
	if r := do(Request{Action: "company", Text: "甲"}); r["ok"] != false {
		t.Error("公司名要写全", r)
	}
	if r := do(Request{Action: "company", Text: "甲公司"}); r["company"] != "甲公司" || r["notice"] != nil {
		t.Error(r)
	}
	if name, _ := b.store.Company("w1:p1"); name != "甲公司" {
		t.Error(name)
	}
}

func TestAgentStopped(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "navigate", URL: "https://a.example.com/"})
	hang := make(chan struct{})
	f.answer = func(_ int, name string, _ map[string]any) any {
		if name == "act" {
			return hang
		}
		return nil
	}
	said := make(chan Reply)
	go func() { said <- do(Request{Action: "click", Ref: "abc123:1"}) }()
	time.Sleep(100 * time.Millisecond)
	if r := do(Request{Action: "snapshot"}); problem(r) != "已有操作正在进行" {
		t.Error(r)
	}
	b.Pick("agent", 0, "") // 用户点了停用
	if r := <-said; !strings.HasPrefix(problem(r), "用户收回了控制") {
		t.Error(r)
	}
	f.mu.Lock()
	if !slices.Contains(f.did, "halt") {
		t.Error("网页里还在跑的那一步也要停")
	}
	f.mu.Unlock()
	if r := do(Request{Action: "snapshot"}); !strings.Contains(problem(r), "已停用") {
		t.Error(r)
	}
	if p := f.last(); p.Agent != "stopped" || p.Yes != "允许" {
		t.Error("要让用户能点允许", p)
	}
	b.Pick("yes", 0, "")
	if r := do(Request{Action: "tabs"}); r["ok"] != true || f.last().Notice != "" {
		t.Error(r, f.last())
	}
	// 网页弹框时立刻把话带回去，不等超时
	go func() { said <- do(Request{Action: "click", Ref: "abc123:1"}) }()
	time.Sleep(100 * time.Millisecond)
	b.Dialog(b.store.Group("w1:p1").Tab().ID, "确定 删除吗", true)
	if r := <-said; !strings.HasPrefix(problem(r), "网页弹窗「确定 删除吗」") {
		t.Error(r)
	}
	// 换了会话号
	b.Fetch = func(context.Context, string) ([]byte, error) {
		return []byte(strings.ReplaceAll(directory, `"s1"`, `"s9"`)), nil
	}
	if r := do(Request{Action: "tabs"}); !strings.HasPrefix(problem(r), "会话刚变化") {
		t.Error(r)
	}
}

func TestAgentLogin(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "navigate", URL: "https://a.example.com/in"})
	var filled map[string]string
	f.answer = func(_ int, name string, args map[string]any) any {
		switch name {
		case "slots":
			return map[string]any{"ok": true, "slots": []string{"user", "password"}}
		case "login":
			filled = args["login"].(map[string]string)
			return map[string]any{"ok": true, "filled": []string{"账号", "密码"}, "note": "回显 Secret#99"}
		case "snapshot":
			return map[string]any{"title": "x", "password": true, "items": []any{map[string]any{"name": "密码是 Secret%2399", "ref": "abc123:1"}}}
		}
		return nil
	}
	ask := Request{Action: "login", Ref: "abc123:1", NextRef: "abc123:2"}
	if r := do(ask); !strings.Contains(problem(r), "没存过 a.example.com 的账号") || f.last().Yes != "存账号" {
		t.Error(r, f.last())
	}
	b.Pick("yes", 0, "")
	f.ask("", "", "save")
	if last := f.did[len(f.did)-1]; !strings.HasSuffix(last, "账号和密码都要填。") {
		t.Error("没填全要再问一次", last)
	}
	f.ask("demo", "Secret#99", "save")
	if f.last().Notice != "" {
		t.Error("存好要收起提示")
	}
	r := do(ask)
	if r["ok"] != true || filled["password"] != "Secret#99" || filled["user"] != "demo" {
		t.Error(r)
	}
	raw, _ := json.Marshal(r)
	more, _ := json.Marshal(do(Request{Action: "snapshot"}))
	if all := string(raw) + string(more); strings.Contains(all, "Secret") || !strings.Contains(all, "login 传") {
		t.Error("返回里带着密码", all)
	}
	do(ask)
	do(ask)
	if r := do(ask); !strings.Contains(problem(r), "已经填过 3 次密码") {
		t.Error(r)
	}
	// 网页把密码带进网址，存盘和标签列表都不能有
	b.Changed(b.store.Group("w1:p1").Tab().ID, "commit", "", PageState{URL: "https://a.example.com/x?p=Secret%2399", Title: "Secret#99"})
	disk, _ := os.ReadFile(b.store.path)
	if strings.Contains(string(disk), "Secret") {
		t.Error("密码写进磁盘了")
	}
}

func TestFileLoginOnce(t *testing.T) {
	b, f, do := setup(t)
	path := filepath.Join(t.TempDir(), "accounts.json")
	_ = os.WriteFile(path, []byte(`[{"company":"甲公司","company_field":"demo-a","login_url":"http://erp.example.com:8090","account":"op1","password":"Secret#99"}]`), 0o600)
	b.Pick("accounts", 0, path)
	do(Request{Action: "company", Text: "乙公司"})
	do(Request{Action: "navigate", URL: "http://erp.example.com:8090/login"})
	do(Request{Action: "company", Text: "甲公司"})
	do(Request{Action: "navigate", URL: "http://erp.example.com:8090/login"})
	time.Sleep(200 * time.Millisecond)
	do(Request{Action: "reload"})
	do(Request{Action: "navigate", URL: "http://erp.example.com:8090/login?again"})
	time.Sleep(200 * time.Millisecond)
	f.mu.Lock()
	all := strings.Join(f.did, "\n")
	f.mu.Unlock()
	if strings.Count(all, "submit demo-a|op1|Secret#99") != 1 {
		t.Error("对得上的公司才登，而且只登一次", all)
	}
	if r := do(Request{Action: "upload", Ref: "abc123:1", Files: []string{path}}); !strings.Contains(problem(r), "账号密码文件") {
		t.Error(r)
	}
}

func TestUpload(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "navigate", URL: "https://a.example.com/"})
	path := filepath.Join(t.TempDir(), "提单.pdf")
	_ = os.WriteFile(path, []byte("x"), 0o600)
	why := ""
	f.answer = func(id int, name string, _ map[string]any) any {
		if name == "act" {
			go b.Offered(id, why)
		}
		return nil
	}
	if r := do(Request{Action: "upload", Ref: "abc123:1", Files: []string{path}}); r["ok"] != true {
		t.Error(r)
	}
	why = "网页只收 .png"
	if r := do(Request{Action: "upload", Ref: "abc123:1", Files: []string{path}}); problem(r) != why {
		t.Error(r)
	}
	if last := f.did[len(f.did)-1]; last != "offer " {
		t.Error("用完要作废", last)
	}
}

func TestPopupAndDownload(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "navigate", URL: "https://a.example.com/"})
	id := b.store.Group("w1:p1").Tab().ID
	f.answer = func(_ int, name string, _ map[string]any) any {
		if name == "act" {
			for range 6 {
				b.Popup(id, false)
			}
			b.Downloaded(id, "/tmp/演示.pdf", "started")
			b.Downloaded(id, "/tmp/演示.pdf", "finished")
			if b.FilesWanted(id) {
				t.Error("AI 点出来的不弹系统框")
			}
		}
		return nil
	}
	r := do(Request{Action: "click", Ref: "abc123:1"})
	if files, _ := r["downloaded"].([]string); len(files) != 1 || !strings.Contains(r["opened"].(string), "个标签，要看就 tab") || !strings.Contains(r["note"].(string), "改用 upload") {
		t.Error(r)
	}
	if g := b.store.Group("w1:p1"); g.Tab().ID != id || len(g.Tabs) != 1+mostPopups {
		t.Error("AI 点出来的新窗口不该切走，也不能没完没了", len(g.Tabs))
	}
	f.answer = nil
	if r := do(Request{Action: "snapshot"}); r["downloaded"] != nil || r["opened"] != nil {
		t.Error("报过的别再报", r)
	}
	b.sessions["w1:p1"].acted = time.Time{}
	if !b.FilesWanted(id) || b.Popup(id, false) != 0 || b.Popup(id, true) == 0 || b.store.Group("w1:p1").Tab().ID == id {
		t.Error("用户自己点的照常")
	}
}

func TestKnock(t *testing.T) {
	b, _, _ := setup(t)
	folder := filepath.Join(shortDir(t), "b")
	if r := b.knock(folder, Request{Pane: "w1:p2", SID: "s1"}); r["ok"] != false {
		t.Error("会话号对不上", r)
	}
	if r := b.knock(folder, Request{Pane: "w1:p2", SID: "s2"}); r["ok"] != true {
		t.Fatal(r)
	}
	found, _ := filepath.Glob(folder + "/" + Key("w1:p2", "s2") + ".*")
	if len(found) != 1 {
		t.Fatal(found)
	}
	if got := talk(t, found[0], `{"pane":"w1:p2","sid":"s2","action":"tabs"}`+"\n"); !strings.Contains(got, `"ok":true`) {
		t.Error(got)
	}
	b.Message("panes", "", "", []string{"w1:p1"})
	if left, _ := filepath.Glob(folder + "/*"); len(left) != 0 {
		t.Error("会话没了要收口", left)
	}
}

// 换了会话号，停用就不算了：面板也要跟着变，不能 AI 在动、上面还写着已停用。
func TestStopEndsWithSession(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "tabs"})
	b.Pick("agent", 0, "")
	if f.last().Agent != "stopped" {
		t.Fatal(f.last())
	}
	b.Fetch = func(context.Context, string) ([]byte, error) {
		return []byte(strings.ReplaceAll(directory, `"s1"`, `"s9"`)), nil
	}
	folder := filepath.Join(shortDir(t), "b")
	var wait sync.WaitGroup
	for range 4 { // 同时敲几次也只开一个口
		wait.Add(1)
		go func() {
			defer wait.Done()
			if r := b.knock(folder, Request{Pane: "w1:p1", SID: "s9"}); r["ok"] != true {
				t.Error(r)
			}
		}()
	}
	wait.Wait()
	if found, _ := filepath.Glob(folder + "/*"); len(found) != 1 {
		t.Error("只该有一个通信口", found)
	}
	b.mu.Lock()
	s := b.sessions["w1:p1"]
	b.mu.Unlock()
	if r := b.handle(s, Request{Pane: "w1:p1", SID: "s9", Action: "tabs"}); r["ok"] != true || f.last().Agent != "active" {
		t.Error("新会话在用，面板要写着正在用，还要能停", r, f.last())
	}
	b.Pick("agent", 0, "")
	if f.last().Agent != "stopped" {
		t.Error("点一下就要停住", f.last())
	}
	s.stop()
}

// 用户在 AI 点击途中关掉标签，不能报成功。
func TestTabClosedWhileActing(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "navigate", URL: "https://a.example.com/"})
	id := b.store.Group("w1:p1").Tab().ID
	hang := make(chan struct{})
	f.answer = func(_ int, name string, _ map[string]any) any {
		if name == "act" {
			b.Pick("close", id, "")
			close(hang)
			return "不是对象" // 网页没了，回话也是坏的
		}
		return nil
	}
	if r := do(Request{Action: "click", Ref: "abc123:1"}); r["ok"] == true {
		t.Error(r)
	}
	<-hang
}

// 换页途中地址栏给用户看要去的地方，AI 和登录只认真正换上的那一页。
func TestAddressWhileLoading(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "navigate", URL: "https://a.example.com/"})
	id := b.store.Group("w1:p1").Tab().ID
	b.Changed(id, "fail", "找不到服务器", PageState{URL: "https://b.example.com/"})
	if p := f.last(); p.Address != "https://b.example.com/" || p.Error == "" {
		t.Error("要让用户看到是哪个打不开", p)
	}
	if now := b.page(id).URL; now != "https://a.example.com/" {
		t.Error("网页还是原来那个", now)
	}
}

// 重开后恢复标签：网页还没换上、或这次没打开，存着的网址不能丢，也不能当成空白页。
func TestRestoredTabKeepsAddress(t *testing.T) {
	b, f, do := setup(t)
	do(Request{Action: "navigate", URL: "https://a.example.com/"})
	time.Sleep(50 * time.Millisecond)
	f.quiet = true
	id := b.store.Group("w1:p1").Tab().ID
	b.drop(id)
	b.Render() // 重新建网页视图
	b.Changed(id, "", "", PageState{Loading: true})
	b.Changed(id, "fail", "没连上网", PageState{URL: "https://a.example.com/"})
	b.Changed(id, "", "", PageState{})
	time.Sleep(50 * time.Millisecond)
	if got := Load(b.store.path).Group("w1:p1").Tab().URL; got != "https://a.example.com/" {
		t.Error("存着的网址丢了", got)
	}
	// 正在载入的新标签，不是空白页，再点一个链接要另开
	b.Pick("new", 0, "")
	loading := b.store.Group("w1:p1").Tab().ID
	b.ensure(b.store.Group("w1:p1"), &Tab{ID: loading})
	b.mu.Lock()
	b.pages[loading].PageState, b.pages[loading].going = PageState{Loading: true}, "https://b.example.com/"
	b.mu.Unlock()
	b.OpenURL("https://c.example.com/")
	if n := len(b.store.Group("w1:p1").Tabs); n != 3 {
		t.Error("点第二个链接顶掉了正在载入的标签", n)
	}
}
