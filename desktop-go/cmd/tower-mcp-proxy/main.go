// tower-mcp-proxy：极轻 stdio ↔ Unix socket 转发壳（零第三方依赖，常驻 ~2 MB）。
// 按需拉起共享后台服务 tower_app.mcp_daemon，断线自动重连并补发 notifications/tools/list_changed，
// 拉起失败时直接 exec 回退到单进程 tower_app.tower_mcp。
package main

import (
	"bufio"
	"encoding/json"
	"flag"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
)

const listChangedNotice = "{\"jsonrpc\":\"2.0\",\"method\":\"notifications/tools/list_changed\"}\n"

type options struct {
	repo    string
	python  string
	sock    string
	session string
	hasSess bool
	db      string
}

type helloFrame struct {
	Hello     int     `json:"_tower_hello"`
	PaneID    *string `json:"pane_id"`
	ParentPID int     `json:"parent_pid"`
	ClaudeSID string  `json:"claude_sid"`
	Session   *string `json:"session"`
	DB        *string `json:"db"`
}

type helloReply struct {
	OK  int    `json:"_tower_ok"`
	Err string `json:"_tower_err"`
}

func cleanPane(v string) *string {
	s := strings.TrimSpace(v)
	if s == "" || strings.Contains(s, "${") {
		return nil
	}
	return &s
}

func strPtr(v string, set bool) *string {
	if !set {
		return nil
	}
	return &v
}

func defaultRepo() string {
	exe, err := os.Executable()
	if err != nil {
		return "."
	}
	if real, err := filepath.EvalSymlinks(exe); err == nil {
		exe = real
	}
	// bin/tower-mcp-proxy -> repo root
	return filepath.Dir(filepath.Dir(exe))
}

