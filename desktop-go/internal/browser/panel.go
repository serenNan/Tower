package browser

import (
	"cmp"
	"maps"
	"slices"
	"strconv"
	"time"
)

const usualWidth = 560

// Visit 由主窗口告诉这里正看着哪个会话；不在会话页时是空的。
func (b *Browser) Visit(pane string) {
	b.mu.Lock()
	same := b.pane == pane
	b.pane = pane
	b.mu.Unlock()
	if !same {
		b.Render()
	}
}

// Message 是会话页发来的：toggle 开关面板、open 打开网址、panes 是现在还有哪些会话。
func (b *Browser) Message(op, pane, address string, panes []string) {
	switch op {
	case "toggle":
		b.open(pane, !b.store.Open(pane))
	case "open":
		b.Visit(pane)
		b.OpenURL(address)
	case "panes":
		for _, id := range b.store.Prune(panes) {
			b.drop(id)
		}
		b.forget(panes)
	}
}

func (b *Browser) open(pane string, yes bool) {
	if pane == "" {
		return
	}
	if err := b.store.SetOpen(pane, yes); err != nil {
		b.Log("浏览器设置没存下: %v", err)
	}
	b.Render()
}

// OpenURL 在正看着的会话里另开标签打开；当前是空白页就用它。
func (b *Browser) OpenURL(address string) {
	b.mu.Lock()
	pane := b.pane
	b.mu.Unlock()
	if u := WebURL(address); u == nil || pane == "" {
		return
	}
	g := b.store.Group(pane)
	id := g.Tab().ID
	if g.Tab().URL != "" || b.page(id).going != "" {
		if id = b.store.Add(id, "", true); id == 0 {
			return
		}
	}
	b.load(id, address, true)
	b.open(pane, true)
}

// load 打开网址；own 说的是用户自己要开的。
func (b *Browser) load(id int, address string, own bool) {
	g, ok := b.store.Holder(id)
	if !ok {
		return
	}
	b.ensure(g, &Tab{ID: id})
	b.mu.Lock()
	if p := b.pages[id]; p != nil {
		p.going, p.err = address, ""
	}
	if own {
		b.visited[g.Pane+" "+Site(address)] = true
	}
	b.mu.Unlock()
	b.stage.Open(id, b.store.Space(g.Company), address)
}

func (b *Browser) drop(id int) {
	b.mu.Lock()
	delete(b.pages, id)
	b.mu.Unlock()
	b.stage.Close(id)
}

func (b *Browser) closeTab(id int) {
	b.store.Close(id)
	b.drop(id)
}

// Pick 是用户在面板上点了什么。
func (b *Browser) Pick(op string, id int, text string) {
	b.mu.Lock()
	pane := b.pane
	b.mu.Unlock()
	if op == "close" { // 网页自己也会关窗口，不一定是正看着的会话
		b.closeTab(id)
		b.Render()
		return
	}
	if pane == "" {
		return
	}
	g := b.store.Group(pane)
	tab := g.Tab()
	switch op {
	case "tab":
		if g.Index(id) >= 0 && id != tab.ID {
			b.interrupt(pane, "用户切换了标签")
			b.store.Select(id)
		}
	case "new":
		b.store.Add(tab.ID, "", true)
	case "go":
		if address := Resolve(text); address != "" {
			b.load(tab.ID, address, true)
		}
	case "reload":
		if p := b.page(tab.ID); p.err != "" && p.going != "" {
			b.load(tab.ID, p.going, true)
		} else {
			b.stage.Go(tab.ID, op)
		}
	case "back", "forward", "stop":
		b.stage.Go(tab.ID, op)
	case "agent":
		b.toggleAgent(pane)
	case "yes":
		b.accept(pane, tab)
	case "no":
		b.refuse(pane, tab)
	case "company":
		b.interrupt(pane, "用户换了公司")
		if err := b.store.SetCompany(pane, text); err != nil {
			b.Log("公司没存下: %v", err)
		}
	case "login":
		b.editLogin(tab, "")
	case "accounts":
		if err := b.store.SetAccounts(text); err != nil {
			b.Log("账号文件位置没存下: %v", err)
		}
		b.mu.Lock()
		b.tried = map[string]bool{}
		b.asked = time.Time{}
		b.mu.Unlock()
	case "hide":
		_ = b.store.SetOpen(pane, false)
	case "full":
		b.mu.Lock()
		b.full[pane] = !b.full[pane]
		b.mu.Unlock()
	case "float":
		if b.Float != nil {
			b.Float(pane)
		}
		return
	case "aside":
		b.OpenURL(text)
		return
	case "step": // 下一个、上一个标签；text 是第几个，last 是最后一个
		at := g.Index(tab.ID) + id
		if text == "last" {
			at = len(g.Tabs) - 1
		} else if n, err := strconv.Atoi(text); err == nil {
			at = n - 1
		} else {
			at = (at + len(g.Tabs)) % len(g.Tabs)
		}
		if at >= 0 && at < len(g.Tabs) && g.Tabs[at].ID != tab.ID {
			b.interrupt(pane, "用户切换了标签")
			b.store.Select(g.Tabs[at].ID)
		}
	case "typed":
		b.suggest(g.Company, text)
		return
	case "star":
		p := b.page(tab.ID)
		b.star(b.mask(g.Company).Bare(p.URL), p.Title)
	case "unstar":
		b.star(text, "")
	case "dark":
		b.setDark(!b.dark())
	case "chrome":
		b.confirmImport(g.Company)
		return
	case "width":
		_ = b.store.SetWidth(id)
		return // 拖的时候那边已经画好了
	}
	b.Render()
}

