//go:build darwin && e2e

package main

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

// 收起一会儿后：没在用的网页放掉、再打开重新载入；填了字没发的、嵌着别家页面的留着。
func TestMacBrowserLetsHiddenPagesGo(t *testing.T) {
	var mu sync.Mutex
	seen := map[string]int{}
	site := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		seen[r.URL.Path]++
		mu.Unlock()
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		fmt.Fprintf(w, `<!doctype html><title>%s</title><p>演示</p><input value="原来就有的">`, r.URL.Path)
		switch r.URL.Path {
		case "/typed":
			fmt.Fprint(w, `<textarea id="t"></textarea><script>t.value="写了一半"</script>`)
		case "/react": // 有的网站会把框里「原来的字」跟着改
			fmt.Fprint(w, `<input id="r"><script>r.addEventListener("input",()=>r.setAttribute("value",r.value));let n=0;const typing=setInterval(()=>{r.value="写了一半"+n;r.dispatchEvent(new Event("input",{bubbles:true}));if(++n>8)clearInterval(typing)},250)</script>`)
		case "/framed":
			fmt.Fprint(w, `<iframe id="f" srcdoc="<body contenteditable></body>"></iframe><script>f.onload=()=>{f.contentDocument.body.textContent="写了一半"}</script>`)
		case "/other":
			fmt.Fprintf(w, `<iframe width="500" height="300" src="http://localhost:%s/inside"></iframe>`, r.Host[strings.LastIndex(r.Host, ":")+1:])
		case "/shadow":
			fmt.Fprint(w, `<div id="d"></div><script>d.attachShadow({mode:"open"}).innerHTML="<input>";d.shadowRoot.firstChild.value="写了一半"</script>`)
		}
	}))
	defer site.Close()
	count := func(path string) int { mu.Lock(); defer mu.Unlock(); return seen[path] }
	step := `var say=function(m){m.type="browser";m.pane="w1:p1";webkit.messageHandlers.towerBrowser.postMessage(m)},wait=function(n){return new Promise(function(r){setTimeout(r,n)})};
(async function(){await wait(300);say({op:"toggle"});for(const p of ["/typed","/shadow","/react","/framed","/other","/plain"]){await wait(900);say({op:"open",url:"` + site.URL + `"+p})}
await wait(1500);fetch("/hide");say({op:"toggle"});await wait(9000);fetch("/show");say({op:"toggle"})})()`
	d := &demo{settings: `{"agent":true}`, script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1";else{` + step + `}`}
	_, logs := launch(t, d, "TOWER_LITE_TEST_HIDDEN=3s", "TOWER_LITE_TEST_SITES="+strings.TrimPrefix(site.URL, "http://"))
	t.Cleanup(func() {
		if t.Failed() {
			t.Log(logs(), seen)
		}
	})
	waitFor(t, "收起了", func() bool { return d.count("/hide") == 1 })
	waitFor(t, "放掉一个", func() bool { return strings.Contains(logs(), "网页放掉了一个") })
	waitFor(t, "再打开重新载入", func() bool { return d.count("/show") == 1 && count("/plain") == 2 })
	if n := strings.Count(logs(), "网页放掉了一个"); n != 1 {
		t.Error("只该放掉没在用的那个，放了", n)
	}
}

// 正放着声音就一个也不放，停了才放。声音是网页脚本里直接放的，页面上看不到播放器。
func TestMacBrowserKeepsSoundingPages(t *testing.T) {
	c, site, d, _, logs := openBrowser(t, `setTimeout(function(){webkit.messageHandlers.towerBrowser.postMessage({type:"browser",op:"toggle",pane:"w1:p1"});fetch("/hide")},9000)`, "TOWER_LITE_TEST_HIDDEN=2s")
	c.must("navigate", "url", site.URL+"/sound")
	c.must("click", "ref", c.ref("放"))
	c.say("release")
	waitFor(t, "收起了", func() bool { return d.count("/hide") == 1 })
	time.Sleep(5 * time.Second)
	if strings.Contains(logs(), "网页放掉了一个") {
		t.Error("还在出声就放掉了")
	}
	waitFor(t, "声音停了才放", func() bool { return strings.Contains(logs(), "网页放掉了一个") })
}
