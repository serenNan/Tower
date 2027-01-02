package core

import (
	"testing"
	"time"
)

func TestLimiter(t *testing.T) {
	l := Limiter{Max: 3, Window: time.Minute}
	now := time.Unix(0, 0)
	if l.Hit(now) || l.Hit(now.Add(time.Second)) {
		t.Fatal("前两次还应允许重来")
	}
	if !l.Hit(now.Add(2 * time.Second)) {
		t.Fatal("一分钟内第三次应停下")
	}
	l.Reset()
	if l.Hit(now.Add(3 * time.Second)) {
		t.Fatal("清零后应重新计数")
	}
	if l.Hit(now.Add(2*time.Minute)) || l.Hit(now.Add(4*time.Minute)) {
		t.Fatal("隔得久的不该累计")
	}
}
