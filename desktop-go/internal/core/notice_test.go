package core

import (
	"testing"
	"time"
)

func TestReadReminder(t *testing.T) {
	now := time.Unix(10_000, 0)
	for raw, want := range map[string]Banner{
		`{"id":"a1","text":"回客户","pane":"w1:p1","name":"演示","at":9999.5,"created":2800}`: {"tower-reminder-a1", "回客户", "演示 · 2 小时前设的", "", "/s/w1%3Ap1?reminder=a1&reminder_at=9999.5", "tower-reminder-posted:a1"},
		`{"id":"a2","text":"喝水","at":9999,"pane":null}`:                                  {"tower-reminder-a2", "喝水", "待办事项", "", "/todo?reminder=a2&reminder_at=9999", "tower-reminder-posted:a2"},
	} {
		if got, err := ReadReminder(raw, now); err != nil || got != want {
			t.Errorf("%s\n得到 %+v %v", raw, got, err)
		}
	}
	for _, raw := range []string{``, `{}`, `{"id":"a/b","text":"x","at":1}`, `{"id":"a","text":" ","at":1}`, `{"id":"a","text":"x"}`, `{"id":"a","text":"x","at":1,"pane":"../x"}`} {
		if got, err := ReadReminder(raw, now); err == nil {
			t.Errorf("%s 不该收: %+v", raw, got)
		}
	}
}

func TestReadSessionNotice(t *testing.T) {
	want := Banner{"tower-lite-w1:p1", "演示", "", "做完了", "/s/w1%3Ap1", "tower-session-posted:w1:p1"}
	if got, err := ReadSessionNotice(`{"pane":"w1:p1","title":"演示","body":"做完了"}`); err != nil || got != want {
		t.Errorf("得到 %+v %v", got, err)
	}
	for _, raw := range []string{``, `{"title":"a","body":"b"}`, `{"pane":"a/b","title":"a","body":"b"}`, `{"pane":"a","title":" ","body":"b"}`} {
		if got, err := ReadSessionNotice(raw); err == nil {
			t.Errorf("%s 不该收: %+v", raw, got)
		}
	}
}