// Render 按现在的状态重画面板。
func (b *Browser) Render() {
	b.drawing.Lock() // 一次画一张，后算出来的不会被先算的盖掉
	defer b.drawing.Unlock()
	b.mu.Lock()
	pane := b.pane
	b.mu.Unlock()
	if pane == "" || !b.store.Open(pane) {
		b.stage.Show(Panel{Width: cmp.Or(b.store.Width(), usualWidth)})
		return
	}
	g := b.store.Group(pane)
	b.ensure(g, g.Tab())
	b.offerImport(g.Company)
	b.watchMarks()
	b.drawMarks(g.Company)
	view := Panel{Open: true, Chrome: len(b.importJobs(g.Company)) > 0, Width: cmp.Or(b.store.Width(), usualWidth), Current: g.Tab().ID, Company: g.Company, Companies: b.companyList()}
	b.mu.Lock()
	for _, t := range g.Tabs {
		title := cmp.Or(t.Title, Host(t.URL), "新标签")
		view.Tabs = append(view.Tabs, TabView{t.ID, title})
	}
	if p := b.pages[g.Tab().ID]; p != nil {
		view.Address, view.Loading, view.Back, view.Forward, view.Error = cmp.Or(p.going, p.URL), p.Loading, p.Back, p.Forward, p.err
	}
	s := b.sessions[pane]
	view.Agent = "idle"
	if s != nil && s.active() {
		view.Agent, view.Doing = "active", s.doing
	}
	if !b.agent {
		view.Agent = "off"
	}
	asking, login := s != nil && s.asking, s != nil && s.login
	form, own := b.forms[g.Tab().ID], b.notice
	view.Full = b.full[pane]
	address := ""
	if p := b.pages[g.Tab().ID]; p != nil {
		address = p.URL
	}
	b.mu.Unlock()
	if view.Agent != "off" && b.stopped(pane) {
		view.Agent, view.Doing = "stopped", ""
	}
	view.Starred, view.Dark = b.starred(address), b.dark()
	switch {
	case asking && view.Agent == "stopped":
		view.Notice, view.Yes, view.No = "会话 AI 想继续操作网页，之前被你停用了", "允许", "不用"
	case login:
		view.Notice, view.Yes, view.No = "会话 AI 要登录这个网站，还没存过账号", "存账号", "不用"
	case own != nil:
		view.Notice, view.Yes, view.No = own.text, own.button, own.dismiss
	case form.text != "":
		view.Notice, view.Yes, view.No = form.text, form.button, "不用"
	}
	b.stage.Show(view)
	b.trim(g.Tab().ID)
}

func (b *Browser) dark() bool { return !ask(b.store, func(d *saved) bool { return d.Bright }) }

// setDark 改了以后，开着的网页都放掉，点回去按新的样子载入。
func (b *Browser) setDark(on bool) {
	if err := b.store.change(func(d *saved) { d.Bright = !on }); err != nil {
		b.Log("浏览器设置没存下: %v", err)
	}
	b.stage.Dark(on)
	b.mu.Lock()
	ids := slices.Collect(maps.Keys(b.pages))
	b.mu.Unlock()
	for _, id := range ids {
		b.drop(id)
	}
}

// mostLive 是最多同时留着几个网页；再多就放掉最久没用的，点回去时重新载入。
const mostLive = 8

func (b *Browser) trim(current int) {
	b.mu.Lock()
	b.pages[current].touch()
	oldest, live := 0, 0
	for id, p := range b.pages {
		if live++; id != current && !p.Loading && (oldest == 0 || p.used.Before(b.pages[oldest].used)) {
			oldest = id
		}
	}
	b.mu.Unlock()
	if g, ok := b.store.Holder(oldest); live > mostLive && oldest != 0 && !(ok && b.acting(g.Pane)) {
		b.drop(oldest)
	}
}

func (p *page) touch() {
	if p != nil {
		p.used = time.Now()
	}
}
