package core

import "time"

// Limiter 数一段时间内出了几次错，用来打断「失败、重来、再失败」的死循环。
type Limiter struct {
	Max    int
	Window time.Duration
	times  []time.Time
}

// Hit 记一次出错；返回 true 表示已经太频繁，别再自动重来。
func (l *Limiter) Hit(now time.Time) bool {
	kept := l.times[:0]
	for _, t := range l.times {
		if now.Sub(t) < l.Window {
			kept = append(kept, t)
		}
	}
	l.times = append(kept, now)
	return len(l.times) >= l.Max
}

// Reset 清零，用户手动重试时调用。
func (l *Limiter) Reset() { l.times = nil }
