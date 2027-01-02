package webpatch

import (
	"errors"
	"log"
	"os"

	"golang.org/x/sys/windows"

	"tower-lite/internal/core"
)

// Install 在 Windows 上不用做事。
func Install(Hooks) error { return nil }

// TestOn 只有 Mac 支持。
func TestOn(uint32) error { return errors.New("只有 Mac 支持") }

func Testing() bool { return false }

// Focused 说的是用户是不是正看着本窗口。
func Focused() bool {
	var pid uint32
	_, err := windows.GetWindowThreadProcessId(windows.GetForegroundWindow(), &pid)
	return err == nil && pid == uint32(os.Getpid())
}

// PostNotice、OpenPIDs 只有 Mac 用得上。
func PostNotice(core.Banner) int { return 2 }
func OpenPIDs() []int            { return nil }

// ShowTray 在 Windows 上还没做。
func ShowTray(bool, int, bool, bool, []core.TrayRow) {}

// 小球、会话浮窗在 Windows 上也还没做，菜单里不出现。
func ShowBall(bool, string, *core.Place) {}

func SetBallMusic(bool) {}
func SetBallDodge(bool) {}

func ShowSession(string) {}

// 上锁、令牌、缓存、通知权限在 Windows 上还没做，设置页里不出现。
func CanLock() bool              { return false }
func Lock()                      {}
func ReadToken() string          { return "" }
func SaveToken(string) error     { return errors.New("只有 Mac 支持") }
func TokenCookie(string, string) {}
func ForgetToken()               {}
func ClearCache()                {}
func NoticeState() string        { return "" }
func OpenNoticeSettings()        {}
func OldServers() []string       { return nil }

func RunPage(int, string) {}

func PickDropped(int, string, string) {}

func AskFolder(int, string, string) bool { return false }

func Note(text string) { log.Print(text) }

func BundleValue(string) string { return "" }

func CloseSession() {}

func PagePath() string { return "" }
