package webpatch

/*
#cgo CFLAGS: -x objective-c -fobjc-arc
#cgo LDFLAGS: -framework Cocoa -framework WebKit -framework UserNotifications -framework QuartzCore
#include <stdlib.h>
#include <stdbool.h>
const char *towerInstall(const char *titlebar);
const char *towerTestOn(unsigned int display);
bool towerFocused(void);
int towerPostNotice(const char *name, const char *title, const char *subtitle, const char *body, const char *path);
int towerOpenPIDs(int *out, int most);
void towerShowTray(bool show, int count, bool online, bool waiting, const char *json);
*/
import "C"

import (
	_ "embed"
	"encoding/json"
	"errors"
	"unsafe"

	"tower-lite/internal/core"
)

var (
	hooks   Hooks
	testing bool
)

//go:embed titlebar.js
var titlebarJS string

// Install 必须在 wails.Run 之前调用：网页组件在挂上代理的那一刻就记住它会哪些方法。
func Install(h Hooks) error {
	hooks = h
	if msg := C.towerInstall(C.CString(titlebarJS)); msg != nil {
		return errors.New(C.GoString(msg))
	}
	return nil
}

// TestOn 供自动测试用：窗口只放到这块虚拟屏上，不抢到最前面，不进程序坞，外链只记日志。屏不在或就是主屏时报错，调用方要直接退出。
func TestOn(display uint32) error {
	if msg := C.towerTestOn(C.uint(display)); msg != nil {
		return errors.New(C.GoString(msg))
	}
	testing = true
	return nil
}

// Testing 为真时别弹系统询问、别发通知。
func Testing() bool { return testing }

// Focused 说的是用户是不是正看着本窗口。
func Focused() bool { return bool(C.towerFocused()) }

// PostNotice 弹一条就完事，不用先 Install；返回 0 才算弹了。
func PostNotice(n core.Banner) int {
	return int(C.towerPostNotice(C.CString(n.ID), C.CString(n.Title), C.CString(n.Subtitle), C.CString(n.Body), C.CString(n.Path)))
}

// OpenPIDs 是开着窗口的本程序的进程号，主窗口和附加功能另起的窗口都在里面，也可能有自己。
func OpenPIDs() (pids []int) {
	var found [16]C.int
	for _, pid := range found[:C.towerOpenPIDs(&found[0], C.int(len(found)))] {
		pids = append(pids, int(pid))
	}
	return pids
}

// ShowTray 更新菜单栏图标；show 为假就拿掉。
func ShowTray(show bool, running int, online, waiting bool, rows []core.TrayRow) {
	raw, _ := json.Marshal(rows) // 全是字符串，不会失败
	text := C.CString(string(raw))
	defer C.free(unsafe.Pointer(text))
	C.towerShowTray(C.bool(show), C.int(running), C.bool(online), C.bool(waiting), text)
}

//export towerNoticeClick
func towerNoticeClick(path *C.char) { hooks.TrayPick(C.GoString(path)) }

// 回调在界面线程里，处理时还要回头找界面，得另起一个
//
//export towerTrayPick
func towerTrayPick(pick *C.char) { go hooks.TrayPick(C.GoString(pick)) }

//export towerDecide
func towerDecide(url *C.char, mainFrame, newWindow C.bool) C.int {
	if hooks.Decide == nil {
		return C.int(core.NavBlock)
	}
	return C.int(hooks.Decide(C.GoString(url), bool(mainFrame), bool(newWindow)))
}

//export towerDownloadPath
func towerDownloadPath(name *C.char) *C.char { return C.CString(hooks.DownloadPath(C.GoString(name))) }

//export towerLoadFailed
func towerLoadFailed(url, reason *C.char) { hooks.LoadFailed(C.GoString(url), C.GoString(reason)) }

//export towerCrashed
func towerCrashed() C.bool { return C.bool(hooks.Crashed()) }
