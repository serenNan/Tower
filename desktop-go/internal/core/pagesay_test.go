package core

import (
	"os"
	"path/filepath"
	"testing"
)

func TestPageSayTurn(t *testing.T) {
	for _, one := range []struct {
		op               string
		now, on, changed bool
	}{{"show", false, true, true}, {"show", true, true, false}, {"hide", true, false, true}, {"toggle", true, false, true}, {"query", true, true, false}, {"别的", false, false, false}} {
		if on, changed := (PageSay{Op: one.op}).Turn(one.now); on != one.on || changed != one.changed {
			t.Errorf("%s（原来 %v）: 得到 %v %v", one.op, one.now, on, changed)
		}
	}
}

func TestFolderSize(t *testing.T) {
	dir := t.TempDir()
	_ = os.MkdirAll(filepath.Join(dir, "里面"), 0o700)
	_ = os.WriteFile(filepath.Join(dir, "里面", "a"), make([]byte, 1500), 0o600)
	_ = os.Symlink("/usr", filepath.Join(dir, "链接"))
	if n := FolderSize(dir); n != 1500 || Size(n) != "2 KB" || Size(2_340_000) != "2.3 MB" {
		t.Errorf("得到 %d %s", n, Size(n))
	}
}
