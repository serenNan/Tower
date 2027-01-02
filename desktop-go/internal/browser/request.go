package browser

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
)

// Request 是一次动作，字段与原 Mac App 的协议相同。
type Request struct {
	Pane    string   `json:"pane"`
	SID     string   `json:"sid"`
	Action  string   `json:"action"`
	Ref     string   `json:"ref"`
	Text    string   `json:"text"`
	NextRef string   `json:"next_ref"`
	URL     string   `json:"url"`
	X       *float64 `json:"x"`
	Y       *float64 `json:"y"`
	Files   []string `json:"files"`
}

type Reply map[string]any

func refuse(format string, args ...any) Reply {
	return Reply{"ok": false, "error": fmt.Sprintf(format, args...)}
}

// Key 只有知道窗口和会话号的才算得出来。
func Key(pane, sid string) string {
	sum := sha256.Sum256([]byte(pane + "\x00" + sid))
	return hex.EncodeToString(sum[:12])
}
