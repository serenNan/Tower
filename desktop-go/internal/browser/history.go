package browser

import (
	"cmp"
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"
)

// Visit 是去过的一页；字段名和从 Chrome 导出的那份一样。
type Visit struct {
	URL   string  `json:"url"`
	Title string  `json:"title"`
	Count int     `json:"visitCount"`
	Last  float64 `json:"lastVisitTime"` // 从 1970 年数的秒
}

// mostVisits 是每家公司最多记多少页，再多就丢掉最久没去的。
const mostVisits = 500

// history 是地址栏联想用的：这里去过的，加上从 Chrome 导出过的。各家公司分开。
type history struct {
	mu       sync.Mutex
	path     string // 空的不存
	support  string // Chrome 导出的那份在这个目录下
	mine     map[string][]Visit
	imported map[string][]Visit
	loaded   bool
}

func (h *history) load() {
	if h.loaded {
		return
	}
	h.loaded, h.mine, h.imported = true, map[string][]Visit{}, map[string][]Visit{}
	if raw, err := os.ReadFile(h.path); err == nil {
		_ = json.Unmarshal(raw, &h.mine)
	}
}

func (h *history) add(company, address, title string) error {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.path == "" || WebURL(address) == nil {
		return nil
	}
	if secret.MatchString(address) { // 带着口令的只记到问号前面
		address = address[:strings.IndexAny(address, "?#;&")]
	}
	h.load()
	all := h.mine[company]
	at := slices.IndexFunc(all, func(v Visit) bool { return v.URL == address })
	if at < 0 {
		all, at = append(all, Visit{URL: address}), len(all)
	}
	all[at].Title, all[at].Count, all[at].Last = title, all[at].Count+1, float64(time.Now().Unix())
	if len(all) > mostVisits {
		slices.SortFunc(all, func(a, z Visit) int { return cmp.Compare(z.Last, a.Last) })
		all = all[:mostVisits]
	}
	h.mine[company] = all
	raw, err := json.Marshal(h.mine)
	if err == nil {
		err = os.WriteFile(h.path+".tmp", raw, 0o600)
	}
	if err == nil {
		err = os.Rename(h.path+".tmp", h.path)
	}
	return err
}

// find 找网址或标题里带这几个字的，去得多的在前。
func (h *history) find(company, profile, text string) []Mark {
	text = strings.ToLower(strings.TrimSpace(text))
	if text == "" {
		return nil
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	h.load()
	if _, ok := h.imported[profile]; !ok && profile != "" && h.support != "" {
		var got []Visit
		if raw, err := os.ReadFile(filepath.Join(h.support, "TowerProfileHistory", filepath.Base(profile)+".json")); err == nil {
			_ = json.Unmarshal(raw, &got)
		}
		h.imported[profile] = got
	}
	byURL := map[string]Visit{}
	for _, v := range slices.Concat(h.imported[profile], h.mine[company]) {
		if WebURL(v.URL) == nil || !strings.Contains(strings.ToLower(v.URL), text) && !strings.Contains(strings.ToLower(v.Title), text) {
			continue
		}
		old := byURL[v.URL]
		byURL[v.URL] = Visit{v.URL, cmp.Or(v.Title, old.Title), v.Count + old.Count, max(v.Last, old.Last)}
	}
	found := make([]Visit, 0, len(byURL))
	for _, v := range byURL {
		found = append(found, v)
	}
	slices.SortFunc(found, func(a, z Visit) int {
		return cmp.Or(cmp.Compare(z.Count, a.Count), cmp.Compare(z.Last, a.Last), cmp.Compare(a.URL, z.URL))
	})
	var out []Mark
	for _, v := range found[:min(len(found), 8)] {
		out = append(out, Mark{Title: v.Title, URL: v.URL})
	}
	return out
}

// UseHistory 定下联想用的历史存在哪、Chrome 导出的在哪。
func (b *Browser) UseHistory(path, support string) { b.history.path, b.history.support = path, support }

func (b *Browser) suggest(company, text string) {
	profile := b.Profiles.Profiles[cmp.Or(company, b.Profiles.Default)]
	b.stage.Suggest(text, b.history.find(company, profile, text))
}
