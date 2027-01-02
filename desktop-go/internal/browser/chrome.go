package browser

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

// Chrome 是用户自己的 Chrome，只读。
type Chrome interface {
	Path(name string) string                        // 它存东西的那个目录下的
	Has(profile string) bool                        // 有没有存过登录
	Refused(file string) bool                       // 系统不让读
	Key() []byte                                    // 会卡住：系统弹框问开机密码，用户点了才有结果
	Cookies(profile string) ([]ChromeCookie, error) // 读的是临时副本，Chrome 开着也行
	OpenSettings()                                  // 系统设置里放行的那一页
}

// notice 是工具栏下面那一行话；button、dismiss 空的就不出现那个按钮。
type notice struct {
	text, button, dismiss string
	yes, no               func()
}

func (b *Browser) say(n *notice) {
	b.mu.Lock()
	b.notice = n
	b.mu.Unlock()
	b.Render()
}

type importJob struct{ company, profile string }

// importJobs 是哪家公司带哪个 Chrome 身份的；眼前这家排最前，先带好先能用。没有对应关系就把默认身份带进「不分公司」。
func (b *Browser) importJobs(current string) (jobs []importJob) {
	if b.Chrome == nil {
		return nil
	}
	known := b.Profiles.Profiles
	if len(known) == 0 {
		known = map[string]string{"": "Default"}
	}
	for company, profile := range known {
		if b.Chrome.Has(profile) {
			jobs = append(jobs, importJob{company, profile})
		}
	}
	slices.SortFunc(jobs, func(a, z importJob) int {
		if (a.company == current) != (z.company == current) {
			return map[bool]int{true: -1, false: 1}[a.company == current]
		}
		return cmp.Compare(a.company, z.company)
	})
	return jobs
}

// offerImport 第一次打开面板时问一次；点了「不用」就不再问，入口一直在「更多」里。
func (b *Browser) offerImport(company string) {
	if ask(b.store, func(d *saved) bool { return d.AskedChrome }) || len(b.importJobs(company)) == 0 {
		return
	}
	b.mu.Lock()
	first := !b.offered
	b.offered = true
	b.mu.Unlock()
	if !first {
		return
	}
	go func() {
		b.mu.Lock()
		free := b.notice == nil && !b.importing // 用户已经自己点开了就不再问
		if free {
			b.notice = &notice{"可以把 Chrome 里的网站登录带过来", "带过来…", "不用", func() { b.confirmImport(company) }, b.askedImport}
		}
		b.mu.Unlock()
		if free {
			b.Render()
		}
	}()
}

func (b *Browser) askedImport() {
	if err := b.store.change(func(d *saved) { d.AskedChrome = true }); err != nil {
		b.Log("浏览器设置没存下: %v", err)
	}
}

const importFacts = `%d 家公司各带各的，互不混用。点「带过来」后，系统会弹框要这台 Mac 的开机密码，输完点「允许」。

带过来以后：
· 会话 AI 操作这些网站，用的就是你的登录身份
· 同一个网站两边都登过的，多数会换成 Chrome 里那份
· 两边是同一次登录，一边退出，另一边也可能要重新登
· Google 等少数网站认浏览器，可能要重新登一次`

func (b *Browser) confirmImport(company string) {
	jobs := b.importJobs(company)
	if len(jobs) == 0 {
		b.say(&notice{text: "没找到能带的 Chrome 登录", dismiss: "知道了"})
		return
	}
	b.stage.Confirm("把 Chrome 里的登录带进 Tower？", fmt.Sprintf(importFacts, len(jobs)), "带过来", func(yes bool) {
		b.mu.Lock()
		start := yes && !b.importing
		b.importing = b.importing || start
		b.mu.Unlock()
		if !start {
			return
		}
		b.askedImport()
		b.runImport(jobs)
		b.mu.Lock()
		b.importing = false
		b.mu.Unlock()
	})
}

