package core

import (
	"testing"
	"time"
)

const beat = 45 * time.Millisecond

func play(r *Rhythm, volume float64, long time.Duration) (level float64, said int) {
	for at := time.Duration(0); at < long; at += beat {
		var say bool
		if level, say = r.Feed(volume, beat); say {
			said++
		}
	}
	return level, said
}

func TestRhythm(t *testing.T) {
	var r Rhythm
	if _, said := play(&r, 0.3, 400*time.Millisecond); said != 0 {
		t.Error("一声提示音不该动")
	}
	play(&r, 0, time.Second)
	if level, _ := play(&r, 0.3, 2*time.Second); level < 0.6 || level > 1 {
		t.Errorf("放歌时要动起来: %v", level)
	}
	if _, said := play(&r, 0.3, time.Second); said > 3 {
		t.Errorf("音量没变就别老说: %d 次", said)
	}
	play(&r, 0, 300*time.Millisecond)
	if !r.playing {
		t.Error("歌里短短一停不算停")
	}
	if level, _ := play(&r, 0, 2*time.Second); level != 0 || r.playing {
		t.Errorf("停了要静下来: %v", level)
	}
	quiet, _ := play(&Rhythm{}, 0.06, 4*time.Second)
	loud, _ := play(&Rhythm{}, 0.6, 4*time.Second)
	if quiet < 0.5 || loud < 0.5 {
		t.Errorf("声音开得小也要看得出在动: %v %v", quiet, loud)
	}
}

func TestMusicApps(t *testing.T) {
	for id, want := range map[string]bool{"com.apple.Music": true, "com.spotify.client.helper": true, "com.spotify.clientx": false, "us.zoom.xos": false, "com.google.Chrome": false, "": false} {
		if IsMusicApp(id) != want {
			t.Errorf("%q 应是 %v", id, want)
		}
	}
	for path, want := range map[string]string{
		"/Applications/甲.app/Contents/Frameworks/乙.app/Contents/MacOS/乙": "/Applications/甲.app",
		"/usr/bin/afplay": "",
	} {
		if got := AppOf(path); got != want {
			t.Errorf("%s: %q", path, got)
		}
	}
}
