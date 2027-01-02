package core

import (
	"encoding/json"
	"errors"
	"math"
	"strings"
)

// BallShape 是小球网页这会儿的样子。
type BallShape struct {
	Ball   float64 // 球有多大
	Box    *Rect   // 展开的框在网页里的左、上、宽、高，没展开为空
	Typing bool    // 有字等着改，小窗要收键盘
	Menu   bool    // 右键菜单开着
}

// BallSay 是小球网页发来的一句话。Op：ready、box、open、reset、hide。
type BallSay struct {
	Op    string
	Path  string
	Shape BallShape
}

var errBallSay = errors.New("小球网页发来的话看不懂")

// ParseBallSay 只认固定的几样，数字和路径不合规矩的一概不要。
func ParseBallSay(raw string) (BallSay, error) {
	var in struct {
		Op, Path     string
		Ball         float64
		Box          []float64
		Typing, Menu bool
	}
	if json.Unmarshal([]byte(raw), &in) != nil {
		return BallSay{}, errBallSay
	}
	say := BallSay{Op: in.Op}
	switch in.Op {
	case "reset", "hide":
		return say, nil
	case "open":
		if len(in.Path) > 300 || !strings.HasPrefix(in.Path, "/") || strings.HasPrefix(in.Path, "//") || strings.Contains(in.Path, `\`) || strings.Contains(in.Path, "..") {
			return BallSay{}, errBallSay
		}
		say.Path = in.Path
		return say, nil
	case "ready", "box":
		if in.Ball < 16 || in.Ball > 160 {
			return BallSay{}, errBallSay
		}
		say.Shape = BallShape{Ball: in.Ball, Typing: in.Typing, Menu: in.Menu}
		if in.Box == nil {
			return say, nil
		}
		if len(in.Box) != 4 || in.Box[2] <= 0 || in.Box[3] <= 0 {
			return BallSay{}, errBallSay
		}
		for _, v := range in.Box {
			if math.Abs(v) >= 5000 {
				return BallSay{}, errBallSay
			}
		}
		say.Shape.Box = &Rect{in.Box[0], in.Box[1], in.Box[2], in.Box[3]}
		return say, nil
	}
	return BallSay{}, errBallSay
}

// SessionPane 从页面地址里取出正看着的会话；不是会话页返回空串。
func SessionPane(path string) string {
	pane, ok := strings.CutPrefix(path, "/s/")
	if !ok || pane == "" || strings.Contains(pane, "/") {
		return ""
	}
	return pane
}
