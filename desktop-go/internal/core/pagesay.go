package core

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
)

// PageSay 是网页设置里那几块发来的话：看状态，或拨开关。
type PageSay struct {
	Type string `json:"type"` // menuBar、appInfo、settings，或附加功能自己的
	Op   string `json:"op"`   // show、hide、toggle、reset、query
}

func ParsePageSay(raw string) (say PageSay, err error) {
	if err = json.Unmarshal([]byte(raw), &say); err != nil {
		err = fmt.Errorf("网页设置发来的话看不懂: %w", err)
	}
	return say, err
}

// Turn 算开关拨完该是开还是关；change 为假是只看看。
func (s PageSay) Turn(now bool) (on, change bool) {
	switch s.Op {
	case "show":
		return true, !now
	case "hide":
		return false, now
	case "toggle":
		return !now, true
	}
	return now, false
}

// FolderSize 数一个目录有多大；读不了的跳过，不跟着链接走。
func FolderSize(dir string) (total int64) {
	_ = filepath.WalkDir(dir, func(_ string, one os.DirEntry, err error) error {
		if err == nil && one.Type().IsRegular() {
			if info, err := one.Info(); err == nil {
				total += info.Size()
			}
		}
		return nil
	})
	return total
}

// Size 把字节数写成给人看的。
func Size(n int64) string {
	switch {
	case n >= 1e9:
		return fmt.Sprintf("%.1f GB", float64(n)/1e9)
	case n >= 1e6:
		return fmt.Sprintf("%.1f MB", float64(n)/1e6)
	}
	return fmt.Sprintf("%d KB", (n+999)/1000)
}
