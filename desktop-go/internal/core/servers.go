package core

import (
	"context"
	"fmt"
	"net/url"
	"slices"
	"strings"
	"time"
)

// CleanServers 整理用户填的几个地址：去空行、去重复，写错的那个报出来。
func CleanServers(raw []string) (list []string, err error) {
	for _, one := range raw {
		if strings.TrimSpace(one) == "" {
			continue
		}
		server, err := ParseServerURL(one)
		if err != nil {
			return nil, fmt.Errorf("「%s」%w", strings.TrimSpace(one), err)
		}
		if !slices.Contains(list, server) {
			list = append(list, server)
		}
	}
	if len(list) == 0 {
		return nil, fmt.Errorf("至少留一个服务地址")
	}
	return list, nil
}

// PickServer 找一个能用的：先看本机，再把其余的一起试，谁先通用谁；都不通返回空串。
func PickServer(ctx context.Context, cfg Config, servers []string) string {
	var here, away []string
	for _, one := range servers {
		if isLocal(one) {
			here = append(here, one)
		} else {
			away = append(away, one)
		}
	}
	if found := firstUp(ctx, cfg, here); found != "" {
		return found
	}
	return firstUp(ctx, cfg, away)
}

func firstUp(ctx context.Context, cfg Config, servers []string) string {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	up := make(chan string, len(servers))
	for _, one := range servers {
		cfg := cfg // 各试各的，不能共用一份地址
		cfg.ServerURL = one
		go func() {
			if ProbeHealth(ctx, cfg).Ready {
				up <- one
			} else {
				up <- ""
			}
		}()
	}
	for range servers {
		if one := <-up; one != "" {
			return one
		}
	}
	return ""
}

func isLocal(server string) bool {
	u, err := url.Parse(server)
	return err == nil && slices.Contains([]string{"127.0.0.1", "localhost", "::1"}, u.Hostname())
}

// IsPublic 说的是要带令牌的地址：只有加密的才带，免得令牌被中途看到。
func IsPublic(server string) bool { return strings.HasPrefix(server, "https://") }

// 外面的地址绕路远，多等一会儿
func patience(server string) time.Duration {
	switch {
	case IsPublic(server):
		return 10 * time.Second
	case isLocal(server):
		return 1500 * time.Millisecond
	}
	return 4 * time.Second
}
