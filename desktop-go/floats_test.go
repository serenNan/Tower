package main

import (
	"testing"

	"tower-lite/internal/core"
)

func TestRemembersFloatPlaces(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	dir := t.TempDir()
	app := NewApp(dir)
	app.moved(&core.Place{X: .2, Y: .3, Screen: "演示屏"})
	s := core.LoadSettings(dir)
	if s.BallPlace == nil || s.BallPlace.X != .2 || s.BallPlace.Screen != "演示屏" {
		t.Errorf("%+v", s.BallPlace)
	}
	app.moved(nil)
	if s = core.LoadSettings(dir); s.BallPlace != nil {
		t.Errorf("放回原处要清掉: %+v", s)
	}
}
