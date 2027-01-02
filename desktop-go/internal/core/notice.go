package core

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// Banner 是服务端叫本程序代弹的一条；Path 是点开去哪儿，Receipt 是弹成以后的回执。
type Banner struct{ ID, Title, Subtitle, Body, Path, Receipt string }

var (
	noticeID   = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)
	noticePane = regexp.MustCompile(`^[A-Za-z0-9:_-]{0,128}$`)
)

// ReadReminder 认服务端到点时递来的那段 JSON，不合规矩的不弹。
func ReadReminder(raw string, now time.Time) (Banner, error) {
	var in struct {
		ID, Text, Pane, Name string
		At, Created          float64
	}
	if err := json.Unmarshal([]byte(raw), &in); err != nil {
		return Banner{}, err
	}
	if !noticeID.MatchString(in.ID) || !noticePane.MatchString(in.Pane) || in.At <= 0 ||
		strings.TrimSpace(in.Text) == "" || len([]rune(in.Text)) > 2000 {
		return Banner{}, errors.New("提醒内容不完整")
	}
	r := Banner{ID: "tower-reminder-" + in.ID, Title: in.Text, Subtitle: in.Name, Path: "/todo", Receipt: "tower-reminder-posted:" + in.ID}
	if in.Pane != "" {
		r.Path = SessionPath(in.Pane)
	}
	r.Path += "?" + url.Values{"reminder": {in.ID}, "reminder_at": {strconv.FormatFloat(in.At, 'f', -1, 64)}}.Encode()
	if r.Subtitle == "" {
		r.Subtitle = "待办事项"
	}
	if in.Created > 0 {
		r.Subtitle += " · " + ago(now.Sub(time.Unix(int64(in.Created), 0)))
	}
	return r, nil
}

// SessionNoticeID：主程序开着时用同一个名字弹，看过了才撤得掉。
func SessionNoticeID(pane string) string { return "tower-lite-" + pane }

// ReadSessionNotice 认服务端递来的会话通知。
func ReadSessionNotice(raw string) (Banner, error) {
	var in struct{ Pane, Title, Body string }
	if err := json.Unmarshal([]byte(raw), &in); err != nil {
		return Banner{}, err
	}
	if in.Pane == "" || !noticePane.MatchString(in.Pane) || strings.TrimSpace(in.Title) == "" || strings.TrimSpace(in.Body) == "" {
		return Banner{}, errors.New("通知内容不完整")
	}
	return Banner{ID: SessionNoticeID(in.Pane), Title: in.Title, Body: in.Body, Path: SessionPath(in.Pane), Receipt: "tower-session-posted:" + in.Pane}, nil
}

func ago(d time.Duration) string {
	switch {
	case d < time.Minute:
		return "刚刚设的"
	case d < time.Hour:
		return fmt.Sprintf("%d 分钟前设的", int(d.Minutes()))
	case d < 24*time.Hour:
		return fmt.Sprintf("%d 小时前设的", int(d.Hours()))
	}
	return fmt.Sprintf("%d 天前设的", int(d.Hours()/24))
}
