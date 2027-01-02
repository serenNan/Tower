package core

// PlaceIn 把屏幕上的一点记成几成处。
func PlaceIn(screen Rect, name string, x, y float64) Place {
	return Place{X: (x - screen.X) / screen.W, Y: (screen.Y + screen.H - y) / screen.H, Screen: name}
}

// On 换回这块屏幕上的坐标。
func (p Place) On(screen Rect) (x, y float64) {
	return screen.X + screen.W*p.X, screen.Y + screen.H*(1-p.Y)
}
