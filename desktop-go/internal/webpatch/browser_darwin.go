package webpatch

/*
#cgo LDFLAGS: -framework Security -framework UniformTypeIdentifiers
#include <stdlib.h>
#include <stdbool.h>
void towerWebProfiles(const char *folder);
void towerWebOpen(int number, const char *name, const char *address);
void towerWebGo(int number, const char *step);
void towerWebClose(int number);
void towerWebOffer(int number, const char *json);
void towerWebRun(int number, int ticket, const char *script, const char *json);
bool towerWebSounding(void);
void towerWebShot(int number, int ticket, const char *path);
void towerWebDark(const char *script);
void towerWebMouse(int number, int ticket, double x, double y, bool press);
void towerPanelShow(const char *json);
void towerPanelMarks(const char *json);
void towerPanelSuggest(const char *typed, const char *json);
void towerPanelAsk(int ticket, const char *site, const char *user, const char *note, bool known);
void towerPanelAddress(void);
bool towerPanelHasFocus(void);
*/
import "C"

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"strings"
	"sync"
	"unsafe"

	"tower-lite/internal/browser"
)

// Web 是内置浏览器在窗口里的那一层。
type Web struct{}

var web struct {
	browser *browser.Browser
	mu      sync.Mutex
	last    int
	waiting map[int]chan [2]string // 正等网页回话的
	asking  map[int]func(user, password, what string)
}

// UseBrowser 接上内置浏览器，要在开窗口之前。
func UseBrowser(b *browser.Browser) {
	web.browser, web.waiting, web.asking = b, map[int]chan [2]string{}, map[int]func(string, string, string){}
}

func text(s string) (*C.char, func()) {
	c := C.CString(strings.ReplaceAll(s, "\x00", ""))
	return c, func() { C.free(unsafe.Pointer(c)) }
}

func (Web) Open(id int, space, address string) {
	s, free := text(space)
	defer free()
	a, free2 := text(address)
	defer free2()
	C.towerWebOpen(C.int(id), s, a)
}

func (Web) Go(id int, step string) {
	s, free := text(step)
	defer free()
	C.towerWebGo(C.int(id), s)
}

func (Web) Close(id int) { C.towerWebClose(C.int(id)) }

func (Web) Sounding() bool { return bool(C.towerWebSounding()) }

func (Web) Offer(id int, files []string) {
	raw, _ := json.Marshal(files)
	s, free := text(string(raw))
	defer free()
	C.towerWebOffer(C.int(id), s)
}

// ask 发一句话给网页那层并等回话；等不及就不等了，迟到的回话没人收。
func ask(ctx context.Context, send func(ticket C.int)) (string, error) {
	back := make(chan [2]string, 1)
	web.mu.Lock()
	web.last++
	ticket := web.last
	web.waiting[ticket] = back
	web.mu.Unlock()
	defer func() {
		web.mu.Lock()
		delete(web.waiting, ticket)
		web.mu.Unlock()
	}()
	send(C.int(ticket))
	select {
	case said := <-back:
		if said[1] != "" {
			return "", errors.New(said[1])
		}
		return said[0], nil
	case <-ctx.Done():
		return "", context.Cause(ctx)
	}
}

func (Web) Run(ctx context.Context, id int, script string, args map[string]any) (string, error) {
	raw, err := json.Marshal(args)
	if err != nil {
		return "", err
	}
	s, free := text(script)
	defer free()
	a, free2 := text(string(raw))
	defer free2()
	return ask(ctx, func(ticket C.int) { C.towerWebRun(C.int(id), ticket, s, a) })
}

func (Web) Shot(ctx context.Context, id int, path string) (w, h int, err error) {
	p, free := text(path)
	defer free()
	said, err := ask(ctx, func(ticket C.int) { C.towerWebShot(C.int(id), ticket, p) })
	if err != nil {
		return 0, 0, err
	}
	_, err = fmt.Sscanf(said, "[%d,%d]", &w, &h)
	return w, h, err
}

func (Web) Show(p browser.Panel) {
	raw, _ := json.Marshal(p)
	s, free := text(string(raw))
	defer free()
	C.towerPanelShow(s)
}

func (Web) Marks(all []browser.Mark) {
	raw, _ := json.Marshal(all)
	s, free := text(string(raw))
	defer free()
	C.towerPanelMarks(s)
}

