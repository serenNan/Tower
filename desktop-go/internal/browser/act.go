package browser

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"net/url"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

func fail(err error) Reply { return refuse("%v", err) }

func pause(ctx context.Context, d time.Duration) error {
	select {
	case <-time.After(d):
		return nil
	case <-ctx.Done():
		return context.Cause(ctx)
	}
}

// call 在网页里跑一个准备好的函数；网页换过页就先把脚本放进去。
func (b *Browser) call(ctx context.Context, g Group, id int, name string, args map[string]any, into any) error {
	if cause := context.Cause(ctx); cause != nil {
		return cause
	}
	// 每次都看：点一下、等一会儿的工夫，网页可能已经跳到内网去了
	if name != "unveil" && !b.allowed(g, b.page(id).URL) {
		return errBarred
	}
	mask := b.mask(g.Company)
	mask.mu.Lock()
	words := make([]string, len(mask.words))
	for i, w := range mask.words {
		words[i] = w.text
	}
	mask.mu.Unlock()
	if args == nil {
		args = map[string]any{}
	}
	all := map[string]any{"name": name, "args": args, "mask": map[string]any{"words": words, "pattern": mask.Pattern()}}
	const run = `if(!globalThis.towerAgent?.run)return '__missing__';return await towerAgent.run(name,args,mask)`
	said, err := b.stage.Run(ctx, id, run, all)
	if err == nil && said == `"__missing__"` {
		if _, err = b.stage.Run(ctx, id, readJS+"\n"+actJS, nil); err == nil {
			said, err = b.stage.Run(ctx, id, run, all)
		}
	}
	if cause := context.Cause(ctx); cause != nil {
		b.halt(ctx, id)
		return cause
	}
	if err != nil {
		b.Log("浏览器脚本没跑成 %s: %v", name, err)
		return errors.New("页面没有响应这一步，请重新读取页面")
	}
	return json.Unmarshal([]byte(said), into)
}

// halt 让还在网页里跑的那一步停手，不等它自己做完。
func (b *Browser) halt(ctx context.Context, id int) {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Second)
	defer cancel()
	_, _ = b.stage.Run(ctx, id, `if(globalThis.towerAgent)towerAgent.halt=true`, nil)
}

var errBarred = errors.New("这个网页 AI 不能操作：Tower 自己的页面和本机服务不行；内网或 IP 地址要用户先在地址栏打开一次")

// own 说的是不是 Tower 自己；服务地址也可能是个外网域名，所以要最先看。
func (b *Browser) own(u *url.URL) bool {
	port := func(u *url.URL) string {
		return cmp.Or(u.Port(), map[string]string{"http": "80", "https": "443"}[u.Scheme])
	}
	own := WebURL(b.Server())
	return own != nil && strings.EqualFold(own.Hostname(), u.Hostname()) && port(own) == port(u)
}

// allowed：外面的网站都行；内网的要用户自己在这个会话里打开过，或者写在他选的账号文件里；Tower 自己的页面和本机服务一律不行。
func (b *Browser) allowed(g Group, address string) bool {
	u := WebURL(address)
	if u == nil {
		return false
	}
	if b.own(u) {
		return false
	}
	if b.External(u) {
		return true
	}
	host := strings.ToLower(u.Hostname())
	if host == "localhost" || strings.HasSuffix(host, ".localhost") ||
		strings.HasPrefix(host, "127.") || host == "::1" || host == "0.0.0.0" {
		return false
	}
	b.mu.Lock()
	opened := b.visited[g.Pane+" "+Site(address)]
	b.mu.Unlock()
	_, listed := b.fromFile(address, g.Company)
	return opened || listed
}

