package core

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestCleanServers(t *testing.T) {
	got, err := CleanServers([]string{" ", "Tower.test:8792/s", "http://tower.test:8792", "demo.ts.net", "demo.ts.net:8792"})
	if want := []string{"http://tower.test:8792", "https://demo.ts.net", "http://demo.ts.net:8792"}; err != nil || !reflect.DeepEqual(got, want) {
		t.Errorf("得到 %v %v", got, err)
	}
	if _, err := CleanServers([]string{"http://ok.test", "ftp://x"}); err == nil || !strings.Contains(err.Error(), "ftp://x") {
		t.Errorf("要说清是哪个写错了: %v", err)
	}
	if _, err := CleanServers([]string{""}); err == nil {
		t.Error("不能一个都不留")
	}
}

func TestPickServer(t *testing.T) {
	serve := func(wait time.Duration, ok bool) string {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			time.Sleep(wait)
			if ok {
				_, _ = io.WriteString(w, `{"version":"1"}`)
			}
		}))
		t.Cleanup(srv.Close)
		return srv.URL
	}
	// 127.0.0.1 算本机；另起的名字解析不了，只能靠本机这几个试先后
	slow, fast, bad := serve(300*time.Millisecond, true), serve(0, true), serve(0, false)
	ctx := context.Background()
	if got := PickServer(ctx, Config{}, []string{bad, slow, fast}); got != fast {
		t.Errorf("谁先通用谁: %s", got)
	}
	if got := PickServer(ctx, Config{}, []string{"http://没有.invalid", slow}); got != slow {
		t.Errorf("本机通就不等外面的: %s", got)
	}
	if got := PickServer(ctx, Config{}, []string{bad}); got != "" {
		t.Errorf("都不通: %s", got)
	}
}

// 令牌只给用户填的加密地址，别处一律不带。
func TestTokenOnlyGoesToHTTPS(t *testing.T) {
	seen := ""
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen = r.Header.Get("Authorization")
		_, _ = io.WriteString(w, `{"version":"1"}`)
	}))
	defer srv.Close()
	old := probeClient
	probeClient = srv.Client()
	defer func() { probeClient = old }()
	if st := ProbeHealth(context.Background(), Config{ServerURL: srv.URL, Token: "demo-token"}); !st.Ready || seen != "Bearer demo-token" {
		t.Errorf("加密地址要带: %q %+v", seen, st)
	}
	if err := getJSON(context.Background(), Config{ServerURL: srv.URL, Token: "demo-token"}, "/x", &struct{}{}); err != nil || seen != "Bearer demo-token" {
		t.Errorf("读清单也要带: %q %v", seen, err)
	}
	plain, _ := http.NewRequest(http.MethodGet, "http://tower.test/s", nil)
	Config{ServerURL: "http://tower.test", Token: "demo-token"}.authorize(plain)
	other, _ := http.NewRequest(http.MethodGet, "https://elsewhere.test/s", nil)
	Config{ServerURL: "https://tower.test", Token: "demo-token"}.authorize(other)
	if plain.Header.Get("Authorization")+other.Header.Get("Authorization") != "" {
		t.Error("不加密的、别家的都不能带")
	}
}