func (Web) Suggest(typed string, found []browser.Mark) {
	raw, _ := json.Marshal(found)
	t, free := text(typed)
	defer free()
	s, free2 := text(string(raw))
	defer free2()
	C.towerPanelSuggest(t, s)
}

//go:embed darkpage.js
var darkJS string

func (Web) Dark(on bool) {
	script := ""
	if on {
		script = darkJS
	}
	s, free := text(script)
	defer free()
	C.towerWebDark(s)
}

func (Web) Mouse(ctx context.Context, id int, x, y float64, press bool) error {
	_, err := ask(ctx, func(ticket C.int) {
		C.towerWebMouse(C.int(id), ticket, C.double(x), C.double(y), C.bool(press))
	})
	return err
}

func (Web) AskLogin(site, user, note string, known bool, done func(user, password, what string)) {
	web.mu.Lock()
	web.last++
	ticket := web.last
	web.asking[ticket] = done
	web.mu.Unlock()
	s, free := text(site)
	defer free()
	u, free2 := text(user)
	defer free2()
	n, free3 := text(note)
	defer free3()
	C.towerPanelAsk(C.int(ticket), s, u, n, C.bool(known))
}

// UseProfiles 定下网站登录存在哪，要在开第一个网页之前、TestOn 之后。
func UseProfiles(folder string) {
	s, free := text(folder)
	defer free()
	C.towerWebProfiles(s)
}

// EditAddress 把光标放进地址栏。
func EditAddress() { C.towerPanelAddress() }

// BrowserFocused 说的是用户正用着右侧网页，刷新之类要对它做。
func BrowserFocused() bool { return bool(C.towerPanelHasFocus()) }

//export towerWebAnswer
func towerWebAnswer(ticket C.int, said, problem *C.char) {
	web.mu.Lock()
	back := web.waiting[int(ticket)]
	delete(web.waiting, int(ticket))
	web.mu.Unlock()
	if back != nil {
		back <- [2]string{C.GoString(said), C.GoString(problem)}
	}
}

//export towerPanelAsked
func towerPanelAsked(ticket C.int, user, password, what *C.char) {
	web.mu.Lock()
	done := web.asking[int(ticket)]
	delete(web.asking, int(ticket))
	web.mu.Unlock()
	if u, p, w := C.GoString(user), C.GoString(password), C.GoString(what); done != nil {
		go done(u, p, w)
	}
}

//export towerWebChanged
func towerWebChanged(id C.int, what, problem, url, title *C.char, loading, back, forward C.bool) {
	web.browser.Changed(int(id), C.GoString(what), C.GoString(problem),
		browser.PageState{URL: C.GoString(url), Title: C.GoString(title), Loading: bool(loading), Back: bool(back), Forward: bool(forward)})
}

//export towerWebPopup
func towerWebPopup(opener C.int, touched C.bool) C.int {
	return C.int(web.browser.Popup(int(opener), bool(touched)))
}

//export towerWebDownload
func towerWebDownload(id C.int, path, state *C.char) {
	web.browser.Downloaded(int(id), C.GoString(path), C.GoString(state))
}

//export towerWebDialog
func towerWebDialog(id C.int, said *C.char, shown C.bool) {
	web.browser.Dialog(int(id), C.GoString(said), bool(shown))
}

//export towerWebOffered
func towerWebOffered(id C.int, problem *C.char) {
	web.browser.Offered(int(id), C.GoString(problem))
}

//export towerWebFullWanted
func towerWebFullWanted(id C.int) C.bool { return C.bool(web.browser.FullWanted(int(id))) }

//export towerWebFilesWanted
func towerWebFilesWanted(id C.int) C.bool { return C.bool(web.browser.FilesWanted(int(id))) }

//export towerBrowserPick
func towerBrowserPick(op *C.char, id C.int, said *C.char) {
	go web.browser.Pick(C.GoString(op), int(id), C.GoString(said))
}

//export towerBrowserSaid
func towerBrowserSaid(raw *C.char) {
	var m struct {
		Op, Pane, URL string
		Panes         []string
	}
	if err := json.Unmarshal([]byte(C.GoString(raw)), &m); err != nil {
		log.Printf("会话页发来的浏览器消息看不懂: %v", err)
		return
	}
	go web.browser.Message(m.Op, m.Pane, m.URL, m.Panes)
}

//export towerMainMoved
func towerMainMoved(path *C.char) {
	if hooks.Visited != nil {
		go hooks.Visited(C.GoString(path))
	}
}
