package browser

import (
	"crypto/rand"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"sync"
)

// MostTabs 是一个会话在一家公司里最多开几个标签。
const MostTabs = 30

// Tab 的 ID 只在这次运行里有效，网页视图按它找。
type Tab struct {
	ID    int    `json:"-"`
	URL   string `json:"url"`
	Title string `json:"title,omitempty"`
}

// Group 是一个会话在一家公司登录空间里的一组标签。
type Group struct {
	Pane    string `json:"pane"`
	Company string `json:"company,omitempty"`
	Tabs    []*Tab `json:"tabs"`
	Current int    `json:"current"`
}

func (g Group) Tab() *Tab { return g.Tabs[g.Current] }

func (g Group) Index(id int) int {
	return slices.IndexFunc(g.Tabs, func(t *Tab) bool { return t.ID == id })
}

type saved struct {
	Groups    []*Group          `json:"groups"`
	Companies map[string]string `json:"companies"` // 会话 → 最后选的公司；有记录但为空的是用户选了「不分公司」
	Spaces    map[string]string `json:"spaces"`    // 公司 → 登录空间编号
	Open      map[string]bool   `json:"open"`      // 哪些会话开着面板
	Stopped   map[string]string `json:"stopped"`   // 停用了 AI 的会话 → 当时的会话号
	Width     int               `json:"width,omitempty"`
	Accounts  string            `json:"accounts,omitempty"` // 用户选定的账号文件；只记位置
	Favorites []Favorite        `json:"favorites,omitempty"`
	Bright    bool              `json:"bright,omitempty"` // 不把白底网页画成深色

	Adopted     bool `json:"adopted,omitempty"`     // 接过原来那个 Tower 的登录空间了
	AskedChrome bool `json:"askedChrome,omitempty"` // 问过要不要从 Chrome 带登录
}

// Store 记着标签、公司和面板开关，重开后还在。不记账号和密码。
type Store struct {
	mu   sync.Mutex
	path string
	last int
	data saved
}

// Load 读不出来就从空的开始。
func Load(path string) *Store {
	s := &Store{path: path}
	if raw, err := os.ReadFile(path); err == nil {
		_ = json.Unmarshal(raw, &s.data)
	}
	for _, m := range []*map[string]string{&s.data.Companies, &s.data.Spaces, &s.data.Stopped} {
		if *m == nil {
			*m = map[string]string{}
		}
	}
	if s.data.Open == nil {
		s.data.Open = map[string]bool{}
	}
	s.data.Groups = slices.DeleteFunc(s.data.Groups, func(g *Group) bool { return g == nil || len(g.Tabs) == 0 || slices.Contains(g.Tabs, nil) })
	for _, g := range s.data.Groups {
		g.Current = min(max(g.Current, 0), len(g.Tabs)-1)
		for _, t := range g.Tabs {
			s.last++
			t.ID = s.last
			if t.URL != "" && WebURL(t.URL) == nil {
				t.URL = ""
			}
		}
	}
	return s
}

func (s *Store) write() error {
	raw, err := json.MarshalIndent(s.data, "", " ")
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(s.path), 0o700); err != nil {
		return err
	}
	if err := os.WriteFile(s.path+".tmp", raw, 0o600); err != nil {
		return err
	}
	return os.Rename(s.path+".tmp", s.path)
}

func (s *Store) change(edit func(*saved)) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	edit(&s.data)
	return s.write()
}

func ask[T any](s *Store, read func(*saved) T) T {
	s.mu.Lock()
	defer s.mu.Unlock()
	return read(&s.data)
}

// find 找标签在哪一组、第几个；调用前要锁好。
func (s *Store) find(id int) (*Group, int) {
	for _, g := range s.data.Groups {
		if at := g.Index(id); at >= 0 {
			return g, at
		}
	}
	return nil, -1
}

func (g *Group) copy() Group {
	c := *g
	c.Tabs = make([]*Tab, len(g.Tabs))
	for i, t := range g.Tabs {
		one := *t
		c.Tabs[i] = &one
	}
	return c
}

func (s *Store) blank() *Tab {
	s.last++
	return &Tab{ID: s.last}
}

// Group 取会话在当前公司里的那组标签，没有就给一个空白标签。拿到的是副本，改要用下面几个。
func (s *Store) Group(pane string) Group {
	s.mu.Lock()
	defer s.mu.Unlock()
	company := s.data.Companies[pane]
	for _, g := range s.data.Groups {
		if g.Pane == pane && g.Company == company {
			return g.copy()
		}
	}
	g := &Group{Pane: pane, Company: company, Tabs: []*Tab{s.blank()}}
	s.data.Groups = append(s.data.Groups, g)
	return g.copy()
}