func (b *Browser) perform(ctx context.Context, s *session, r Request) Reply {
	g := b.store.Group(r.Pane)
	switch r.Action {
	case "tabs", "company":
		return b.annotate(Reply{"ok": true, "tabs": b.tabs(g)}, g)
	case "tab":
		n, err := strconv.Atoi(r.Text)
		if err != nil || n < 1 || n > len(g.Tabs) {
			return Reply{"ok": false, "error": "没有第 " + r.Text + " 个标签", "tabs": b.tabs(g)}
		}
		b.store.Select(g.Tabs[n-1].ID)
		g = b.store.Group(r.Pane)
		b.ensure(g, g.Tab())
		return b.annotate(Reply{"ok": true, "tabs": b.tabs(g)}, g)
	case "navigate", "new_tab", "back", "forward", "reload":
		return b.navigate(ctx, s, r, g)
	}
	id := g.Tab().ID
	if p := b.page(id); g.Tab().URL == "" && p.URL == "" && p.going == "" {
		return b.annotate(refuse("当前标签是空白页，先用 navigate 打开网址"), g)
	}
	if b.ensure(g, g.Tab()) {
		b.settle(ctx, id, 8*time.Second)
	}
	switch now := b.page(id); {
	case now.URL == "" && now.err != "":
		return refuse("网页打不开：%s", now.err)
	case now.URL == "":
		return refuse("网页还没打开，过几秒再读")
	case !b.allowed(g, now.URL):
		return fail(errBarred)
	}
	if s.seen == 0 {
		s.seen = len(g.Tabs)
	}
	switch r.Action {
	case "snapshot":
		return b.annotate(b.snapshot(ctx, s, g, id, r.Text), g)
	case "screenshot":
		return b.annotate(b.screenshot(ctx, g, id), g)
	case "wait", "wait_gone":
		return b.wait(ctx, g, id, r.Text, r.Action == "wait_gone")
	}
	return b.act(ctx, s, r, g, id)
}

func (b *Browser) act(ctx context.Context, s *session, r Request, g Group, id int) Reply {
	before := b.mark(id, g)
	reply := Reply{}
	args := map[string]any{"action": r.Action, "ref": r.Ref, "next": r.NextRef, "text": r.Text, "x": r.X, "y": r.Y, "real": true}
	switch r.Action {
	case "login":
		reply = b.fillLogin(ctx, r, g, id)
	case "upload":
		reply = b.upload(ctx, r, g, id, args)
	default:
		if err := b.call(ctx, g, id, "act", args, &reply); err != nil {
			if after := b.page(id); after.commits <= before.commits { // 标签被关掉的话是 0 // 点完就换页时脚本来不及回话，不算失败
				return fail(err)
			}
			reply = Reply{"ok": true}
		}
		b.press(ctx, g, id, r.Action == "hover", before, reply)
		if cause := context.Cause(ctx); cause != nil {
			return fail(cause)
		}
	}
	if detail, _ := reply["detail"].(string); detail != "" {
		b.Log("浏览器页面脚本出错 %s: %s", r.Action, detail)
		delete(reply, "detail")
	}
	b.outcome(ctx, s, g, id, before, reply)
	if clicked := reply["clicked"]; r.Action == "fill_click" && clicked == true {
		delete(reply, "clicked")
		for key, v := range b.annotate(b.snapshot(ctx, s, g, id, ""), g) {
			if _, own := reply[key]; !own {
				reply[key] = v
			}
		}
	}
	return reply
}

// press：脚本找准了位置，真正按下去的是内核，网页分不出和人点的有什么不同。内核没点成才由脚本补上。
func (b *Browser) press(ctx context.Context, g Group, id int, hover bool, before marked, reply Reply) {
	spot, _ := reply["aimed"].([]any)
	delete(reply, "aimed")
	if len(spot) != 2 {
		return
	}
	x, _ := spot[0].(float64)
	y, _ := spot[1].(float64)
	soon, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	err := b.stage.Mouse(soon, id, x, y, !hover)
	if err != nil && ctx.Err() == nil {
		b.Log("浏览器没点成，改用脚本点: %v", err)
	}
	moved := func() bool { return b.page(id).commits > before.commits }
	if ctx.Err() != nil || moved() {
		return
	}
	said := Reply{}
	// 等不及回话不等于没点
	sent := err == nil || errors.Is(err, context.DeadlineExceeded)
	if err := b.call(ctx, g, id, "pressed", map[string]any{"sent": sent}, &said); err != nil {
		if !moved() && ctx.Err() == nil {
			reply["note"] = "点下去了，但没读到结果，请重新读取核对"
		}
		return
	}
	maps.Copy(reply, said)
}

