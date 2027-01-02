package browser

import (
	"context"
	"os"
	"path/filepath"
	"slices"
	"time"
)

// annotate 附上当前的公司登录空间；没选过就明说，免得拿错客户的登录去操作。
func (b *Browser) annotate(reply Reply, g Group) Reply {
	reply["company"] = g.Company
	if g.Company == "" {
		reply["company"] = "未选公司"
		reply["notice"] = "没选公司，用的是通用登录空间；涉及客户账号先用 company 选"
	}
	return reply
}

func (b *Browser) tabs(g Group) []any {
	mask := b.mask(g.Company)
	var rows []any
	for i, t := range g.Tabs {
		row := map[string]any{"index": i + 1, "title": mask.Hide(t.Title), "url": Display(t.URL, mask)}
		if i == g.Current {
			row["current"] = true
			delete(row, "title") // 正在看的页面标题里可能有敏感内容，读取页面时会遮好再给
		}
		rows = append(rows, row)
	}
	return rows
}

// switchCompany 不带名字就列清单；只认全名，公司名相近时猜错会登进别家的账号。成功返回空，由 perform 接着答。
func (b *Browser) switchCompany(ctx context.Context, r Request) Reply {
	b.mu.Lock()
	names := slices.Clone(b.companies)
	b.mu.Unlock()
	if len(names) == 0 {
		b.loadCompanies(ctx)
		b.mu.Lock()
		names = slices.Clone(b.companies)
		b.mu.Unlock()
	}
	if r.Text == "" {
		return b.annotate(Reply{"ok": true, "companies": names}, b.store.Group(r.Pane))
	}
	if !slices.Contains(names, r.Text) {
		return b.annotate(Reply{"ok": false, "error": "清单里没有「" + r.Text + "」，请写全名", "companies": names}, b.store.Group(r.Pane))
	}
	if context.Cause(ctx) != nil {
		return fail(context.Cause(ctx))
	}
	if err := b.store.SetCompany(r.Pane, r.Text); err != nil {
		return fail(err)
	}
	return nil
}

func (b *Browser) navigate(ctx context.Context, s *session, r Request, g Group) Reply {
	id, address := g.Tab().ID, ""
	fresh := b.ensure(g, g.Tab())
	switch r.Action {
	case "navigate", "new_tab":
		u := Target(r.URL)
		if u == nil {
			return refuse("网址无效")
		}
		if !b.External(u) || b.own(u) {
			return refuse("仅支持外部网站")
		}
		address = u.String()
		if r.Action == "new_tab" {
			if id = b.store.Add(id, "", true); id == 0 {
				return refuse("标签已经开到 %d 个，先关掉几个", MostTabs)
			}
			g = b.store.Group(r.Pane)
			fresh = b.ensure(g, g.Tab())
		}
	case "reload":
		if now := b.page(id).URL; now == "" {
			return refuse("当前标签是空白页")
		} else if !b.allowed(g, now) {
			return fail(errBarred)
		}
	case "back":
		if !b.page(id).Back {
			return refuse("已经是最早的一页")
		}
	case "forward":
		if !b.page(id).Forward {
			return refuse("没有可以前进的页面")
		}
	}
	before := b.mark(id, g)
	if address != "" {
		b.load(id, address, false)
	} else {
		b.stage.Go(id, r.Action)
	}
	if err := b.arrive(ctx, id, before, fresh); err != nil {
		return fail(err)
	}
	now := b.page(id)
	reply := b.annotate(Reply{"ok": true, "url": Display(now.URL, b.mask(g.Company))}, g)
	b.saved(ctx, id, g, before.at, 6*time.Second, reply)
	if reply["downloaded"] != nil || reply["downloading"] != nil {
		return reply
	}
	if !b.allowed(g, now.URL) {
		return fail(errBarred)
	}
	if u := Target(now.URL); address != "" && (u == nil || u.String() != address) {
		reply["redirected"] = true
	}
	if now.Loading {
		reply["loading"] = true
	} else {
		var title string
		if b.call(ctx, g, id, "title", nil, &title) == nil {
			reply["title"] = title
		}
	}
	s.seen = len(b.store.Group(r.Pane).Tabs)
	return reply
}

type navError string

func (e navError) Error() string { return string(e) }

