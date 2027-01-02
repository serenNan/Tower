package browser

import (
	"cmp"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

// Mark 是书签栏上的一格；文件夹没有网址，点开是里面那些。
type Mark struct {
	Title    string `json:"title"`
	URL      string `json:"url,omitempty"`
	Own      bool   `json:"own,omitempty"` // 用户自己加的，能去掉
	Children []Mark `json:"children,omitempty"`
}

type chromeMark struct {
	ID       string        `json:"id"`
	Name     string        `json:"name"`
	URL      string        `json:"url"`
	Type     string        `json:"type"`
	Children *[]chromeMark `json:"children"`
}

// readBookmarks 读 Chrome 自己存的书签栏；它正在写、读不全时返回 nil。
func readBookmarks(file string) *chromeMark {
	raw, err := os.ReadFile(file)
	var saved struct {
		Roots struct {
			Bar *chromeMark `json:"bookmark_bar"`
		} `json:"roots"`
	}
	if err != nil || json.Unmarshal(raw, &saved) != nil {
		return nil
	}
	return saved.Roots.Bar
}

func (c chromeMark) marks() []Mark {
	if c.Children == nil {
		return nil
	}
	var out []Mark
	for _, one := range *c.Children {
		m := Mark{Title: cmp.Or(one.Name, one.URL, "文件夹"), Children: one.marks()}
		if one.Children == nil {
			if WebURL(one.URL) == nil {
				continue // 小脚本、本机文件这些开不了
			}
			m.URL = one.URL
		}
		out = append(out, m)
	}
	return out
}

type bar struct {
	chrome  []Mark
	changed time.Time // Chrome 那份书签上次改动的时间
	sites   map[string][]Mark
	version int
	drawn   string // 上次画的是哪家、哪一版
}

// watchMarks 面板开着时隔几秒看一眼：在 Chrome 里改了书签，这里跟上。
func (b *Browser) watchMarks() {
	b.watching.Do(func() {
		if b.Chrome == nil {
			return
		}
		go func() {
			for ; ; time.Sleep(3 * time.Second) {
				b.mu.Lock()
				pane := b.pane
				b.mu.Unlock()
				if pane != "" && b.store.Open(pane) && b.refreshMarks() {
					b.Render()
				}
			}
		}()
	})
}

func (b *Browser) refreshMarks() bool {
	file := b.Chrome.Path(filepath.Join("Default", "Bookmarks"))
	info, err := os.Stat(file)
	b.mu.Lock()
	same := err != nil && b.bar.changed.IsZero() || err == nil && info.ModTime().Equal(b.bar.changed)
	b.mu.Unlock()
	if same {
		return false
	}
	var marks []Mark
	var at time.Time
	if err == nil {
		got := readBookmarks(file)
		if got == nil {
			return false
		}
		marks, at = got.marks(), info.ModTime()
	}
	b.mu.Lock()
	b.bar.chrome, b.bar.changed = marks, at
	b.bar.version++
	b.mu.Unlock()
	return true
}

// drawMarks 公司的站点在前，然后是用户自己加的，最后是 Chrome 的；没变就不重画。
func (b *Browser) drawMarks(company string) {
	mine := ask(b.store, func(d *saved) []Favorite { return slices.Clone(d.Favorites) })
	b.mu.Lock()
	marks := slices.Clone(b.bar.sites[company])
	for _, f := range mine {
		if !slices.ContainsFunc(marks, func(m Mark) bool { return m.URL == f.URL }) {
			marks = append(marks, Mark{Title: cmp.Or(f.Title, Host(f.URL)), URL: f.URL, Own: true})
		}
	}
	marks = append(marks, b.bar.chrome...)
	key := company + "\n" + strconv.Itoa(b.bar.version)
	same := key == b.bar.drawn
	b.bar.drawn = key
	b.mu.Unlock()
	if !same {
		b.stage.Marks(marks)
	}
}

func (b *Browser) redrawMarks() {
	b.mu.Lock()
	b.bar.version++
	b.mu.Unlock()
}

// star 把当前网页加进常用站，已经有了就去掉。
func (b *Browser) star(address, title string) {
	if WebURL(address) == nil {
		return
	}
	err := b.store.change(func(d *saved) {
		at := slices.IndexFunc(d.Favorites, func(f Favorite) bool { return f.URL == address })
		if at >= 0 {
			d.Favorites = slices.Delete(d.Favorites, at, at+1)
		} else {
			d.Favorites = append(d.Favorites, Favorite{address, title})
		}
	})
	if err != nil {
		b.Log("常用站没存下: %v", err)
	}
	b.redrawMarks()
}

func (b *Browser) starred(address string) bool {
	return ask(b.store, func(d *saved) bool {
		return slices.ContainsFunc(d.Favorites, func(f Favorite) bool { return f.URL == address })
	})
}

// tenants 问 Tower 要公司清单和它们的站点。
func (b *Browser) tenants(ctx context.Context) (names []string) {
	var got struct {
		Tenants []struct {
			Company string `json:"company"`
			Sites   []Mark `json:"sites"`
		} `json:"tenants"`
	}
	raw, err := b.Fetch(ctx, "/tenant-sites")
	if err != nil || json.Unmarshal(raw, &got) != nil {
		return nil
	}
	sites := map[string][]Mark{}
	for _, t := range got.Tenants {
		names = append(names, t.Company)
		for _, s := range t.Sites {
			if WebURL(s.URL) != nil {
				sites[t.Company] = append(sites[t.Company], Mark{Title: cmp.Or(strings.TrimSpace(s.Title), Host(s.URL)), URL: s.URL})
			}
		}
	}
	b.mu.Lock()
	b.bar.sites = sites
	b.bar.version++
	b.mu.Unlock()
	return names
}
