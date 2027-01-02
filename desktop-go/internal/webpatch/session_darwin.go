package webpatch

/*
#include <stdlib.h>
void towerShowSession(const char *url);
void towerCloseSession(void);
char *towerPagePath(void);
*/
import "C"

import "unsafe"

// PagePath 是主窗口这会儿那一页的路径，带着转义；拿不到是空串。
func PagePath() string {
	text := C.towerPagePath()
	defer C.free(unsafe.Pointer(text))
	return C.GoString(text)
}

// ShowSession 把一个会话放进浮窗；已经开着就换成这个。
func ShowSession(url string) {
	text := C.CString(url)
	defer C.free(unsafe.Pointer(text))
	C.towerShowSession(text)
}

// CloseSession 关掉会话浮窗；换了服务地址，里面还是旧地址的页面。
func CloseSession() { C.towerCloseSession() }