// arrive 等到换上新页面：不要求网址全等（会有跳转、登录页）；只改锚点、站内路由时没有新页面，看网址变没变。
func (b *Browser) arrive(ctx context.Context, id int, before marked, fresh bool) error {
	most := 15 * time.Second
	if fresh {
		most = 20 * time.Second
	}
	var moved, readable time.Time
	for end := time.Now().Add(most); time.Now().Before(end); {
		if err := pause(ctx, 60*time.Millisecond); err != nil {
			return err
		}
		now := b.page(id)
		if now.fails != before.fails && !now.Loading {
			return navError("网页打不开：" + now.err)
		}
		for _, f := range now.files {
			if f.started.After(before.at) {
				return nil
			}
		}
		if now.commits == before.commits && (now.URL == before.URL || now.Loading) {
			continue
		}
		if moved.IsZero() {
			moved = time.Now()
		}
		if !now.Loading {
			return nil
		}
		if readable.IsZero() && b.readable(ctx, id) {
			readable = time.Now()
		}
		if time.Since(moved) > 3*time.Second || !readable.IsZero() && time.Since(readable) > 600*time.Millisecond {
			return nil
		}
	}
	return navError("15 秒内没有打开新页面，可能是下载链接或网络太慢")
}

// fillLogin 把存好的账号填进 AI 指的框；只说填了哪几项，点登录由 AI 自己来。
func (b *Browser) fillLogin(ctx context.Context, r Request, g Group, id int) Reply {
	refs := []string{r.Ref}
	if r.NextRef != "" {
		refs = append(refs, r.NextRef)
	}
	var got struct {
		OK    bool
		Error string
		Slots []*string
	}
	if err := b.call(ctx, g, id, "slots", map[string]any{"refs": refs}, &got); err != nil {
		return fail(err)
	}
	if !got.OK {
		return refuse("%s", got.Error)
	}
	var slots []string
	for _, slot := range got.Slots {
		if slot == nil {
			return refuse("login 要传登录页上的输入框：ref 传账号框，next_ref 传密码框")
		}
		if slices.Contains(slots, *slot) {
			return refuse("这两个框里没有密码框，没有填；密码框要是显示成明文，先点一下它或切回圆点，重新读取再试")
		}
		slots = append(slots, *slot)
	}
	address := b.page(id).URL
	found, err := b.credential(g, address, slices.Contains(slots, "password"))
	if err != nil {
		return fail(err)
	}
	reply := Reply{}
	login := map[string]string{"company": found.Company, "user": found.User, "password": found.Password}
	if err := b.call(ctx, g, id, "login", map[string]any{"refs": refs, "login": login, "site": Site(address)}, &reply); err != nil {
		return fail(err)
	}
	return reply
}

// upload 先登记文件，再点一下，等网页来要；几秒没来要就作废。
func (b *Browser) upload(ctx context.Context, r Request, g Group, id int, args map[string]any) Reply {
	var names []string
	for _, path := range r.Files {
		info, err := os.Stat(path)
		if err != nil || info.IsDir() || !filepath.IsAbs(path) {
			return refuse("要传的文件不在了，请核对路径")
		}
		if own, err := os.Stat(b.store.Accounts()); err == nil && os.SameFile(own, info) {
			return refuse("这是 Tower 的账号密码文件，不传")
		}
		names = append(names, filepath.Base(path))
	}
	if len(names) == 0 {
		return refuse("没给要传的文件")
	}
	args["names"] = names
	said := make(chan string, 1)
	b.mu.Lock()
	b.offers[id] = said
	b.mu.Unlock()
	b.stage.Offer(id, r.Files)
	defer func() {
		b.stage.Offer(id, nil)
		b.mu.Lock()
		delete(b.offers, id)
		b.mu.Unlock()
	}()
	reply := Reply{}
	if err := b.call(ctx, g, id, "act", args, &reply); err != nil {
		return fail(err)
	}
	if reply["ok"] != true {
		return reply
	}
	select {
	case problem := <-said:
		if problem != "" {
			return refuse("%s", problem)
		}
		return Reply{"ok": true, "uploaded": names}
	case <-time.After(4 * time.Second):
		return refuse("点了但网页没有要文件，它可能不是上传按钮；登记的文件已作废")
	case <-ctx.Done():
		return fail(context.Cause(ctx))
	}
}

// Offered 是网页来要登记好的文件了；problem 不空是没给，写着原因。
func (b *Browser) Offered(id int, problem string) {
	b.mu.Lock()
	said := b.offers[id]
	b.mu.Unlock()
	if said != nil {
		select {
		case said <- problem:
		default:
		}
	}
}
