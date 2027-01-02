package webpatch

/*
#include <stdlib.h>
#include <stdbool.h>
#include "screen_darwin.h"
void towerShowBall(bool on, const char *url);
void towerBallRefresh(void);
void towerBallReady(void);
void towerBallPlace(double x, double y, double w, double h, double px, double py, double pw, double ph,
                    double cx, double cy, double size, double inx, double iny, bool typing, bool menu, bool open, bool slide);
*/
import "C"

import (
	"log"
	"sync"
	"time"
	"unsafe"

	"tower-lite/internal/core"
)

// 小球的位置和样子。place 从设置来，其余只在界面线程里动。
var ball struct {
	mu    sync.Mutex
	place *core.Place
	shape core.BallShape
	spot  *core.BallSpot // 空的要按 place 重新放
	home  core.Point     // 让开之前在哪
	dodge core.Dodge
}

func screenOf(s C.TowerScreen) (core.Rect, string) {
	return core.Rect{X: float64(s.x), Y: float64(s.y), W: float64(s.w), H: float64(s.h)}, C.GoString(&s.name[0])
}

func screenNamed(place *core.Place) (core.Rect, string) {
	want := ""
	if place != nil {
		want = place.Screen
	}
	text := C.CString(want)
	defer C.free(unsafe.Pointer(text))
	return screenOf(C.towerScreenNamed(text))
}

func screenAt(x, y float64) (core.Rect, string) {
	return screenOf(C.towerScreenAt(C.double(x), C.double(y)))
}

// ShowBall 打开或收起悬浮小球；关掉就连网页一起放掉，不占内存。
func ShowBall(on bool, server string, place *core.Place) {
	ball.mu.Lock()
	ball.place = place
	ball.mu.Unlock()
	url := C.CString(server + "/voice/ball")
	defer C.free(unsafe.Pointer(url))
	C.towerShowBall(C.bool(on), url)
}

//export towerBallSaid
func towerBallSaid(raw *C.char) {
	say, err := core.ParseBallSay(C.GoString(raw))
	if err != nil {
		log.Print(err)
		return
	}
	switch say.Op {
	case "open":
		go hooks.TrayPick(say.Path)
	case "hide":
		go hooks.TrayPick(BallHide)
	case "reset":
		moveBall(nil)
	case "ready":
		C.towerBallReady()
		ball.shape = say.Shape
		layBall(false)
		C.towerBallRefresh()
	case "box":
		ball.shape = say.Shape
		layBall(false)
	}
}

// moveBall 记住新位置并重新摆；空的是放回原处。
func moveBall(place *core.Place) {
	ball.mu.Lock()
	ball.place = place
	ball.mu.Unlock()
	forgetBall()
	go hooks.Moved(place)
	layBall(false)
}

//export towerBallDropped
func towerBallDropped(dx, dy C.double) {
	if ball.spot == nil { // 拖到一半屏幕变了
		layBall(false)
		return
	}
	x, y := ball.spot.X+float64(dx), ball.spot.Y+float64(dy)
	screen, name := screenAt(x, y)
	at := core.SpotBall(x, y, screen, ball.shape.Ball)
	place := core.PlaceIn(screen, name, at.X, at.Y)
	moveBall(&place)
}

// relaid 是屏幕变了以后，附加功能的小窗要重新摆的那些。
var relaid []func()

//export towerScreensChanged
func towerScreensChanged() {
	forgetBall()
	layBall(false)
	for _, lay := range relaid {
		lay()
	}
}

// forgetBall：要重新放了，让开的事也不算数，歇一会儿再看。
func forgetBall() {
	ball.spot = nil
	ball.dodge.Reset(time.Now())
}

//export towerBallHit
func towerBallHit(x, y C.double) C.bool {
	return C.bool(ball.spot == nil || ball.spot.Hit(float64(x), float64(y), ball.shape.Box))
}

//export towerBallLay
func towerBallLay() { layBall(false) }

// layBall 按现在的位置和样子摆好；slide 是滑过去。
func layBall(slide bool) {
	if ball.shape.Ball == 0 { // 网页还没好
		return
	}
	if s := ball.spot; s == nil {
		ball.mu.Lock()
		place := ball.place
		ball.mu.Unlock()
		screen, _ := screenNamed(place)
		if place == nil {
			place = &core.Place{X: .5, Y: .035} // 没拖过：屏幕上方正中，框往下展开
		}
		x, y := place.On(screen)
		at := core.SpotBall(x, y, screen, ball.shape.Ball)
		ball.spot = &at
	} else if s.Ball() != ball.shape.Ball {
		screen, _ := screenAt(s.X, s.Y)
		at := core.SpotBall(s.X, s.Y, screen, ball.shape.Ball)
		ball.spot = &at
	}
	s, shape := ball.spot, ball.shape
	w, p := s.Window(shape.Box, shape.Menu), s.Page
	inx, iny := s.InPage()
	C.towerBallPlace(C.double(w.X), C.double(w.Y), C.double(w.W), C.double(w.H), C.double(p.X), C.double(p.Y), C.double(p.W), C.double(p.H),
		C.double(s.X), C.double(s.Y), C.double(shape.Ball), C.double(inx), C.double(iny), C.bool(shape.Typing), C.bool(shape.Menu),
		C.bool(shape.Typing || shape.Menu || shape.Box != nil), C.bool(slide))
}
