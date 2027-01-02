package browser

import (
	"cmp"
	"context"
	_ "embed"
	"net/url"
	"strings"
	"sync"
	"time"
)

// Stage 是真正放网页的那一层（Mac 见 internal/webpatch），这里只管叫它做什么。
type Stage interface {
	Open(id int, space, address string)                                                   // 没有这个标签的网页就建一个；address 空的只建不载
	Go(id int, step string)                                                               // back、forward、reload、stop
	Close(id int)                                                                         //
	Run(ctx context.Context, id int, script string, args map[string]any) (string, error)  // 在独立脚本环境里跑，返回 JSON
	Mouse(ctx context.Context, id int, x, y float64, press bool) error                    // 像真鼠标那样移过去，press 再点一下
	Shot(ctx context.Context, id int, path string) (width, height int, err error)         //
	Offer(id int, files []string)                                                         // 登记要传的文件，等网页来要；空的是作废
	Show(Panel)                                                                           //
	AskLogin(site, user, note string, known bool, done func(user, password, what string)) // what：save、delete，空的是取消
	Confirm(title, text, yes string, done func(yes bool))                                 //
	Logins(ctx context.Context, space, method, args string) (string, error)               // 读写一个登录空间里的网站登录
	Marks([]Mark)                                                                         // 书签栏
	Suggest(typed string, found []Mark)                                                   // 地址栏底下的联想
	Dark(on bool)                                                                         // 之后新开的网页要不要画成深色
	Sounding() bool                                                                       // 右侧网页里有没有哪个正在出声或用麦克风
	CloseLogins(space string)                                                             // 用完存盘
}

// Vault 是系统钥匙串。
type Vault interface {
	Names() []string
	Read(name string) []byte
	Write(name string, data []byte) error // 空的是删除
}

// PageState 是一个网页这会儿的样子。
type PageState struct {
	URL, Title             string
	Loading, Back, Forward bool
}

// Panel 是右侧面板该画成什么样。
type Panel struct {
	Open      bool      `json:"open"`
	Width     int       `json:"width"`
	Tabs      []TabView `json:"tabs"`
	Current   int       `json:"current"`
	Address   string    `json:"address"`
	Loading   bool      `json:"loading"`
	Back      bool      `json:"back"`
	Forward   bool      `json:"forward"`
	Error     string    `json:"error"`
	Company   string    `json:"company"`
	Companies []string  `json:"companies"`
	Agent     string    `json:"agent"`   // off 没开、stopped 停用、idle 空着、active 正在用
	Doing     string    `json:"doing"`   // AI 正在做什么
	Notice    string    `json:"notice"`  // 工具栏下面那一行话
	Yes       string    `json:"yes"`     // 那一行主按钮的字，空的不出现
	No        string    `json:"no"`      // 次要按钮，同上
	Full      bool      `json:"full"`    // 铺满窗口
	Chrome    bool      `json:"chrome"`  // 有 Chrome 登录可带
	Starred   bool      `json:"starred"` // 当前网页在常用站里
	Dark      bool      `json:"dark"`    // 白底网页画成深色
}

type TabView struct {
	ID    int    `json:"id"`
	Title string `json:"title"`
}

type page struct {
	PageState
	commits, fails int
	loads          int // 开始载入过几次；没换页也没失败的，多半是下载
	err            string
	going          string // 正要去、还没换上的网址；打不开时留着给用户看
	committed      time.Time
	used           time.Time // 最近一次显示着或被 AI 用
	shown          time.Time // 会话最近一次开着面板，或 AI 最近一次用它
	files          []*file
}

type file struct {
	path, state string // state：started、finished、failed
	started     time.Time
	told        bool
}

type session struct {
	sid     string
	stop    func()                  // 关掉通信口
	busy    bool                    //
	cancel  context.CancelCauseFunc // 停下正在做的那一步
	used    time.Time               // 最近一次操作；归还后清空
	acted   time.Time
	doing   string
	asking  bool // 停用期间 AI 又想操作，等用户点
	login   bool // 没存过账号，等用户存
	seen    int  // 已经告诉过 AI 有几个标签
	blocked bool // 网页要选文件，没弹框
	popups  int  // 这一步开出了几个新窗口
}

