package core

import (
	"math"
	"slices"
	"strings"
	"time"
)

// Rhythm 把音乐的音量变成小球该动多大（0 到 1）。提示音那种一下就没的不动，歌里短短的停顿不算停。
type Rhythm struct {
	playing     bool
	level, sent float64
	sound, hush time.Duration // 连着有声、连着没声多久了
	peak, last  float64
}

const (
	quietest   = 0.008
	soundLong  = 650 * time.Millisecond
	gapAllowed = 450 * time.Millisecond
	hushLong   = 1600 * time.Millisecond
	leastPeak  = 0.05
	worthSay   = 0.02
)

// Feed 喂一次音量和隔了多久；say 为真时才值得告诉网页。
func (r *Rhythm) Feed(volume float64, gap time.Duration) (level float64, say bool) {
	if math.IsNaN(volume) || math.IsInf(volume, 0) || volume < 0 {
		volume = 0
	}
	if r.peak == 0 {
		r.peak = 0.08
	}
	r.listen(volume >= quietest, min(max(gap, 5*time.Millisecond), 250*time.Millisecond))
	want := 0.0
	if r.playing && volume >= quietest {
		// 峰值涨得快落得慢，歌声音大小不同，起伏都合适
		if volume > r.peak {
			r.peak = r.peak*0.65 + volume*0.35
		} else {
			r.peak = max(leastPeak, r.peak*0.985+volume*0.015)
		}
		want = min(1, min(1, volume/r.peak)*0.78+min(0.35, max(0, volume-r.last)/r.peak*0.9)) // 后一半是鼓点
	}
	r.last = volume
	ease := 0.18
	if want > r.level {
		ease = 0.45
	}
	r.level += (want - r.level) * ease
	if r.level < 0.012 && want == 0 {
		r.level = 0
	}
	if r.level == 0 && r.sent != 0 || math.Abs(r.level-r.sent) >= worthSay {
		r.sent = r.level
		return r.level, true
	}
	return r.level, false
}

func (r *Rhythm) listen(heard bool, gap time.Duration) {
	if heard {
		r.hush = 0
		r.sound += gap
		r.playing = r.playing || r.sound >= soundLong
		return
	}
	r.hush += gap
	if !r.playing && r.hush > gapAllowed || r.hush >= hushLong {
		r.playing, r.sound = false, 0
	}
}

var musicApps = []string{
	"com.apple.music", "com.tencent.qqmusicmac", "com.netease.163music", "com.alger.music", "com.spotify.client", "com.luna.music",
	"com.bytedance.sodamusic", "com.kugou.mac", "com.kugou.kugoumusic", "cn.kuwo.kuwomusic", "com.kuwo.kuwomusic", "com.tidal.desktop",
	"com.qobuz.qobuz", "com.deezer.deezer-desktop", "com.coppertino.vox", "com.audirvana.audirvana-studio", "com.audirvana.audirvana-origin",
	"com.roon.roon", "org.foobar2000.mac", "com.yesplaymusic", "com.qier222.yesplaymusic", "com.lxmusic.desktop", "cn.toside.music.desktop",
	"com.musicfree.desktop", "fun.upup.musicfree", "com.github.th-ch.youtube-music",
}

// IsMusicApp：只听这些音乐软件，它们的附属进程也算；开会、看视频的一概不听。
func IsMusicApp(id string) bool {
	id = strings.ToLower(strings.TrimSpace(id))
	return slices.ContainsFunc(musicApps, func(one string) bool { return id == one || strings.HasPrefix(id, one+".") })
}

// AppOf 从程序路径里取最外层的 .app；不在 .app 里的是空串。
func AppOf(path string) string {
	parts := strings.Split(path, "/")
	for i, part := range parts {
		if strings.HasSuffix(strings.ToLower(part), ".app") {
			return strings.Join(parts[:i+1], "/")
		}
	}
	return ""
}
