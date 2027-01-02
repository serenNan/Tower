package browser

import (
	"bufio"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func talk(t *testing.T, path, line string) string {
	t.Helper()
	c, err := net.Dial("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	fmt.Fprint(c, line)
	_ = c.SetReadDeadline(time.Now().Add(3 * time.Second))
	back, _ := bufio.NewReader(c).ReadString('\n')
	return back
}

// shortDir：通信口路径最长 104 字，系统给的临时目录太长。
func shortDir(t *testing.T) string {
	dir, err := os.MkdirTemp("/tmp", "tl")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	return dir
}

func TestSocket(t *testing.T) {
	folder := filepath.Join(shortDir(t), "b")
	if err := os.Mkdir(folder, 0o700); err != nil {
		t.Fatal(err)
	}
	dead := filepath.Join(folder, "door.999999.old")
	if err := os.WriteFile(dead, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	// 与 tower_plugins/browser/agent.py 的 key() 同一个算法
	if got := Key("w1:p1", "s1"); got != "c0b03fe263ac95ccec1c3c0f" {
		t.Error(got)
	}
	stop, err := Listen(folder, Key("w1:p1", "s1"), func(r Request) Reply {
		if r.Action == "fill_click" {
			return Reply{"ok": true, "text": strings.Repeat("字", 200000)}
		}
		return Reply{"ok": true, "pane": r.Pane, "x": *r.X}
	})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(dead); err == nil {
		t.Error("死掉的口没清")
	}
	found, _ := filepath.Glob(folder + "/" + Key("w1:p1", "s1") + ".*")
	if len(found) != 1 {
		t.Fatal(found)
	}
	if got := talk(t, found[0], `{"pane":"w1:p1","sid":"s1","action":"click","x":3}`+"\n"); got != `{"ok":true,"pane":"w1:p1","x":3}`+"\n" {
		t.Error(got)
	}
	var big Reply
	_ = json.Unmarshal([]byte(talk(t, found[0], `{"action":"fill_click"}`+"\n")), &big)
	if big["ok"] != false || !strings.HasPrefix(fmt.Sprint(big["error"]), "已填写并点击，但页面内容太多") {
		t.Error(big)
	}
	for _, bad := range []string{"不是 JSON\n", strings.Repeat("x", mostAsk+10) + "\n", `{"action":"click"}`} {
		if got := talk(t, found[0], bad); got != "" {
			t.Errorf("不该理会 %.20q: %s", bad, got)
		}
	}
	stop()
	if left, _ := filepath.Glob(folder + "/*"); len(left) != 0 {
		t.Error("关了要收走", left)
	}
	if err := os.Chmod(folder, 0o755); err != nil {
		t.Fatal(err)
	}
	if _, err := Listen(folder, "door", nil); err == nil {
		t.Error("别人看得到的目录不能用")
	}
}