// Holder 找标签属于哪一组。
func (s *Store) Holder(id int) (Group, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if g, _ := s.find(id); g != nil {
		return g.copy(), true
	}
	return Group{}, false
}

// Add 在 after 后面开一个新标签；满了返回 0。
func (s *Store) Add(after int, address string, pick bool) (id int) {
	_ = s.change(func(*saved) {
		g, at := s.find(after)
		if g == nil || len(g.Tabs) >= MostTabs {
			return
		}
		tab := s.blank()
		tab.URL, id = address, tab.ID
		g.Tabs = slices.Insert(g.Tabs, at+1, tab)
		if pick {
			g.Current = at + 1
		} else if g.Current > at {
			g.Current++
		}
	})
	return id
}

// Close 关掉一个标签；关到最后一个就留一个空白的。
func (s *Store) Close(id int) {
	_ = s.change(func(*saved) {
		g, at := s.find(id)
		if g == nil {
			return
		}
		g.Tabs = slices.Delete(g.Tabs, at, at+1)
		if len(g.Tabs) == 0 {
			g.Tabs = []*Tab{s.blank()}
		}
		if g.Current > at || g.Current == len(g.Tabs) {
			g.Current--
		}
	})
}

func (s *Store) Select(id int) {
	_ = s.change(func(*saved) {
		if g, at := s.find(id); g != nil {
			g.Current = at
		}
	})
}

// Update 记下标签走到了哪；没变就不写盘。
func (s *Store) Update(id int, address, title string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	g, at := s.find(id)
	if g == nil || g.Tabs[at].URL == address && g.Tabs[at].Title == title {
		return
	}
	g.Tabs[at].URL, g.Tabs[at].Title = address, title
	_ = s.write()
}

// Company 的第二个返回值说的是用户有没有选过。
func (s *Store) Company(pane string) (string, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	name, chosen := s.data.Companies[pane]
	return name, chosen
}

func (s *Store) SetCompany(pane, name string) error {
	return s.change(func(d *saved) { d.Companies[pane] = name })
}

// Space 是公司登录空间的编号，第一次用时生成，之后不变。
func (s *Store) Space(company string) string {
	s.mu.Lock()
	defer s.mu.Unlock()
	if id := s.data.Spaces[company]; id != "" {
		return id
	}
	var b [16]byte
	_, _ = rand.Read(b[:])
	b[6], b[8] = b[6]&0x0f|0x40, b[8]&0x3f|0x80
	id := fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:])
	s.data.Spaces[company] = id
	_ = s.write()
	return id
}

func (s *Store) Open(pane string) bool { return ask(s, func(d *saved) bool { return d.Open[pane] }) }

func (s *Store) SetOpen(pane string, open bool) error {
	return s.change(func(d *saved) {
		if open {
			d.Open[pane] = true
		} else {
			delete(d.Open, pane)
		}
	})
}

// Stopped 说的是用户有没有停用这个会话的 AI；换了会话号就不算了。
func (s *Store) Stopped(pane, sid string) bool {
	return ask(s, func(d *saved) bool { old, ok := d.Stopped[pane]; return ok && (old == sid || old == "" || sid == "") })
}

func (s *Store) SetStopped(pane, sid string, stop bool) error {
	return s.change(func(d *saved) {
		if stop {
			d.Stopped[pane] = sid
		} else {
			delete(d.Stopped, pane)
		}
	})
}

func (s *Store) Width() int           { return ask(s, func(d *saved) int { return d.Width }) }
func (s *Store) SetWidth(w int) error { return s.change(func(d *saved) { d.Width = w }) }
func (s *Store) Accounts() string     { return ask(s, func(d *saved) string { return d.Accounts }) }
func (s *Store) SetAccounts(path string) error {
	return s.change(func(d *saved) { d.Accounts = path })
}

// Prune 清掉已经不在的会话，返回要关掉的标签。空名单多半是没拉到，不动。
func (s *Store) Prune(alive []string) []int {
	if len(alive) == 0 {
		return nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var gone []int
	left := len(s.data.Groups)
	s.data.Groups = slices.DeleteFunc(s.data.Groups, func(g *Group) bool {
		if slices.Contains(alive, g.Pane) {
			return false
		}
		for _, t := range g.Tabs {
			gone = append(gone, t.ID)
		}
		return true
	})
	for pane := range s.data.Companies {
		if !slices.Contains(alive, pane) {
			delete(s.data.Companies, pane)
			delete(s.data.Open, pane)
			delete(s.data.Stopped, pane)
			left = -1
		}
	}
	if left != len(s.data.Groups) {
		_ = s.write()
	}
	return gone
}