// marked 是动作之前网页的样子，用来分清之后的变化是不是它引起的。
type marked struct {
	page
	tabs int
	at   time.Time
}

func (b *Browser) mark(id int, g Group) marked { return marked{b.page(id), len(g.Tabs), time.Now()} }

// settle 等加载告一段落。
func (b *Browser) settle(ctx context.Context, id int, most time.Duration) {
	for end := time.Now().Add(most); b.page(id).Loading && time.Now().Before(end); {
		if pause(ctx, 60*time.Millisecond) != nil {
			return
		}
		if p := b.page(id); p.commits > 0 && time.Since(p.committed) > 1500*time.Millisecond && b.readable(ctx, id) {
			return // 统计脚本、长连接会让加载一直不结束，正文能读了就行
		}
	}
}

func (b *Browser) readable(ctx context.Context, id int) bool {
	said, err := b.stage.Run(ctx, id, `return document.readyState!=='loading'`, nil)
	return err == nil && said == "true"
}

// outcome 等动作的结果落定：换页就等它载好，没换页就看新冒出来的文字。
func (b *Browser) outcome(ctx context.Context, s *session, g Group, id int, before marked, reply Reply) {
	_ = pause(ctx, 150*time.Millisecond)
	b.settle(ctx, id, 6*time.Second)
	for end := time.Now().Add(time.Second); time.Now().Before(end); { // 点了下载链接，文件要晚一点才冒出来
		now := b.page(id)
		if now.loads == before.loads || now.commits != before.commits || now.fails != before.fails || len(now.files) != len(before.files) || pause(ctx, 50*time.Millisecond) != nil {
			break
		}
	}
	b.saved(ctx, id, g, before.at, 5*time.Second, reply)
	now := b.page(id)
	if now.commits != before.commits {
		reply["navigated"] = true
	}
	if now.URL != before.URL || reply["navigated"] != nil {
		reply["url"] = Display(now.URL, b.mask(g.Company))
	}
	if now.Loading {
		reply["loading"] = true
	}
	b.opened(s, g.Pane, reply)
	if now.URL != "" && !b.allowed(g, now.URL) {
		reply["note"] = errBarred.Error()
		return
	}
	if reply["navigated"] == nil {
		var fresh []any
		if b.call(ctx, g, id, "fresh", nil, &fresh) == nil && len(fresh) > 0 {
			reply["appeared"] = fresh
		}
	}
}

// opened：网页新开的窗口在第几个标签；报过就不再重复。
func (b *Browser) opened(s *session, pane string, reply Reply) {
	g := b.store.Group(pane)
	if n := len(g.Tabs); s.seen > 0 && n > s.seen {
		at := 1 // 编号最大的就是最新开的
		for i, t := range g.Tabs {
			if t.ID > g.Tabs[at-1].ID {
				at = i + 1
			}
		}
		reply["opened"] = fmt.Sprintf("网页打开了新窗口，在第 %d 个标签，要看就 tab %d", at, at)
	}
	s.seen = len(g.Tabs)
}

// saved 报网页的下载存到了哪，每个文件只报一次；正在下的最多等一会儿。
func (b *Browser) saved(ctx context.Context, id int, g Group, since time.Time, most time.Duration, reply Reply) {
	look := func(done bool) (names map[string][]string, waiting bool) {
		b.mu.Lock()
		defer b.mu.Unlock()
		names = map[string][]string{}
		now := b.store.Group(g.Pane)
		for _, t := range now.Tabs {
			p := b.pages[t.ID]
			if p == nil {
				continue
			}
			for _, f := range p.files {
				if f.told || f.started.Before(since) {
					continue
				}
				key, name := map[string]string{"finished": "downloaded", "failed": "download_failed", "started": "downloading"}[f.state], filepath.Base(f.path)
				if f.state == "finished" {
					name = f.path
				}
				names[key] = append(names[key], name)
				waiting = waiting || f.state == "started"
				f.told = done && f.state != "started"
			}
		}
		return names, waiting
	}
	for end := time.Now().Add(most); time.Now().Before(end); {
		if _, waiting := look(false); !waiting || pause(ctx, 100*time.Millisecond) != nil {
			break
		}
	}
	names, _ := look(true)
	for key, list := range names {
		reply[key] = list
	}
}
