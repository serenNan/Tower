package core

import "testing"

func TestLinkPath(t *testing.T) {
	for raw, want := range map[string]string{
		"towermirror://open?path=/s/w1%253Ap1":        "/s/w1%3Ap1",
		"towermirror://open?path=/todo%3Fview%3Ddone": "/todo?view=done",
		"TOWERMIRROR://open?path=/s":                  "/s",
		"towermirror://open?path=//example.com":       "",
		"towermirror://open?path=/s/../open":          "",
		"towermirror://open?path=/settings":           "",
		"towermirror://open?path=/s/%252e%252E/x":     "",
		"towermirror://open?path=/s/.%09./x":          "",
		"towermirror://open?path=/s/%0a/x":            "",
		"towermirror://other?path=/s":                 "",
		"https://open?path=/s":                        "",
		"towermirror://open":                          "",
	} {
		if got := LinkPath(raw); got != want {
			t.Errorf("%s: 得到 %q，应是 %q", raw, got, want)
		}
	}
}