// idle 过这么久没有新操作就自动归还。
const idle = 10 * time.Minute

func (s *session) active() bool { return s != nil && !s.used.IsZero() && time.Since(s.used) < idle }

// Browser 管一个窗口里的内置浏览器。
type Browser struct {
	Fetch    func(ctx context.Context, path string) ([]byte, error) // 问 Tower 服务
	Server   func() string                                          // Tower 服务地址
	External func(*url.URL) bool                                    // AI 能打开哪些网址；自动测试会换掉
	Locked   func() bool                                            // 上着锁时 AI 什么都不能做；没有就当没锁
	Log      func(format string, args ...any)
	Float    func(pane string) // 把会话放进浮窗
	Chrome   Chrome            // 没有就不能带登录
	Profiles Profiles
	Hidden   time.Duration // 收起面板或切到别的会话后，网页再留多久；过了就放掉，再打开时重新载入

	stage Stage
	store *Store
	vault Vault

	drawing, knocking sync.Mutex

	mu        sync.Mutex
	pane      string // 主窗口正看着哪个会话
	agent     bool
	door      func()
	pages     map[int]*page
	sessions  map[string]*session
	masks     map[string]*Mask // 公司 → 代填过的密码；只在内存里
	fills     map[string][]time.Time
	tried     map[string]bool     // 这次运行里自动登录过的公司
	offers    map[int]chan string // 正等网页来要文件的标签
	visited   map[string]bool     // 用户自己在这个会话里打开过的网站，内网的要这样 AI 才能碰
	companies []string
	asked     time.Time         // 上次问公司清单
	full      map[string]bool   // 哪些会话的网页铺满着窗口；只管这次运行
	forms     map[int]loginForm // 停在能代登的登录页的标签
	notice    *notice
	bar       bar
	history   history
	watching  sync.Once
	resting   sync.Once
	offered   bool
	importing bool
	loginWait time.Duration // 点了登录后等多久还停在原地就算没登上
}

//go:embed page_read.js
var readJS string

//go:embed page_act.js
var actJS string

func New(stage Stage, store *Store, vault Vault) *Browser {
	stage.Dark(!ask(store, func(d *saved) bool { return d.Bright }))
	return &Browser{stage: stage, store: store, vault: vault, External: External, Log: func(string, ...any) {},
		pages: map[int]*page{}, sessions: map[string]*session{}, masks: map[string]*Mask{}, fills: map[string][]time.Time{}, tried: map[string]bool{}, offers: map[int]chan string{}, visited: map[string]bool{},
		full: map[string]bool{}, forms: map[int]loginForm{}, loginWait: 5 * time.Second, Hidden: 10 * time.Minute}
}

func (b *Browser) mask(company string) *Mask {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.masks[company] == nil {
		b.masks[company] = &Mask{}
	}
	return b.masks[company]
}

func (b *Browser) page(id int) page {
	b.mu.Lock()
	defer b.mu.Unlock()
	if p := b.pages[id]; p != nil {
		return *p
	}
	return page{}
}

// ensure 让标签有网页可用；刚建的会把上次的网址载回来。
func (b *Browser) ensure(g Group, tab *Tab) (fresh bool) {
	b.mu.Lock()
	if fresh = b.pages[tab.ID] == nil; fresh {
		b.pages[tab.ID] = &page{PageState: PageState{Title: tab.Title, Loading: tab.URL != ""}, going: tab.URL}
	}
	b.mu.Unlock()
	if fresh {
		b.watchHidden()
		b.stage.Open(tab.ID, b.store.Space(g.Company), tab.URL)
	}
	return fresh
}

