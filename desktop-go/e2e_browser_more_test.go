//go:build darwin && e2e

package main

import (
	"bytes"
	"crypto/aes"
	"crypto/cipher"
	"crypto/pbkdf2"
	"crypto/sha1"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

const siteVideo = `<!doctype html><meta charset="utf-8"><title>演示视频</title><body style="background:#fff;color:#111;font:16px system-ui;margin:24px"><button style="position:fixed;left:0;top:0;width:90px;height:22px" onclick="v.requestFullscreen()">用户点的</button><h1>演示视频</h1><p>箱号 箱号 箱号</p>
<div id="v" style="background:#ffd400;padding:20px"><button onclick="v.requestFullscreen()">全屏看</button> <button onclick="said.textContent=event.isTrusted?'真点的':'脚本点的'">试点击</button></div><p id="said"></p>
<iframe srcdoc="<button onclick='document.body.append(event.isTrusted?&quot;框里真点&quot;:&quot;框里脚本&quot;)'>框里按钮</button>"></iframe>
<button id="trap">拦下点击</button><div style="position:relative;width:320px;height:90px"><iframe style="width:300px;height:80px" srcdoc="<button onclick='parent.said.textContent=&quot;点穿了&quot;'>盖住的按钮</button>"></iframe><div style="position:absolute;inset:0;background:#eee" onclick="said.textContent='点到弹层'">弹层</div></div>
<script>let n=0;for(const kind of ['pointerdown','click'])addEventListener(kind,e=>{if(e.target.id!=='trap')return;e.stopImmediatePropagation();if(kind==='click')said.textContent='拦了'+(++n)+'次'},true)</script>`

// panel 假装用户在网页面板上点：op 是按钮的动作，key 是快捷键的动作。
func panelScript(steps string) string {
	return `var on=function(op,said){webkit.messageHandlers.towerTestPanel.postMessage([op,said||""])};var wait=function(n){return new Promise(function(r){setTimeout(r,n)})};
var turn=function(name){return new Promise(function(r){var t=setInterval(function(){fetch("/turn?"+name).then(function(a){return a.text()}).then(function(s){if(s==="go"){clearInterval(t);r()}})},100)})};(async function(){` + steps + `})()`
}

func TestMacBrowserPanelMore(t *testing.T) {
	turns := make(chan string, 9)
	pages := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html")
		fmt.Fprint(w, siteVideo)
	}))
	defer pages.Close()
	d := &demo{settings: `{"agent":true}`, turns: turns, script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1";else{` + panelScript(
		`await turn("find");on("find","箱号");await turn("full");on("full");await turn("back");on("full");await turn("zoom");on("key","webUp");on("key","webUp");await turn("theater");on("tap");await turn("tab");on("key","newTab");await turn("star");on("key","previousTab");await wait(300);on("star")`) + `}`}
	home, logs := launch(t, d, "TOWER_LITE_TEST_SITES="+strings.TrimPrefix(pages.URL, "http://"))
	t.Cleanup(func() {
		if t.Failed() {
			t.Log(logs())
		}
	})
	waitFor(t, "打开会话页", func() bool { return d.count("/s/w1%3Ap1") == 1 })
	c := talker{t, home, "s1", ""}
	c.must("navigate", "url", pages.URL+"/")
	if r := c.must("click", "ref", c.ref("试点击")); !shows(r, "真点的") {
		t.Error("要像真人点的一样", r)
	}
	if r := c.must("click", "ref", c.ref("框里按钮")); !shows(r, "框里真点") {
		t.Error("内嵌框架里的坐标要算对", r)
	}
	if r := c.say("click", "ref", c.ref("盖住的按钮")); r["ok"] == true || !shows(r, "挡住") {
		t.Error("框外面盖着弹层，不能点", r)
	}
	if r := c.must("click", "ref", c.ref("拦下点击")); r["note"] == nil {
		t.Error("网页没收到要照实说", r)
	}
	if r := c.must("snapshot"); !shows(r, "拦了1次") || shows(r, "点到弹层") || shows(r, "点穿了") {
		t.Error("不能补点第二次", r)
	}
	see := func(turn, what string) {
		t.Helper()
		turns <- turn
		waitFor(t, what, func() bool { return strings.Contains(logs(), what) })
	}
	see("find", "网页里找: 1/3")
	see("full", "铺满 1 宽 1280")
	turns <- "back"
	waitFor(t, "退回来", func() bool {
		all := strings.Split(logs(), "浏览器面板 1")
		return strings.Contains(all[len(all)-1], "铺满 0 宽 560")
	})
	turns <- "zoom"
	time.Sleep(500 * time.Millisecond)
	if r := c.must("click", "ref", c.ref("试点击")); r["note"] != nil {
		t.Error("放大以后也要点得准", r)
	}
	c.must("click", "ref", c.ref("全屏看"))
	waitFor(t, "AI 点的不让占满屏幕", func() bool { return strings.Contains(logs(), "点出来的全屏，不让") })
	if strings.Contains(logs(), "网页占满屏幕") {
		t.Error("AI 点出来的全屏不能盖住屏幕")
	}
	time.Sleep(5200 * time.Millisecond) // 等 AI 这一步的影响过去，再当是用户自己点的
	see("theater", "网页占满屏幕 1920")
	see("tab", "网页退出全屏")
	see("star", "书签栏: 演示视频")
}

