package core

import "math"

// Rect 用屏幕坐标，原点在左下，和 Mac 的窗口一致。
type Rect struct{ X, Y, W, H float64 }

// Place 记小窗放在哪块屏幕的几成处（离左、离上，0 到 1）：换了分辨率也大致在原位。
type Place struct {
	X      float64 `json:"x"`
	Y      float64 `json:"y"`
	Screen string  `json:"screen"`
}

const (
	ballPageW, ballPageH = 920, 640 // 小球那张网页固定这么大，窗口只露出球那一块
	ballUsual, ballMost  = 44, 96
	ballShade            = 40 // 展开的框外面留给影子的
)

// BallSpot 是小球这会儿的位置：球心，和网页该摆在屏幕哪里。
type BallSpot struct {
	X, Y float64
	Page Rect
	ball float64
}

// 球说话时会胀大、上浮，外面还有光晕，四周要留够才不会被切掉
func ballPad(ball float64) float64   { return math.Max(8, math.Ceil((ball-ballUsual)*0.42)+8) }
func ballReach(ball float64) float64 { return math.Ceil(ball*0.61 + ballPad(ball)) }

func clamp(v, low, high float64) float64 { return math.Min(math.Max(v, low), high) }

// SpotBall 把球心收进这块屏幕，网页围着球摆、不出屏幕。
func SpotBall(x, y float64, screen Rect, ball float64) BallSpot {
	sideX, sideY := ball/2+17, ball/2+ballPad(ball) // 和网页自己拦的一致，两边才对得上
	s := BallSpot{ball: ball,
		X: math.Round(clamp(x, screen.X+sideX, screen.X+screen.W-sideX)),
		Y: math.Round(clamp(y, screen.Y+sideY, screen.Y+screen.H-sideY))}
	w, h := math.Min(ballPageW, screen.W), math.Min(ballPageH, screen.H)
	s.Page = Rect{math.Round(clamp(s.X-w/2, screen.X, screen.X+screen.W-w)), math.Round(clamp(s.Y-h/2, screen.Y, screen.Y+screen.H-h)), w, h}
	return s
}

// Ball 是算这个位置时球有多大。
func (s BallSpot) Ball() float64 { return s.ball }

// InPage 告诉网页球心在它里面的几成处。
func (s BallSpot) InPage() (x, y float64) {
	return (s.X - s.Page.X) / s.Page.W, (s.Page.Y + s.Page.H - s.Y) / s.Page.H
}

// Window 是窗口该露出多大：只有球，或球加上展开的框。box 是框在网页里的左、上、宽、高。
// menu：右键菜单开着时球随时会被调大，先按最大的留，免得一跳一跳。
func (s BallSpot) Window(box *Rect, menu bool) Rect {
	ball := s.ball
	if menu {
		ball = math.Max(ball, ballMost)
	}
	p := s.Page
	side := math.Min(ballReach(ball)*2, math.Min(p.W, p.H))
	left, low := clamp(s.X-side/2, p.X, p.X+p.W-side), clamp(s.Y-side/2, p.Y, p.Y+p.H-side)
	right, high := left+side, low+side
	if box != nil {
		bx, by := p.X+box.X, p.Y+p.H-box.Y-box.H
		left, low = math.Min(left, math.Max(bx-ballShade, p.X)), math.Min(low, math.Max(by-ballShade, p.Y))
		right, high = math.Max(right, math.Min(bx+box.W+ballShade, p.X+p.W)), math.Max(high, math.Min(by+box.H+ballShade, p.Y+p.H))
	}
	left, low = math.Floor(left), math.Floor(low)
	return Rect{left, low, math.Ceil(right) - left, math.Ceil(high) - low}
}

// Hit：屏幕上这一点是不是碰着球或展开的框；别处是透明的，点击该落到下面的软件上。box 同 Window。
func (s BallSpot) Hit(x, y float64, box *Rect) bool {
	if math.Hypot(x-s.X, y-s.Y) <= s.ball/2+2 {
		return true
	}
	px, py := x-s.Page.X, s.Page.Y+s.Page.H-y
	return box != nil && px >= box.X && px <= box.X+box.W && py >= box.Y && py <= box.Y+box.H
}
