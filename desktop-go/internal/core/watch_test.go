package core

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
)

func TestNoticeTracker(t *testing.T) {
	var tr NoticeTracker
	if fresh, _ := tr.Update([]Notice{{ID: "1", Pane: "a"}}); fresh != nil {
		t.Fatalf("打开之前的旧通知不该弹: %v", fresh)
	}
	fresh, gone := tr.Update([]Notice{{ID: "2", Pane: "a"}, {ID: "3", Pane: "b"}, {ID: "", Pane: "c"}})
	if len(fresh) != 2 || fresh[0].ID != "2" || fresh[1].ID != "3" || gone != nil {
		t.Fatalf("同会话换了新的、别的会话来了新的都要弹: %v %v", fresh, gone)
	}
	fresh, gone = tr.Update([]Notice{{ID: "3", Pane: "b"}})
	if fresh != nil || !reflect.DeepEqual(gone, []string{"a"}) {
		t.Fatalf("看过的要撤掉，没变的不再弹: %v %v", fresh, gone)
	}
	if fresh, _ = tr.Update([]Notice{{ID: "4", Pane: "a"}, {ID: "3", Pane: "b"}}); len(fresh) != 1 || fresh[0].ID != "4" {
		t.Fatalf("撤掉后再来还要弹: %v", fresh)
	}
	if fresh, _ = tr.Update([]Notice{{ID: "5", Pane: "a", Quiet: true}, {ID: "3", Pane: "b"}}); fresh != nil {
		t.Fatalf("服务端说只是放回列表的不弹: %v", fresh)
	}
	tr.Forget("b")
	if fresh, _ = tr.Update([]Notice{{ID: "5", Pane: "a", Quiet: true}, {ID: "3", Pane: "b"}}); len(fresh) != 1 || fresh[0].ID != "3" {
		t.Fatalf("没弹成的下一轮再弹: %v", fresh)
	}
}

func waitlist(t *testing.T, items string) (w Waitlist) {
	t.Helper()
	if err := json.Unmarshal([]byte(`{"running":3,"items":[`+items+`]}`), &w); err != nil {
		t.Fatal(err)
	}
	return w
}

func TestTrayRows(t *testing.T) {
	w := waitlist(t, `{"pane":"w1:p1","title":"#1  甲\n乙","age":"5 分钟","urgency":"later"},
		{"pane":"w1:p2","target":"w1:p9","title":"#2 丙","urgency":"urgent"},{"pane":"w1:p3","title":"#3 丁","urgency":"没见过的"}`)
	hubs := TrayRow{Label: "只看：全部", Rows: []TrayRow{{Label: "全部 3", Path: "#hub:", On: true}, {Label: "工作 3", Path: "#hub:work"}, {Label: "个人 0", Path: "#hub:personal"}}}
	want := []TrayRow{{Label: "在跑 3 · 等你 3"}, hubs,
		{}, {Label: "急"}, {Label: "#2 丙", Path: "/s/w1%3Ap9"},
		{}, {Label: "普通"}, {Label: "#3 丁", Path: "/s/w1%3Ap3"},
		{}, {Label: "稍后"}, {Label: "#1 甲 乙 · 5 分钟", Path: "/s/w1%3Ap1"}}
	if got := TrayRows(w, true, ""); !reflect.DeepEqual(got, want) {
		t.Errorf("得到 %v", got)
	}
	if got := TrayRows(w, false, ""); len(got) != 1 || got[0].Path != "" {
		t.Errorf("断线时只留一行说明: %v", got)
	}
}

func TestTrayRowsOneHub(t *testing.T) {
	w := waitlist(t, `{"pane":"a","title":"甲","hub":"work"},{"pane":"b","title":"乙","hub":"personal"},{"pane":"c","title":"丙"}`)
	got := TrayRows(w, true, "personal")
	if last := got[len(got)-1]; len(got) != 5 || last.Label != "乙" || got[1].Label != "只看：个人" || got[1].Rows[1].Label != "工作 2" {
		t.Errorf("得到 %v", got)
	}
}

func TestTrayRowsKeepsListShort(t *testing.T) {
	var items []string
	for i := range 20 {
		items = append(items, fmt.Sprintf(`{"pane":"p%d","title":"%s"}`, i, strings.Repeat("长", 50)))
	}
	got := TrayRows(waitlist(t, strings.Join(items, ",")), true, "")
	if last := got[len(got)-1]; last.Label != "还有 8 条…" || last.Path != "/s" {
		t.Errorf("最后一行 %v", last)
	}
	if n := len([]rune(got[4].Label)); n != maxLabel+1 {
		t.Errorf("标题没截短: %d", n)
	}
}

func TestFetchWatch(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/notify-inbox":
			fmt.Fprint(w, `{"items":[{"id":"1","pane":"w1:p1","name":"#1 演示","kind":"done","body":"做完了","ts":1.5}],"unread":1}`)
		case "/waitlist/m":
			fmt.Fprint(w, `{"waitlist":"","wlidle":false,"items":[{"id":"1","pane":"w1:p1","title":"演示"}],"counts":{"all":1},"running":2}`)
		}
	}))
	defer srv.Close()
	cfg := Config{ServerURL: srv.URL}
	notices, err := FetchNotices(context.Background(), cfg)
	if err != nil || !reflect.DeepEqual(notices, []Notice{{ID: "1", Pane: "w1:p1", Name: "#1 演示", Body: "做完了"}}) {
		t.Errorf("%v %v", notices, err)
	}
	if w, err := FetchWaitlist(context.Background(), cfg); err != nil || w.Running != 2 || len(w.Items) != 1 {
		t.Errorf("%v %v", w, err)
	}
	cfg.ServerURL += "/没有"
	srv.Config.Handler = http.NotFoundHandler()
	if _, err := FetchNotices(context.Background(), cfg); err == nil {
		t.Error("通知插件关着时该报错，不能当成「都看过了」")
	}
}
