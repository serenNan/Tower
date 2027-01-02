package core

import (
	"math"
	"slices"
	"time"
)

// Point 是屏幕上的一点。
type Point struct{ X, Y float64 }

func (p Point) far(q Point) float64 { return math.Hypot(p.X-q.X, p.Y-q.Y) }

// Dodge 决定小球什么时候让开、让到哪、什么时候回来。只算，不碰窗口。
type Dodge struct {
	away       *Point // 让到了哪；空的就在原处
	last       Point
	lastAt     time.Time
	speed      float64
	hoverSince time.Time
	clearSince time.Time
	calmUntil  time.Time
}

// DodgeView 是这会儿看到的：鼠标、屏幕、球该在的地方，和底下有什么。
type DodgeView struct {
	Now     time.Time
	Pointer Point
	Screen  Rect
	Home    Point
	Ball    float64
	Busy    bool  // 正拖着、框开着、正飞着，都不动
	Trusted bool  // 给了辅助功能权限，看得见底下的控件
	Typing  *Rect // 光标或正打字的小框
	Control *Rect // 球底下能点的东西
	Chrome  *Rect // 没权限时：最前面那个窗口的标题栏
}

// DodgeMove 是这一步该做什么。
type DodgeMove int

const (
	DodgeStay DodgeMove = iota
	DodgeAway
	DodgeHome
)

const (
	dodgeFast     = 460 // 鼠标划过去的，不理
	dodgeHover    = 140 * time.Millisecond
	dodgeBlind    = 220 * time.Millisecond
	dodgeReturn   = time.Second
	dodgeCalm     = 1500 * time.Millisecond
	dodgeBand     = 34 // 球外面多宽算靠近
	dodgeLeast    = 16
	dodgeTypeRoom = 14
	dodgeRoom     = 10
)

// Near：鼠标在附近才要一直看着。
func (d *Dodge) Near(pointer, home Point, ball float64) bool {
	reach := ball/2 + dodgeBand + 16
	return d.away != nil || pointer.far(home) <= reach
}

// Away：这会儿让开着。
func (d *Dodge) Away() bool { return d.away != nil }

// Reset 用在用户自己拖过、屏幕变了：回到没让开的样子，歇一会儿再说。
func (d *Dodge) Reset(now time.Time) {
	d.away, d.hoverSince, d.clearSince, d.calmUntil = nil, time.Time{}, time.Time{}, now.Add(dodgeCalm)
}

// Step 看一眼，说该怎么动；让开时 to 是新的球心。
func (d *Dodge) Step(v DodgeView) (move DodgeMove, to Point) {
	d.track(v.Pointer, v.Now)
	if v.Busy {
		d.hoverSince, d.clearSince = time.Time{}, time.Time{}
		return DodgeStay, to
	}
	at := v.Home
	if d.away != nil {
		at = *d.away
	}
	// 压着光标最要紧，不管在哪都马上让
	if v.Typing != nil && around(at, v.Ball).grow(dodgeTypeRoom).hits(*v.Typing) {
		d.hoverSince, d.clearSince = time.Time{}, time.Time{}
		return d.leave(v, []Rect{*v.Typing}, nil, at)
	}
	if d.away != nil {
		return d.back(v), v.Home
	}
	block, wait := v.block()
	if v.Now.Before(d.calmUntil) || d.speed > dodgeFast || block == nil {
		d.hoverSince = time.Time{}
		return DodgeStay, to
	}
	if d.hoverSince.IsZero() {
		d.hoverSince = v.Now
	}
	if v.Now.Sub(d.hoverSince) < wait {
		return DodgeStay, to
	}
	d.hoverSince = time.Time{}
	return d.leave(v, []Rect{*block}, &v.Pointer, at)
}

func (d *Dodge) leave(v DodgeView, avoid []Rect, pointer *Point, from Point) (DodgeMove, Point) {
	to, ok := emptySpot(v, avoid, pointer)
	if !ok || to.far(from) < dodgeLeast {
		return DodgeStay, to
	}
	d.away, d.clearSince = &to, time.Time{}
	return DodgeAway, to
}

