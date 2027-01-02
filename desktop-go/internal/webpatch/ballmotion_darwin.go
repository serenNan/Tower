package webpatch

/*
#cgo LDFLAGS: -framework CoreAudio -framework ApplicationServices
#include <stdlib.h>
#include <stdbool.h>
#include "screen_darwin.h"
void towerSetMusic(bool on);
void towerSetDodge(bool on);
*/
import "C"

import (
	"time"

	"tower-lite/internal/core"
)

// 小球跟着音乐动、自己让开：判断在 core，这里只在界面线程里转一手。

var rhythm core.Rhythm

// SetBallMusic 开关「跟着音乐动」。
func SetBallMusic(on bool) { C.towerSetMusic(C.bool(on)) }

// SetBallDodge 开关「挡住东西时自己让开」。
func SetBallDodge(on bool) { C.towerSetDodge(C.bool(on)) }

//export towerIsMusicApp
func towerIsMusicApp(id *C.char) C.bool { return C.bool(core.IsMusicApp(C.GoString(id))) }

//export towerAppOf
func towerAppOf(path *C.char) *C.char { return C.CString(core.AppOf(C.GoString(path))) }

// towerRhythmFeed 返回小球该动多大；没必要告诉网页时是 -1。
//
//export towerRhythmFeed
func towerRhythmFeed(volume, seconds C.double) C.double {
	level, say := rhythm.Feed(float64(volume), time.Duration(float64(seconds)*float64(time.Second)))
	if !say {
		return -1
	}
	return C.double(level)
}

//export towerRhythmReset
func towerRhythmReset() { rhythm = core.Rhythm{} }

func ballHome() core.Point {
	if ball.dodge.Away() {
		return ball.home
	}
	return core.Point{X: ball.spot.X, Y: ball.spot.Y}
}

//export towerDodgeNear
func towerDodgeNear(x, y C.double) C.bool {
	return C.bool(ball.spot != nil && ball.dodge.Near(core.Point{X: float64(x), Y: float64(y)}, ballHome(), ball.shape.Ball))
}

func rectOf(r C.TowerRect) *core.Rect {
	if r.w <= 0 {
		return nil
	}
	return &core.Rect{X: float64(r.x), Y: float64(r.y), W: float64(r.w), H: float64(r.h)}
}

//export towerDodgeStep
func towerDodgeStep(seen C.TowerDodgeSeen) {
	if ball.spot == nil {
		return
	}
	home := ballHome()
	screen, _ := screenAt(home.X, home.Y)
	move, to := ball.dodge.Step(core.DodgeView{Now: time.Now(), Pointer: core.Point{X: float64(seen.x), Y: float64(seen.y)}, Screen: screen, Home: home,
		Ball: ball.shape.Ball, Busy: bool(seen.busy), Trusted: bool(seen.trusted), Typing: rectOf(seen.typing), Control: rectOf(seen.control), Chrome: rectOf(seen.chrome)})
	if move == core.DodgeStay {
		return
	}
	ball.home = home
	slideBall(to)
}

// towerDodgeHome：关掉避让时，让开着的回原处。
//
//export towerDodgeHome
func towerDodgeHome() {
	if ball.spot == nil || !ball.dodge.Away() {
		return
	}
	home := ball.home
	ball.dodge.Reset(time.Now())
	slideBall(home)
}

func slideBall(to core.Point) {
	screen, _ := screenAt(to.X, to.Y)
	at := core.SpotBall(to.X, to.Y, screen, ball.shape.Ball)
	ball.spot = &at
	layBall(true)
}
