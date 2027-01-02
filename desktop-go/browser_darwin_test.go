package main

import "testing"

func TestPaneOf(t *testing.T) {
	for path, want := range map[string]string{"/s/w1%3Ap1": "w1:p1", "/s/w1:p1": "w1:p1", "/s": "", "/voice": ""} {
		if got := paneOf(path); got != want {
			t.Errorf("%s 得到 %q，应当是 %q", path, got, want)
		}
	}
}