// back：原处空了一会儿才回去；鼠标正指着让开后的球，不再跑。
func (d *Dodge) back(v DodgeView) DodgeMove {
	typing := v.Typing != nil && around(v.Home, v.Ball).grow(dodgeTypeRoom).hits(*v.Typing)
	if typing || v.Pointer.far(v.Home) <= v.Ball/2+44 || v.Pointer.far(*d.away) <= v.Ball/2+18 {
		d.clearSince = time.Time{}
		return DodgeStay
	}
	if d.clearSince.IsZero() {
		d.clearSince = v.Now
	}
	if v.Now.Sub(d.clearSince) < dodgeReturn {
		return DodgeStay
	}
	d.away, d.clearSince = nil, time.Time{}
	return DodgeHome
}

// block 是鼠标想点、却被球挡着的东西。
func (v DodgeView) block() (*Rect, time.Duration) {
	away := v.Pointer.far(v.Home)
	if away > v.Ball/2+dodgeBand {
		return nil, 0
	}
	near := around(v.Home, v.Ball).grow(dodgeRoom)
	for _, one := range []*Rect{v.Control, v.Chrome} {
		if one != nil && near.hits(*one) {
			return one, dodgeHover
		}
	}
	// 看不见底下有什么时，鼠标停在球边上才让；停在球上是要点球
	if !v.Trusted && away > v.Ball/2-2 {
		return &Rect{v.Pointer.X - 16, v.Pointer.Y - 16, 32, 32}, dodgeBlind
	}
	return nil, 0
}

func (d *Dodge) track(p Point, now time.Time) {
	gap := now.Sub(d.lastAt)
	if !d.lastAt.IsZero() && gap <= 4*time.Millisecond {
		return
	}
	if d.lastAt.IsZero() || gap > 350*time.Millisecond {
		d.speed = 0
	} else {
		d.speed = d.speed*0.45 + p.far(d.last)/gap.Seconds()*0.55
	}
	d.last, d.lastAt = p, now
}

func around(at Point, size float64) Rect { return Rect{at.X - size/2, at.Y - size/2, size, size} }

func (r Rect) grow(by float64) Rect { return Rect{r.X - by, r.Y - by, r.W + 2*by, r.H + 2*by} }

func (r Rect) hits(o Rect) bool {
	return r.X < o.X+o.W && o.X < r.X+r.W && r.Y < o.Y+o.H && o.Y < r.Y+r.H
}

// emptySpot 找离原处最近的空位：不出屏幕、不压着要避开的、不贴着鼠标；横着竖着让比斜着让好一点。
func emptySpot(v DodgeView, avoid []Rect, pointer *Point) (best Point, ok bool) {
	home, half, most := v.Home, v.Ball/2, math.Max(240, v.Ball*4.5)
	steps := []float64{v.Ball + 24, v.Ball*1.6 + 28, v.Ball*2.4 + 32, v.Ball*3.4 + 36}
	for i := range avoid {
		avoid[i] = avoid[i].grow(14)
		o := avoid[i]
		steps = append(steps, o.X+o.W-home.X+half+4, home.X-o.X+half+4, o.Y+o.H-home.Y+half+4, home.Y-o.Y+half+4)
	}
	slices.Sort(steps)
	least := math.Inf(1)
	for i, way := range []Point{{1, 0}, {-1, 0}, {0, -1}, {0, 1}, {.707, -.707}, {-.707, -.707}, {.707, .707}, {-.707, .707}} {
		for _, step := range steps {
			if step < dodgeLeast || step > most {
				continue
			}
			s := SpotBall(home.X+way.X*step, home.Y+way.Y*step, v.Screen, v.Ball)
			at := Point{s.X, s.Y}
			cost := at.far(home)
			if cost < dodgeLeast || cost > most || pointer != nil && at.far(*pointer) < half+24 ||
				slices.ContainsFunc(avoid, func(o Rect) bool { return o.hits(around(at, v.Ball)) }) {
				continue
			}
			if i > 3 {
				cost += 14
			}
			if cost < least {
				best, ok, least = at, true, cost
			}
		}
	}
	return best, ok
}