func parseOptions(args []string) options {
	fs := flag.NewFlagSet("tower-mcp-proxy", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	repo := fs.String("repo", defaultRepo(), "Tower repo root")
	py := fs.String("python", "", "Python executable")
	sock := fs.String("sock", os.Getenv("TOWER_MCP_SOCK"), "Unix socket path")
	sess := fs.String("session", "", "Explicit session id")
	db := fs.String("db", os.Getenv("TOWER_AGENT_MESSAGES_DB"), "Messages DB path")
	_ = fs.Parse(args)

	hasSess := false
	fs.Visit(func(f *flag.Flag) {
		if f.Name == "session" {
			hasSess = true
		}
	})
	if !hasSess {
		if v, ok := os.LookupEnv("TOWER_AGENT_SESSION"); ok {
			*sess = v
			hasSess = true
		}
	}
	if *sock == "" {
		*sock = filepath.Join(*repo, ".local", "tower-mcp.sock")
	}
	if *py == "" {
		if p, err := exec.LookPath("python3"); err == nil {
			*py = p
		} else {
			*py = "/usr/bin/python3"
		}
	}
	return options{
		repo:    *repo,
		python:  *py,
		sock:    *sock,
		session: *sess,
		hasSess: hasSess,
		db:      *db,
	}
}

func fallbackDirect(opts options) {
	pyCode := "import sys; sys.path.insert(0, " + quotePy(opts.repo) + "); from tower_app.tower_mcp import main; raise SystemExit(main())"
	argv := []string{opts.python, "-c", pyCode}
	if opts.hasSess {
		argv = append(argv, "--session", opts.session)
	}
	if opts.db != "" {
		argv = append(argv, "--db", opts.db)
	}
	env := append(os.Environ(), "TOWER_MCP_DIRECT=1")
	_ = syscall.Exec(opts.python, argv, env)
	os.Exit(1)
}

func quotePy(s string) string {
	b, _ := json.Marshal(s)
	return string(b)
}

var sessionEnvKeys = map[string]bool{
	"HERDR_PANE_ID":           true,
	"HERDR_TERMINAL_ID":       true,
	"HC_TERMINAL_ID":          true,
	"CLAUDE_CODE_SESSION_ID":  true,
	"TOWER_AGENT_SESSION":     true,
	"TOWER_AGENT_MESSAGES_DB": true,
}

func cleanDaemonEnv(env []string) []string {
	out := make([]string, 0, len(env))
	for _, kv := range env {
		key, _, _ := strings.Cut(kv, "=")
		if !sessionEnvKeys[key] {
			out = append(out, kv)
		}
	}
	return out
}

func spawnDaemon(opts options) {
	pyCode := "import sys; sys.path.insert(0, " + quotePy(opts.repo) + "); from tower_app.mcp_daemon import main; raise SystemExit(main())"
	cmd := exec.Command(opts.python, "-c", pyCode, "--sock", opts.sock)
	cmd.Env = cleanDaemonEnv(os.Environ())
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	devNull, err := os.OpenFile(os.DevNull, os.O_RDWR, 0)
	if err == nil {
		cmd.Stdin = devNull
		cmd.Stdout = devNull
		cmd.Stderr = devNull
	}
	_ = cmd.Start()
	if devNull != nil {
		_ = devNull.Close()
	}
}

func connectOnce(sockPath string, hello []byte) (net.Conn, *bufio.Reader, error) {
	conn, err := net.DialTimeout("unix", sockPath, 3*time.Second)
	if err != nil {
		return nil, nil, err
	}
	_ = conn.SetDeadline(time.Now().Add(5 * time.Second))
	if _, err := conn.Write(hello); err != nil {
		_ = conn.Close()
		return nil, nil, err
	}
	rd := bufio.NewReaderSize(conn, 64*1024)
	line, err := rd.ReadBytes('\n')
	if err != nil {
		_ = conn.Close()
		return nil, nil, err
	}
	var reply helloReply
	if err := json.Unmarshal(line, &reply); err != nil || reply.OK != 1 {
		_ = conn.Close()
		if err != nil {
			return nil, nil, err
		}
		return nil, nil, io.ErrUnexpectedEOF
	}
	_ = conn.SetDeadline(time.Time{})
	return conn, rd, nil
}

func connectOrStart(opts options, hello []byte, timeout time.Duration) (net.Conn, *bufio.Reader) {
	deadline := time.Now().Add(timeout)
	spawned := false
	for {
		conn, rd, err := connectOnce(opts.sock, hello)
		if err == nil {
			return conn, rd
		}
		if !spawned {
			spawnDaemon(opts)
			spawned = true
		}
		if time.Now().After(deadline) {
			return nil, nil
		}
		time.Sleep(50 * time.Millisecond)
	}
}

func main() {
	opts := parseOptions(os.Args[1:])
	if os.Getenv("TOWER_MCP_DIRECT") == "1" || os.Getenv("TOWER_MCP_SELFTEST") != "" {
		fallbackDirect(opts)
	}

	frame := helloFrame{
		Hello:     1,
		PaneID:    cleanPane(os.Getenv("HERDR_PANE_ID")),
		ParentPID: os.Getppid(),
		ClaudeSID: os.Getenv("CLAUDE_CODE_SESSION_ID"),
		Session:   strPtr(opts.session, opts.hasSess),
		DB:        strPtr(opts.db, opts.db != ""),
	}
	helloBytes, _ := json.Marshal(frame)
	helloBytes = append(helloBytes, '\n')

	conn, rd := connectOrStart(opts, helloBytes, 5*time.Second)
	if conn == nil {
		fallbackDirect(opts)
	}

	var outMu sync.Mutex
	var connMu sync.Mutex
	var initialized bool
	var stopped bool
	curConn := conn
	curRd := rd

	writeStdout := func(b []byte) bool {
		outMu.Lock()
		defer outMu.Unlock()
		_, err := os.Stdout.Write(b)
		return err == nil
	}

	reconnect := func(old net.Conn) (net.Conn, *bufio.Reader) {
		connMu.Lock()
		defer connMu.Unlock()
		if stopped {
			return nil, nil
		}
		if curConn != old && curConn != nil {
			return curConn, curRd
		}
		if old != nil {
			_ = old.Close()
		}
		nc, nrd := connectOrStart(opts, helloBytes, 5*time.Second)
		if nc == nil {
			stopped = true
			return nil, nil
		}
		curConn = nc
		curRd = nrd
		if initialized {
			writeStdout([]byte(listChangedNotice))
		}
		return nc, nrd
	}

	done := make(chan struct{})
	go func() {
		defer close(done)
		myConn := conn
		myRd := rd
		for {
			line, err := myRd.ReadBytes('\n')
			if len(line) > 0 {
				if !writeStdout(line) {
					return
				}
			}
			if err != nil {
				connMu.Lock()
				isStopped := stopped
				connMu.Unlock()
				if isStopped {
					return
				}
				nc, nrd := reconnect(myConn)
				if nc == nil {
					return
				}
				myConn = nc
				if nrd != nil {
					myRd = nrd
				} else {
					myRd = bufio.NewReaderSize(nc, 64*1024)
				}
			}
		}
	}()

	in := bufio.NewReaderSize(os.Stdin, 64*1024)
	for {
		line, err := in.ReadBytes('\n')
		if len(line) > 0 {
			if strings.Contains(string(line), "\"initialize\"") {
				connMu.Lock()
				initialized = true
				connMu.Unlock()
			}
			for attempt := 0; attempt < 2; attempt++ {
				connMu.Lock()
				c := curConn
				connMu.Unlock()
				if c == nil {
					break
				}
				if _, werr := c.Write(line); werr == nil {
					break
				}
				if attempt == 1 {
					break
				}
				nc, _ := reconnect(c)
				if nc == nil {
					break
				}
			}
		}
		if err != nil {
			break
		}
	}

	connMu.Lock()
	stopped = true
	if curConn != nil {
		_ = curConn.Close()
	}
	connMu.Unlock()
	<-done
}
