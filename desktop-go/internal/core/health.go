package core

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"
)

// 直连：本机和局域网的服务不该绕到系统代理上。
var probeClient = &http.Client{Transport: &http.Transport{Proxy: nil, DisableKeepAlives: true}}

// HealthStatus 是一次探测的结果，直接交给启动页显示。
type HealthStatus struct {
	Ready     bool   `json:"ready"`
	URL       string `json:"url"`
	Version   string `json:"version"`
	LatencyMs int64  `json:"latencyMs"`
	Error     string `json:"error,omitempty"`
	Stuck     bool   `json:"stuck"` // 自动重试没用，要用户手动重试或换地址
}

// ProbeHealth 探一次 Tower 服务；本机最多等 1.5 秒。
func ProbeHealth(ctx context.Context, cfg Config) HealthStatus {
	ctx, cancel := context.WithTimeout(ctx, patience(cfg.ServerURL))
	defer cancel()
	st := HealthStatus{URL: cfg.TargetURL()}
	start := time.Now()
	version, err := fetchVersion(ctx, cfg)
	st.LatencyMs = time.Since(start).Milliseconds()
	if err != nil {
		st.Error = err.Error()
		return st
	}
	st.Ready, st.Version = true, version
	return st
}

func fetchVersion(ctx context.Context, cfg Config) (string, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, cfg.ServerURL+"/mirror/version", nil)
	if err != nil {
		return "", fmt.Errorf("服务地址不对：%w", err)
	}
	cfg.authorize(req)
	resp, err := probeClient.Do(req)
	if err != nil {
		return "", fmt.Errorf("Tower 服务没有响应")
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("服务返回了 %d", resp.StatusCode)
	}
	var body struct {
		Version string `json:"version"`
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 4096)).Decode(&body) != nil || body.Version == "" {
		return "", fmt.Errorf("这个地址上不是 Tower 服务")
	}
	return body.Version, nil
}