// Changed 由网页那层告诉这里：what 是 commit（换上了新页面）、finish、fail 或空的。
func (b *Browser) Changed(id int, what, problem string, now PageState) {
	b.mu.Lock()
	p := b.pages[id]
	if p == nil {
		b.mu.Unlock()
		return
	}
	switch what {
	case "commit":
		p.commits, p.err, p.committed = p.commits+1, "", time.Now()
		delete(b.forms, id)
	case "fail": // 那边给的是没打开的网址；网页还是原来那个
		p.fails, p.err, p.going, now.URL = p.fails+1, problem, cmp.Or(now.URL, p.going), p.URL
	}
	if now.Loading && !p.Loading {
		p.loads++
	}
	p.PageState = now
	if what == "commit" || p.err == "" && !now.Loading {
		p.going = ""
	}
	failed := p.err != ""
	b.mu.Unlock()
	if what == "commit" || what == "finish" { // 头一遍可能没装上，载完再补一遍
		go b.listen(id)
	}
	g, ok := b.store.Holder(id)
	if !ok {
		return
	}
	if mask := b.mask(g.Company); !failed && WebURL(now.URL) != nil { // 还没换上网页时是空的，别把存着的网址冲掉
		b.store.Update(id, mask.Bare(now.URL), mask.Hide(now.Title))
	}
	if what == "finish" {
		go b.autoLogin(g, id, now.URL)
		if mask := b.mask(g.Company); !failed {
			if err := b.history.add(g.Company, mask.Bare(now.URL), mask.Hide(now.Title)); err != nil {
				b.Log("浏览历史没存下: %v", err)
			}
		}
	}
	b.Render()
}

// mostPopups 是 AI 做一步时网页最多能开出几个新窗口。
const mostPopups = 3

// Popup 是网页要开新窗口，返回新标签的编号，0 是不让开：只有用户刚点过（touched），或 AI 点出来的才开；AI 点出来的不切过去。
func (b *Browser) Popup(opener int, touched bool) int {
	g, ok := b.store.Holder(opener)
	acting := ok && b.acting(g.Pane)
	if !acting && !touched {
		return 0
	}
	if acting {
		b.mu.Lock()
		s := b.sessions[g.Pane]
		full := s == nil || s.popups >= mostPopups
		if !full {
			s.popups++
		}
		b.mu.Unlock()
		if full {
			return 0
		}
	}
	id := b.store.Add(opener, "", !acting)
	if id == 0 {
		return 0
	}
	b.mu.Lock()
	b.pages[id] = &page{PageState: PageState{Loading: true}}
	b.mu.Unlock()
	go b.Render()
	return id
}

// acting：AI 正在操作或刚操作完，这时网页的动静算它引起的。
func (b *Browser) acting(pane string) bool {
	b.mu.Lock()
	defer b.mu.Unlock()
	s := b.sessions[pane]
	return s.active() && (s.busy || time.Since(s.acted) < 5*time.Second)
}

// FullWanted 说的是网页要占满屏幕时让不让：AI 点出来的不让，免得突然盖住用户的屏幕。
func (b *Browser) FullWanted(id int) bool {
	g, ok := b.store.Holder(id)
	return ok && !b.acting(g.Pane)
}

// FilesWanted 说的是网页要选文件时该不该弹系统框：AI 点出来的不弹。
func (b *Browser) FilesWanted(id int) bool {
	g, ok := b.store.Holder(id)
	if !ok || !b.acting(g.Pane) {
		return ok
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	if s := b.sessions[g.Pane]; s != nil {
		s.blocked = true
	}
	return false
}

// Downloaded 记下网页的下载走到哪了。
func (b *Browser) Downloaded(id int, path, state string) {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.pages[id]
	if p == nil {
		return
	}
	for _, f := range p.files {
		if f.path == path {
			f.state = state
			return
		}
	}
	if len(p.files) > 50 {
		p.files = p.files[1:]
	}
	p.files = append(p.files, &file{path: path, state: state, started: time.Now()})
}

// Dialog 是网页弹了框、停住了：立刻告诉 AI。shown 为假是用户没开着这个网页，框没弹出来，已按取消处理。
func (b *Browser) Dialog(id int, text string, shown bool) {
	g, ok := b.store.Holder(id)
	if !ok || g.Tab().ID != id {
		return
	}
	what := "，要用户在 Mac 上点选"
	if !shown {
		what = "，用户没开着这个网页，已按取消处理；要点确定，请用户先打开这个会话的浏览器再做"
	}
	b.interrupt(g.Pane, "网页弹窗「"+cut(b.mask(g.Company).Hide(strings.Join(strings.Fields(text), " ")), 200)+"」"+what)
}