// 旧 Tower 的登录空间接着用；Chrome 的登录带得过来，值不进日志。
func TestMacBrowserBringsLogins(t *testing.T) {
	got := &[]string{}
	site := demoSite(t, got)
	d := &demo{settings: `{"agent":true}`, script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1";else{` + panelScript(`await wait(200);webkit.messageHandlers.towerBrowser.postMessage({type:"browser",op:"toggle",pane:"w1:p1"});await wait(1500);on("yes")`) + `}`,
		prepare: func(home string) { fakeChrome(t, home) }}
	home, logs := launch(t, d, "TOWER_LITE_TEST_SITES="+strings.TrimPrefix(site.URL, "http://"), "TOWER_LITE_TEST_CHROME_KEY=demo-key",
		`TOWER_LITE_TEST_OLD={"spaces":{"甲公司":"AAAAAAAA-0000-4000-8000-000000000001"}}`)
	t.Cleanup(func() {
		if t.Failed() {
			t.Log(logs())
		}
	})
	waitFor(t, "带完", func() bool { return strings.Contains(logs(), "带好 1 家公司、1 个网站") })
	c := talker{t, home, "s1", ""}
	c.must("company", "text", "甲公司")
	c.must("navigate", "url", site.URL+"/")
	c.must("wait", "text", "user=chrome-demo")
	if strings.Contains(logs()+settings(home), "chrome-demo") {
		t.Error("登录的值进了日志或设置")
	}
	if _, err := os.Stat(filepath.Join(home, "Library", "Application Support", "Tower Chromium")); err != nil {
		t.Error(err)
	}
}

func fakeChrome(t *testing.T, home string) {
	support := filepath.Join(home, "Library", "Application Support")
	folder := filepath.Join(support, "Google", "Chrome", "Profile 3")
	_ = os.MkdirAll(folder, 0o700)
	_ = os.MkdirAll(filepath.Join(support, "TowerProfileHistory"), 0o700)
	raw, _ := json.Marshal(map[string]any{"defaultProfile": "", "profiles": map[string]string{"甲公司": "Profile 3"}})
	_ = os.WriteFile(filepath.Join(support, "TowerProfileHistory", "profiles.json"), raw, 0o600)
	key, _ := pbkdf2.Key(sha1.New, "demo-key", []byte("saltysalt"), 1003, 16)
	block, _ := aes.NewCipher(key)
	sum := sha256.Sum256([]byte("127.0.0.1"))
	plain := append(sum[:], "chrome-demo"...)
	pad := 16 - len(plain)%16
	plain = append(plain, bytes.Repeat([]byte{byte(pad)}, pad)...)
	cipher.NewCBCEncrypter(block, bytes.Repeat([]byte(" "), 16)).CryptBlocks(plain, plain)
	until := (time.Now().Add(24*time.Hour).Unix() + 11644473600) * 1000000
	sql := fmt.Sprintf(`CREATE TABLE cookies(host_key TEXT,name TEXT,value TEXT,encrypted_value BLOB,path TEXT,expires_utc INTEGER,has_expires INTEGER,is_secure INTEGER,is_httponly INTEGER,samesite INTEGER,top_frame_site_key TEXT,has_cross_site_ancestor INTEGER,source_scheme INTEGER,source_port INTEGER);
INSERT INTO cookies VALUES('127.0.0.1','user','',X'%s','/',%d,1,0,0,-1,'',0,1,-1);`, hex.EncodeToString(append([]byte("v10"), plain...)), until)
	if out, err := exec.Command("sqlite3", filepath.Join(folder, "Cookies"), sql).CombinedOutput(); err != nil {
		t.Fatal(err, string(out))
	}
}

