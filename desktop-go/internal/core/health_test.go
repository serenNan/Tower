package core

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func versionHandler(body string, code int) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/mirror/version" {
			http.NotFound(w, r)
			return
		}
		w.WriteHeader(code)
		_, _ = w.Write([]byte(body))
	})
}

func TestProbeHealthResults(t *testing.T) {
	cases := []struct {
		name, body string
		code       int
		ready      bool
	}{
		{"正常", `{"version":"v-1"}`, 200, true},
		{"服务报错", `{"version":"v-1"}`, 500, false},
		{"别的程序占了端口", `<html>hi</html>`, 200, false},
		{"没有版本号", `{}`, 200, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			srv := httptest.NewServer(versionHandler(c.body, c.code))
			defer srv.Close()
			st := ProbeHealth(context.Background(), Config{ServerURL: srv.URL})
			if st.Ready != c.ready || (st.Error == "") != c.ready {
				t.Fatalf("结果不对: %+v", st)
			}
		})
	}
}

func TestProbeHealthTimesOut(t *testing.T) {
	stop := make(chan struct{})
	srv := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { <-stop }))
	defer srv.Close()
	defer close(stop)
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	start := time.Now()
	if st := ProbeHealth(ctx, Config{ServerURL: srv.URL}); st.Ready {
		t.Fatalf("卡住的服务不该算就绪: %+v", st)
	}
	if time.Since(start) > time.Second {
		t.Fatal("探测没有按时放弃")
	}
}

// 服务先不在、后来同一地址起来：同一份配置再探一次就该恢复。
func TestProbeHealthRecovers(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := l.Addr().String()
	_ = l.Close()
	cfg := Config{ServerURL: "http://" + addr}
	if st := ProbeHealth(context.Background(), cfg); st.Ready {
		t.Fatalf("还没起服务: %+v", st)
	}
	if l, err = net.Listen("tcp", addr); err != nil {
		t.Skip("端口被别人占了")
	}
	srv := &http.Server{Handler: versionHandler(`{"version":"v-2"}`, 200)}
	go func() { _ = srv.Serve(l) }()
	defer srv.Close()
	if st := ProbeHealth(context.Background(), cfg); !st.Ready || st.Version != "v-2" {
		t.Fatalf("服务回来后应就绪: %+v", st)
	}
}
