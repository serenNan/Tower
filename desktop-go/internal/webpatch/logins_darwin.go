package webpatch

/*
#cgo LDFLAGS: -lsqlite3
#include <stdlib.h>
#include <stdbool.h>
void towerLoginSend(const char *space, int ticket, const char *method, const char *json);
void towerLoginClose(const char *space);
void towerPanelConfirm(int ticket, const char *title, const char *body, const char *yes);
char *towerOldBrowser(void);
char *towerChromeKey(void);
char *towerChromeRows(const char *file, char **problem);
int towerFileRefused(const char *file);
void towerPrivacySettings(void);
*/
import "C"

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"unsafe"

	"tower-lite/internal/browser"
)

func (Web) Logins(ctx context.Context, space, method, args string) (string, error) {
	s, free := text(space)
	defer free()
	m, free2 := text(method)
	defer free2()
	a, free3 := text(args)
	defer free3()
	return ask(ctx, func(ticket C.int) { C.towerLoginSend(s, ticket, m, a) })
}

func (Web) CloseLogins(space string) {
	s, free := text(space)
	defer free()
	C.towerLoginClose(s)
}

func (Web) Confirm(title, body, yes string, done func(bool)) {
	web.mu.Lock()
	web.last++
	ticket := web.last
	web.asking[ticket] = func(_, _, what string) { done(what == "yes") }
	web.mu.Unlock()
	t, free := text(title)
	defer free()
	b, free2 := text(body)
	defer free2()
	y, free3 := text(yes)
	defer free3()
	C.towerPanelConfirm(C.int(ticket), t, b, y)
}

// OldBrowser 读原来那个 Tower 的浏览器设置；自动测试从环境变量给假的。
func OldBrowser() (old browser.Old) {
	if testing {
		_ = json.Unmarshal([]byte(os.Getenv("TOWER_LITE_TEST_OLD")), &old)
		return old
	}
	raw := C.towerOldBrowser()
	defer C.free(unsafe.Pointer(raw))
	_ = json.Unmarshal([]byte(C.GoString(raw)), &old)
	return old
}

// Chrome 是用户自己的 Chrome，Folder 是它存东西的地方。
type Chrome struct{ Folder string }

func (c Chrome) file(profile string) string { return filepath.Join(c.Folder, profile, "Cookies") }

func (c Chrome) Path(name string) string { return filepath.Join(c.Folder, name) }

func (c Chrome) Has(profile string) bool {
	_, err := os.Stat(c.file(profile))
	return err == nil
}

func (c Chrome) Refused(file string) bool {
	f, free := text(filepath.Join(c.Folder, file))
	defer free()
	return C.towerFileRefused(f) != 0
}

func (Chrome) OpenSettings() { C.towerPrivacySettings() }

func (Chrome) Key() []byte {
	if testing {
		return []byte(os.Getenv("TOWER_LITE_TEST_CHROME_KEY"))
	}
	raw := C.towerChromeKey()
	defer C.free(unsafe.Pointer(raw))
	return []byte(C.GoString(raw))
}

// Cookies 读的是临时副本：Chrome 开着也能读，它那份绝不改。
func (c Chrome) Cookies(profile string) ([]browser.ChromeCookie, error) {
	folder, err := os.MkdirTemp("", "tower-logins-") // 只有自己能读
	if err != nil {
		return nil, err
	}
	defer func() { _ = os.RemoveAll(folder) }()
	copied := filepath.Join(folder, "Cookies")
	for _, end := range []string{"", "-wal", "-journal"} {
		raw, err := os.ReadFile(c.file(profile) + end)
		if err == nil {
			err = os.WriteFile(copied+end, raw, 0o600)
		} else if end != "" && errors.Is(err, os.ErrNotExist) {
			err = nil
		}
		if err != nil {
			return nil, err
		}
	}
	f, free := text(copied)
	defer free()
	var problem *C.char
	raw := C.towerChromeRows(f, &problem)
	if raw == nil {
		defer C.free(unsafe.Pointer(problem))
		return nil, errors.New("Chrome 的登录库读不出来：" + C.GoString(problem))
	}
	defer C.free(unsafe.Pointer(raw))
	var rows []browser.ChromeCookie
	if json.Unmarshal([]byte(C.GoString(raw)), &rows) != nil {
		return nil, errors.New("Chrome 的登录库内容看不懂") // 原因里可能带着内容，不往外说
	}
	return rows, nil
}