// 用真的登录库的副本试钥匙：只在给了副本位置时跑，只数条数，不看内容。副本放在 TOWER_LITE_TEST_REAL_LOGINS，空间编号放在 …_SPACE。
func TestMacBrowserKeepsOldLogins(t *testing.T) {
	copied, space := os.Getenv("TOWER_LITE_TEST_REAL_LOGINS"), os.Getenv("TOWER_LITE_TEST_REAL_SPACE")
	if copied == "" {
		t.Skip("没给登录库的副本")
	}
	user, _ := os.UserHomeDir()
	d := &demo{settings: `{"agent":true}`, script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1";else{` + panelScript(`await wait(200);webkit.messageHandlers.towerBrowser.postMessage({type:"browser",op:"toggle",pane:"w1:p1"});await wait(1500);on("yes")`) + `}`,
		prepare: func(home string) {
			fakeChrome(t, home)
			_ = os.Symlink(filepath.Join(user, "Library", "Keychains"), filepath.Join(home, "Library", "Keychains"))
			_ = os.Symlink(copied, filepath.Join(home, "Library", "Application Support", "Tower Chromium"))
		}}
	_, logs := launch(t, d, "TOWER_LITE_TEST_CHROME_KEY=demo-key", "TOWER_LITE_TEST_REAL_KEY=1", `TOWER_LITE_TEST_OLD={"spaces":{"甲公司":"`+space+`"}}`)
	waitFor(t, "读完旧登录", func() bool {
		return strings.Contains(logs(), "Tower 里原来有") || strings.Contains(logs(), "没带成")
	})
	for _, line := range strings.Split(logs(), "\n") {
		if strings.Contains(line, "的锁") || strings.Contains(line, "原来有") || strings.Contains(line, "没带成") {
			t.Log(line)
		}
	}
	read := regexp.MustCompile(`Tower 里原来有 (\d+) 条`).FindStringSubmatch(logs())
	if read == nil || read[1] == "0" || strings.Contains(logs(), "没带成") {
		t.Error("旧登录没读出来", read)
	}
}

// 证书不可信的网站：谁都打不开，只有用户在面板上点了才放行，而且只放行那一个。
func TestMacBrowserBadCertificate(t *testing.T) {
	page := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, "<title>secure</title><p>opened anyway</p>")
	})
	one, two := httptest.NewTLSServer(page), httptest.NewTLSServer(page) // 内核按主机名记放行，第二个换个名字
	defer one.Close()
	defer two.Close()
	turns := make(chan string, 1)
	d := &demo{settings: `{"agent":true}`, turns: turns, script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1";else{` + panelScript(`await turn("risk");on("risk")`) + `}`}
	home, logs := launch(t, d, "TOWER_LITE_TEST_SITES="+strings.ReplaceAll(one.URL+","+two.URL, "https://", "")+","+strings.Replace(two.URL, "https://127.0.0.1", "localhost", 1))
	t.Cleanup(func() {
		if t.Failed() {
			t.Log(logs())
		}
	})
	waitFor(t, "打开会话页", func() bool { return d.count("/s/w1%3Ap1") == 1 })
	c := talker{t, home, "s1", ""}
	for range 2 {
		if r := c.say("navigate", "url", one.URL+"/"); r["ok"] == true || !shows(r, "证书") {
			t.Error("用户没点之前不能打开", r)
		}
	}
	turns <- "risk"
	c.must("wait", "text", "opened anyway")
	if r := c.say("navigate", "url", strings.Replace(two.URL, "127.0.0.1", "localhost", 1)+"/"); r["ok"] == true {
		t.Error("只放行用户点的那一个", r)
	}
}
