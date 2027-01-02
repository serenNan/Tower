package webpatch

/*
#include <stdlib.h>
void towerPageRun(int which, const char *script);
void towerPageHint(int which, const char *id, const char *file);
int towerAskFolder(int which, const char *folder, const char *app);
void towerNote(const char *text);
char *towerBundleValue(const char *key);
*/
import "C"

import (
	"encoding/json"
	"unsafe"
)

// RunPage 在主窗口（MainPage）或会话浮窗（FloatPage）里跑一段脚本。
func RunPage(which int, script string) {
	text := C.CString(script)
	defer C.free(unsafe.Pointer(text))
	C.towerPageRun(C.int(which), text)
}

// PickDropped 弹系统选文件框，停在拖进来的那个文件上。id 要先查过格式，它会写进脚本。
func PickDropped(which int, id, file string) {
	a, b := C.CString(id), C.CString(file)
	defer C.free(unsafe.Pointer(a))
	defer C.free(unsafe.Pointer(b))
	C.towerPageHint(C.int(which), a, b)
}

// AskFolder 请用户选一次 folder 那个文件夹，等到点完才返回；app 是它属于哪个 App。选过以后系统一直让读。
func AskFolder(which int, folder, app string) bool {
	a, b := C.CString(folder), C.CString(app)
	defer C.free(unsafe.Pointer(a))
	defer C.free(unsafe.Pointer(b))
	return C.towerAskFolder(C.int(which), a, b) != 0
}

// Note 往系统日志里记一行，装好以后也查得到；别写文件名、路径和聊天内容。
func Note(text string) {
	line := C.CString(text)
	defer C.free(unsafe.Pointer(line))
	C.towerNote(line)
}

// BundleValue 读程序包里写的一项，如 CFBundleShortVersionString。
func BundleValue(key string) string {
	name := C.CString(key)
	defer C.free(unsafe.Pointer(name))
	value := C.towerBundleValue(name)
	defer C.free(unsafe.Pointer(value))
	return C.GoString(value)
}

//export towerPageAsked
func towerPageAsked(name *C.char, which C.int, page, raw *C.char) {
	kind, at, text, from := C.GoString(name), int(which), C.GoString(raw), C.GoString(page)
	if kind == "tower" {
		go hooks.Said(text)
		return
	}
	go hooks.DropAsked(at, from, text)
}

//export towerFilesDropped
func towerFilesDropped(page, raw *C.char) {
	var files []string
	if json.Unmarshal([]byte(C.GoString(raw)), &files) == nil {
		hooks.Dropped(C.GoString(page), files)
	}
}
