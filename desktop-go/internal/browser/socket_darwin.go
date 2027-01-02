package browser

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	mostAsk   = 16384
	mostReply = 262143 // 与命令行那头的上限一致，另有一个换行
)

// Folder 是通信口放的地方。
func Folder() (string, error) {
	home, err := os.UserHomeDir()
	return filepath.Join(home, ".tower-browser"), err
}

// Listen 开一个通信口，返回关掉它的办法。目录不是本人独占的就不开。
func Listen(folder, name string, handle func(Request) Reply) (func(), error) {
	if err := os.Mkdir(folder, 0o700); err != nil && !errors.Is(err, os.ErrExist) {
		return nil, err
	}
	info, err := os.Lstat(folder)
	if err != nil {
		return nil, err
	}
	if stat, ok := info.Sys().(*syscall.Stat_t); !ok || !info.IsDir() || info.Mode().Perm()&0o077 != 0 || int(stat.Uid) != os.Getuid() {
		return nil, errors.New("浏览器通信目录权限异常")
	}
	sweep(folder)
	path := filepath.Join(folder, fmt.Sprintf("%s.%d.%s", name, os.Getpid(), strconv.FormatInt(time.Now().UnixNano(), 36)))
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: path, Net: "unix"})
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(path, 0o600); err != nil {
		listener.Close()
		return nil, err
	}
	go func() {
		for {
			client, err := listener.AcceptUnix()
			if err != nil {
				return
			}
			go serve(client, handle)
		}
	}()
	return func() { listener.Close() }, nil
}

// sweep 清掉上次异常退出留下、没人接的口。
func sweep(folder string) {
	entries, _ := os.ReadDir(folder)
	for _, e := range entries {
		parts := strings.Split(e.Name(), ".")
		if len(parts) != 3 {
			continue
		}
		if pid, err := strconv.Atoi(parts[1]); err == nil && pid > 0 && syscall.Kill(pid, 0) == syscall.ESRCH {
			_ = os.Remove(filepath.Join(folder, e.Name()))
		}
	}
}

func serve(client *net.UnixConn, handle func(Request) Reply) {
	defer client.Close()
	if !mine(client) {
		return
	}
	_ = client.SetReadDeadline(time.Now().Add(time.Second))
	line, err := bufio.NewReader(io.LimitReader(client, mostAsk)).ReadBytes('\n')
	var request Request
	if err != nil || json.Unmarshal(line, &request) != nil {
		return
	}
	reply := handle(request)
	body, err := json.Marshal(reply)
	if err != nil {
		body, _ = json.Marshal(refuse("回复打包失败，请重新读取页面"))
	}
	if len(body) > mostReply {
		done := ""
		if request.Action == "fill_click" {
			done = "已填写并点击，但"
		}
		body, _ = json.Marshal(refuse("%s页面内容太多，用 snapshot 的 text 筛选", done))
	}
	_ = client.SetWriteDeadline(time.Now().Add(time.Second))
	_, _ = client.Write(append(body, '\n'))
}
