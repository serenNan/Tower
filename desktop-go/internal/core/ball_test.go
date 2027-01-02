package core

import (
	"math"
	"testing"
)

var desk = Rect{0, 0, 1600, 970}

func inside(r, room Rect) bool {
	return r.X >= room.X && r.Y >= room.Y && r.X+r.W <= room.X+room.W && r.Y+r.H <= room.Y+room.H
}

// 拖到哪儿，球、网页、窗口都不出屏幕；网页报的几成处换算回来还是同一个点。
func TestBallStaysOnScreen(t *testing.T) {
	for _, screen := range []Rect{desk, {-1600, 200, 1280, 770}, {0, 0, 800, 500}} {
		for _, ball := range []float64{ballUsual, ballMost} {
			for _, at := range [][2]float64{{-9999, -9999}, {9999, 9999}, {screen.X + 300, screen.Y + 300}, {screen.X, screen.Y + screen.H}} {
				s := SpotBall(at[0], at[1], screen, ball)
				box := &Rect{X: 0, Y: 0, W: 400, H: 300}
				for _, r := range []Rect{s.Page, s.Window(nil, false), s.Window(nil, true), s.Window(box, false)} {
					if !inside(r, screen) {
						t.Errorf("出屏幕了 %v 球%v 在%v: %v", screen, ball, at, r)
					}
				}
				x, y := s.InPage()
				if bx, by := s.Page.X+x*s.Page.W, s.Page.Y+s.Page.H-y*s.Page.H; math.Abs(bx-s.X) > .01 || math.Abs(by-s.Y) > .01 {
					t.Errorf("网页里的位置对不上: %v %v / %v", bx, by, s)
				}
			}
		}
	}
}

func TestBallWindowHoldsBox(t *testing.T) {
	s := SpotBall(800, 500, desk, ballUsual)
	small := s.Window(nil, false)
	if small.W != small.H || small.W > 90 {
		t.Errorf("没展开时只该露出球: %v", small)
	}
	if s.Window(nil, true).W <= small.W {
		t.Error("菜单开着要按最大的球留地方")
	}
	box := Rect{X: 460, Y: 340, W: 300, H: 200} // 网页坐标，从上往下数
	got := s.Window(&box, false)
	shown := Rect{s.Page.X + 460, s.Page.Y + s.Page.H - 540, 300, 200}
	if !inside(shown, got) || !inside(small, got) {
		t.Errorf("框和球都要露全: %v 不含 %v", got, shown)
	}
}

func TestPlaceRoundTrip(t *testing.T) {
	screen := Rect{-1600, 200, 1280, 770}
	x, y := PlaceIn(screen, "演示屏", -900, 500).On(screen)
	if math.Abs(x+900) > .01 || math.Abs(y-500) > .01 {
		t.Error(x, y)
	}
}

func TestParseBallSay(t *testing.T) {
	say, err := ParseBallSay(`{"op":"box","ball":44,"typing":true,"menu":false,"box":[1,2,300,200]}`)
	if err != nil || say.Shape.Ball != 44 || !say.Shape.Typing || say.Shape.Menu || *say.Shape.Box != (Rect{1, 2, 300, 200}) {
		t.Errorf("%+v %v", say, err)
	}
	if say, err = ParseBallSay(`{"op":"open","path":"/voice?x=1"}`); err != nil || say.Path != "/voice?x=1" {
		t.Errorf("%+v %v", say, err)
	}
	for _, bad := range []string{`x`, `{}`, `{"op":"quit"}`, `{"op":"ready"}`, `{"op":"ready","ball":9999}`, `{"op":"open","path":"//evil.example"}`,
		`{"op":"open","path":"https://evil.example"}`, `{"op":"open","path":"/a/../b"}`, `{"op":"open","path":"/\\evil"}`,
		`{"op":"box","ball":44,"box":[1,2]}`, `{"op":"box","ball":44,"box":[1,2,0,5]}`, `{"op":"box","ball":44,"box":[1,99999,3,5]}`} {
		if say, err := ParseBallSay(bad); err == nil {
			t.Errorf("不该收: %s -> %+v", bad, say)
		}
	}
}

func TestSessionPane(t *testing.T) {
	for path, want := range map[string]string{"/s/w1%3Ap1": "w1%3Ap1", "/s/w1:p1": "w1:p1", "/s": "", "/s/": "", "/todo": "", "/s/a/b": ""} {
		if got := SessionPane(path); got != want {
			t.Errorf("%s -> %q", path, got)
		}
	}
}

// 小窗四周透明的地方不拦点击，球和框照接。
func TestBallHitsOnlyWhatShows(t *testing.T) {
	s := SpotBall(800, 500, desk, 66)
	w := s.Window(nil, false)
	for _, at := range [][2]float64{{800, 500}, {834, 500}, {800, 466}} {
		if !s.Hit(at[0], at[1], nil) {
			t.Error("球上要接得住", at)
		}
	}
	for _, at := range [][2]float64{{w.X + 1, w.Y + 1}, {w.X + w.W - 1, 500}, {800, w.Y + w.H - 1}, {827, 527}} {
		if s.Hit(at[0], at[1], nil) {
			t.Error("球外是透明的", at, w)
		}
	}
	box := &Rect{X: 460, Y: 340, W: 300, H: 200}
	left, top := s.Page.X+460, s.Page.Y+s.Page.H-340
	if !s.Hit(left+150, top-100, box) || !s.Hit(left, top, box) || s.Hit(left-5, top-100, box) || s.Hit(left+150, top-205, box) {
		t.Error("框里接、框外的影子不接")
	}
}
