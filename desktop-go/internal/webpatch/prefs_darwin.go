package webpatch

/*
#cgo LDFLAGS: -framework LocalAuthentication -framework Security
#include <stdlib.h>
#include <stdbool.h>
bool towerCanLock(void);
void towerLock(void);
char *towerTokenRead(void);
int towerTokenSave(const char *text);
void towerTokenCookie(const char *host, const char *token);
void towerTokenForget(void);
void towerCacheClear(void);
int towerNoticeState(void);
void towerNoticeSettings(void);
char *towerOldServers(void);
*/
import "C"

import (
	"fmt"
	"net/url"
	"strings"
	"time"
	"unsafe"
)

// CanLock：没设登录密码的电脑验不了，锁上就打不开了。
func CanLock() bool { return bool(C.towerCanLock()) }

// Lock 盖住主窗口并问指纹或密码；通过了叫 Hooks.Unlocked。
func Lock() { C.towerLock() }

// ReadToken 读公网令牌；没有就是空串。自动测试不碰真的钥匙串。
func ReadToken() string {
	if testing {
		return ""
	}
	return take(C.towerTokenRead())
}

func SaveToken(token string) error {
	if testing {
		return nil
	}
	text := C.CString(token)
	defer C.free(unsafe.Pointer(text))
	if code := C.towerTokenSave(text); code != 0 {
		return fmt.Errorf("令牌没存进钥匙串（%d）", int(code))
	}
	return nil
}

// TokenCookie 让网页自己发的请求也过得了公网那道门。
func TokenCookie(server, token string) {
	u, err := url.Parse(server)
	if err != nil {
		return
	}
	host, text := C.CString(u.Hostname()), C.CString(token)
	defer C.free(unsafe.Pointer(host))
	defer C.free(unsafe.Pointer(text))
	C.towerTokenCookie(host, text)
}

// ForgetToken 收回给过网页的小票。
func ForgetToken() { C.towerTokenForget() }

func ClearCache() { C.towerCacheClear() }

// NoticeState：ask 还没问过，off 不许，on 许了，空的是读不到。
func NoticeState() string {
	return map[C.int]string{0: "ask", 1: "off", 2: "on"}[C.towerNoticeState()]
}

func OpenNoticeSettings() { C.towerNoticeSettings() }

// OldServers 是原来那个 Tower 里填过的地址。
func OldServers() []string { return strings.Fields(take(C.towerOldServers())) }

func take(text *C.char) string {
	defer C.free(unsafe.Pointer(text))
	return C.GoString(text)
}

//export towerCameBack
func towerCameBack(seconds C.double) C.bool {
	return C.bool(hooks.CameBack(time.Duration(float64(seconds) * float64(time.Second))))
}

//export towerUnlocked
func towerUnlocked() { go hooks.Unlocked() }
