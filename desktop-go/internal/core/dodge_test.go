package core

import (
	"testing"
	"time"
)

type dodgeDemo struct {
	d Dodge
	v DodgeView
}

func newDodge() *dodgeDemo {
	return &dodgeDemo{v: DodgeView{Now: time.Unix(1000, 0), Screen: Rect{0, 0, 1600, 900}, Home: Point{800, 450}, Ball: 44, Trusted: true, Pointer: Point{0, 0}}}
}

// run 每 80 毫秒看一眼，直到有动作或时间到。
func (x *dodgeDemo) run(long time.Duration) (DodgeMove, Point) {
	for end := x.v.Now.Add(long); x.v.Now.Before(end); {
		x.v.Now = x.v.Now.Add(80 * time.Millisecond)
		if move, to := x.d.Step(x.v); move != DodgeStay {
			return move, to
		}
	}
	return DodgeStay, Point{}
}

func TestDodgeLeavesAndComesBack(t *testing.T) {
	x := newDodge()
	button := Rect{780, 440, 60, 24}
	x.v.Control, x.v.Pointer = &button, Point{800, 480}
	x.run(80 * time.Millisecond)
	x.v.Now = x.v.Now.Add(time.Second)
	move, to := x.run(time.Second)
	if move != DodgeAway || around(to, 44).hits(button) || to.far(x.v.Pointer) < 46 || to.far(x.v.Home) > 240 {
		t.Fatalf("要就近让开按钮和鼠标: %v %v", move, to)
	}
	x.v.Control = nil
	if move, _ := x.run(2 * time.Second); move != DodgeStay {
		t.Error("鼠标还在原处，不能回来")
	}
	x.v.Pointer = to
	if move, _ := x.run(2 * time.Second); move != DodgeStay {
		t.Error("用户要点让开后的球，不能再跑")
	}
	x.v.Pointer = Point{100, 100}
	if move, home := x.run(2 * time.Second); move != DodgeHome || home != x.v.Home {
		t.Error("人走了要回原处")
	}
}

func TestDodgeStaysPut(t *testing.T) {
	button := Rect{780, 440, 60, 24}
	for why, set := range map[string]func(*dodgeDemo){
		"框开着":     func(x *dodgeDemo) { x.v.Busy = true },
		"刚拖过":     func(x *dodgeDemo) { x.d.Reset(x.v.Now) },
		"底下没东西":   func(x *dodgeDemo) { x.v.Control = nil },
		"鼠标离得远":   func(x *dodgeDemo) { x.v.Pointer = Point{800, 600} },
		"屏幕小没处可去": func(x *dodgeDemo) { x.v.Screen = Rect{770, 420, 60, 60} },
	} {
		x := newDodge()
		x.v.Control, x.v.Pointer = &button, Point{800, 470}
		set(x)
		if move, to := x.run(time.Second); move != DodgeStay {
			t.Errorf("%s，不该动: %v", why, to)
		}
	}
	x := newDodge()
	x.v.Control = &button
	for i := range 6 { // 一路划过去
		x.v.Now, x.v.Pointer = x.v.Now.Add(40*time.Millisecond), Point{700 + float64(i)*40, 450}
		if move, _ := x.d.Step(x.v); move != DodgeStay {
			t.Error("划过去的不让")
		}
	}
}

func TestDodgeTypingAndNoPermission(t *testing.T) {
	x := newDodge()
	x.v.Typing = &Rect{790, 445, 24, 22}
	if move, to := x.run(80 * time.Millisecond); move != DodgeAway || around(to, 44).hits(*x.v.Typing) {
		t.Errorf("压着光标要马上让: %v %v", move, to)
	}
	x = newDodge()
	x.v.Trusted, x.v.Pointer = false, Point{800, 450}
	if move, _ := x.run(time.Second); move != DodgeStay {
		t.Error("没权限时停在球上是要点球")
	}
	x.v.Pointer = Point{830, 450}
	if move, _ := x.run(time.Second); move != DodgeAway {
		t.Error("没权限时停在球边上就让一下")
	}
}
