package core

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	watchTimeout = 6 * time.Second
	maxTrayItems = 12
	maxLabel     = 36
)

// Notice 是服务端通知收件箱里的一条；同一个会话只留最新一条，看过就没了。
type Notice struct {
	ID    string `json:"id"`
	Pane  string `json:"pane"`
	Name  string `json:"name"`
	Body  string `json:"body"`
	Quiet bool   `json:"quiet"` // 以前弹过，只是放回列表
}

// Waitlist 是「等你处理」清单和在跑的会话数。
type Waitlist struct {
	Items []struct {
		Pane    string `json:"pane"`
		Target  string `json:"target"` // 点开要去的会话，空的就用 Pane
		Title   string `json:"title"`
		Age     string `json:"age"`
		Urgency string `json:"urgency"`
		Hub     string `json:"hub"` // work、personal；没写的算工作
	} `json:"items"`
	Running int `json:"running"`
}

// Hub 是一类：Hubs 是清单能按哪几类看，头一个是全部。
type Hub struct{ Key, Name string }

var Hubs = []Hub{{"", "全部"}, {"work", "工作"}, {"personal", "个人"}}

const TrayHubs = "#hub:" // 点了清单顶上的哪一类，后面跟着类别

// Only 只留这一类；空的是全部。
func (w Waitlist) Only(hub string) Waitlist {
	if hub == "" {
		return w
	}
	kept := Waitlist{Running: w.Running}
	for _, item := range w.Items {
		if item.Hub == hub || item.Hub == "" && hub == "work" {
			kept.Items = append(kept.Items, item)
		}
	}
	return kept
}

func FetchNotices(ctx context.Context, cfg Config) ([]Notice, error) {
	var body struct {
		Items []Notice `json:"items"`
	}
	err := getJSON(ctx, cfg, "/notify-inbox", &body)
	return body.Items, err
}

func FetchWaitlist(ctx context.Context, cfg Config) (Waitlist, error) {
	var w Waitlist
	err := getJSON(ctx, cfg, "/waitlist/m", &w)
	return w, err
}

// Get 取服务上的一份 JSON，不解开。
func Get(ctx context.Context, cfg Config, path string) ([]byte, error) {
	var raw json.RawMessage
	err := getJSON(ctx, cfg, path, &raw)
	return raw, err
}

func getJSON(ctx context.Context, cfg Config, path string, into any) error {
	ctx, cancel := context.WithTimeout(ctx, watchTimeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, cfg.ServerURL+path, nil)
	if err != nil {
		return err
	}
	cfg.authorize(req)
	resp, err := probeClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("服务返回了 %d", resp.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(resp.Body, 4<<20)).Decode(into)
}

// NoticeTracker 比对两次收件箱：哪些是新来的，哪些已经在别处看过。
type NoticeTracker struct {
	seen map[string]string // 会话 → 最近一条通知的编号；nil 表示还没看过第一眼
}

// Update 第一次只记下现有的，不把打开之前的旧通知再弹一遍。
func (t *NoticeTracker) Update(now []Notice) (fresh []Notice, gone []string) {
	first, before := t.seen == nil, t.seen
	t.seen = make(map[string]string, len(now))
	for _, n := range now {
		if n.Pane == "" || n.ID == "" {
			continue
		}
		t.seen[n.Pane] = n.ID
		if !first && !n.Quiet && before[n.Pane] != n.ID {
			fresh = append(fresh, n)
		}
	}
	for pane := range before {
		if _, ok := t.seen[pane]; !ok {
			gone = append(gone, pane)
		}
	}
	return fresh, gone
}

// Forget 用在没弹成的那条：下一轮当新的再弹。
func (t *NoticeTracker) Forget(pane string) { delete(t.seen, pane) }

// SessionPath 是某个会话的页面路径，写法和网页里的链接一致，才能在列表里找到它。
func SessionPath(pane string) string {
	return "/s/" + strings.ReplaceAll(url.QueryEscape(pane), "+", "%20")
}

// TrayRow 是菜单栏图标点开后的一行：Path 为空的是标题，点不了；Label 也为空的是分隔线。
type TrayRow struct {
	Label string    `json:"label"`
	Path  string    `json:"path"`
	Rows  []TrayRow `json:"rows,omitempty"` // 展开的下一级
	On    bool      `json:"on,omitempty"`   // 前面打勾
}

// TrayRows 按急、普通、稍后排，最多列 12 条，其余去会话列表看。hub 是只看哪一类。
func TrayRows(w Waitlist, online bool, hub string) []TrayRow {
	if !online {
		return []TrayRow{{Label: "连不上 Tower 服务"}}
	}
	rows := []TrayRow{{Label: fmt.Sprintf("在跑 %d · 等你 %d", w.Running, len(w.Items))}}
	if len(w.Items) > 0 {
		pick := TrayRow{}
		for _, one := range Hubs {
			if one.Key == hub {
				pick.Label = "只看：" + one.Name
			}
			pick.Rows = append(pick.Rows, TrayRow{Label: fmt.Sprintf("%s %d", one.Name, len(w.Only(one.Key).Items)), Path: TrayHubs + one.Key, On: one.Key == hub})
		}
		rows = append(rows, pick)
	}
	w = w.Only(hub)
	listed := 0
	for _, group := range []struct{ key, name string }{{"urgent", "急"}, {"normal", "普通"}, {"later", "稍后"}} {
		titled := false
		for _, item := range w.Items {
			key := item.Urgency
			if key != "urgent" && key != "later" {
				key = "normal"
			}
			if key != group.key || listed == maxTrayItems {
				continue
			}
			if !titled {
				rows, titled = append(rows, TrayRow{}, TrayRow{Label: group.name}), true
			}
			pane := item.Target
			if pane == "" {
				pane = item.Pane
			}
			label := oneLine(item.Title, maxLabel)
			if item.Age != "" {
				label += " · " + item.Age
			}
			rows = append(rows, TrayRow{Label: label, Path: SessionPath(pane)})
			listed++
		}
	}
	if more := len(w.Items) - listed; more > 0 {
		rows = append(rows, TrayRow{Label: fmt.Sprintf("还有 %d 条…", more), Path: startPath})
	}
	return rows
}

func oneLine(s string, limit int) string {
	r := []rune(strings.Join(strings.Fields(s), " "))
	if len(r) > limit {
		return string(r[:limit]) + "…"
	}
	return string(r)
}