func (b *Browser) runImport(jobs []importJob) {
	if !b.waitAllowed(filepath.Join(jobs[0].profile, "Cookies")) {
		return
	}
	b.say(&notice{text: "等你在弹出的框里输开机密码…"})
	password := b.Chrome.Key()
	if len(password) == 0 {
		b.say(&notice{text: "没带成：系统没给 Chrome 的钥匙，可能点了拒绝", dismiss: "关闭"})
		return
	}
	var failed, short []string
	sites := 0
	for i, job := range jobs {
		b.say(&notice{text: fmt.Sprintf("正在带登录… %d/%d 家", i+1, len(jobs))})
		n, lost, err := b.importOne(job, password)
		if err != nil {
			b.Log("Chrome 登录没带成（第 %d 家）: %v", i+1, err)
			failed = append(failed, cmp.Or(job.company, "不分公司"))
		}
		sites += n - len(lost)
		short = append(short, lost...)
	}
	b.Log("Chrome 登录带过来: %d 家，%d 个网站，%d 家没成，%d 个网站没带全", len(jobs), sites, len(failed), len(short))
	done := fmt.Sprintf("带好 %d 家公司、%d 个网站", len(jobs)-len(failed), sites)
	if len(failed) > 0 {
		done += "；没带成：" + strings.Join(failed, "、")
	} else if len(short) > 0 {
		done += fmt.Sprintf("，%d 个没带全：%s", len(short), strings.Join(short, "、"))
	}
	b.say(&notice{done, "刷新网页", "知道了", func() { b.Pick("reload", 0, "") }, nil})
}

// waitAllowed：新版系统默认不让别的程序读 Chrome 存的东西，也不弹框问，只能用户去设置里打开；说清楚并等着。
func (b *Browser) waitAllowed(file string) bool {
	if !b.Chrome.Refused(file) {
		return true
	}
	gone := make(chan struct{})
	n := &notice{"请到设置里展开 Tower、打开「Google Chrome」，不然系统不让读", "打开设置", "不用", nil, func() { close(gone) }}
	n.yes = func() { b.Chrome.OpenSettings(); b.say(n) }
	b.say(n)
	for end := time.Now().Add(10 * time.Minute); time.Now().Before(end); {
		select {
		case <-gone:
			return false
		case <-time.After(time.Second):
		}
		if !b.Chrome.Refused(file) {
			return true
		}
	}
	b.say(nil)
	return false
}

// importOne 带一家：写进去，读回来核对，再清掉旧的。返回换了几个网站、其中没带全的。
func (b *Browser) importOne(job importJob, password []byte) (int, []string, error) {
	rows, err := b.Chrome.Cookies(job.profile)
	if err != nil {
		return 0, nil, err
	}
	chrome, ok := unseal(rows, password, float64(time.Now().Unix()))
	if !ok {
		return 0, nil, errors.New("钥匙对不上")
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	space := b.store.Space(job.company)
	defer b.stage.CloseLogins(space)
	mine, err := b.logins(ctx, space)
	if err != nil {
		return 0, nil, err
	}
	b.Log("Chrome 登录：这一家 Chrome 里有 %d 条，Tower 里原来有 %d 条", len(chrome), len(mine))
	swaps := plan(chrome, mine)
	var write, clearing []Cookie
	for _, s := range swaps {
		write = append(write, s.write...)
	}
	if err := b.writeLogins(ctx, space, write); err != nil {
		return 0, nil, err
	}
	now, err := b.logins(ctx, space)
	if err != nil {
		return 0, nil, err
	}
	lost := missed(swaps, now)
	for site, s := range swaps {
		if !lost[site] { // 没写全的不清，清了就两头都没有了
			for _, c := range s.clear {
				c.Session, c.Expires = false, 1 // 写一条早就过期的，内核会把原来那条删掉
				clearing = append(clearing, c)
			}
		}
	}
	err = b.writeLogins(ctx, space, clearing)
	return len(swaps), slices.Sorted(maps.Keys(lost)), err
}

func (b *Browser) logins(ctx context.Context, space string) ([]Cookie, error) {
	said, err := b.stage.Logins(ctx, space, "Network.getAllCookies", "{}")
	if err != nil {
		return nil, err
	}
	var got struct{ Cookies []Cookie }
	if json.Unmarshal([]byte(said), &got) != nil {
		return nil, errors.New("登录读回来看不懂") // 原因里可能带着内容，不往外说
	}
	return got.Cookies, nil
}

// writeLogins 一次一百条；一批里有一条不合规矩内核会整批不要，就改成一条条写。
func (b *Browser) writeLogins(ctx context.Context, space string, all []Cookie) error {
	send := func(batch []Cookie) error {
		out := make([]Cookie, len(batch))
		for i, c := range batch {
			out[i] = c.writing()
		}
		raw, err := json.Marshal(map[string]any{"cookies": out})
		if err == nil {
			_, err = b.stage.Logins(ctx, space, "Network.setCookies", string(raw))
		}
		return err
	}
	for batch := range slices.Chunk(all, 100) {
		if send(batch) == nil {
			continue
		}
		for _, c := range batch {
			if err := send([]Cookie{c}); err != nil && ctx.Err() != nil {
				return context.Cause(ctx)
			}
		}
	}
	return nil
}
