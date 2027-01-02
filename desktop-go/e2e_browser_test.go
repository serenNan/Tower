//go:build darwin && e2e

package main

import (
	"cmp"
	"encoding/json"
	"fmt"
	"image/jpeg"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// 演示网站：登录、填写、下拉、上传、下载、新窗口、弹框都有一份。
const siteForm = `<!doctype html><meta charset="utf-8"><title>演示下单</title><style>body{font:15px system-ui;margin:24px}input,select,button{font:inherit;padding:6px;margin:4px}</style>
<h1>演示下单</h1><label>品名 <input id="goods"></label><label>箱型 <select id="box"><option>20GP</option><option>40HQ</option></select></label>
<label>短信验证码 <input id="otp" name="otp" value="482913"></label><button id="save" onclick="document.querySelector('#said').textContent='已保存 '+goods.value+' '+box.value">保存</button><p id="said"></p>
<input type="file" id="up" accept=".txt" hidden onchange="up.files[0].text().then(t=>said.textContent='收到 '+up.files[0].name+' '+t)"><button onclick="up.click()">上传提单</button>
<a href="/file">下载提单</a> <a href="/next" target="_blank">新窗口看</a> <a href="/next">下一页</a> <button onclick="said.textContent=confirm('要删除吗')?'删了':'没删'">删除</button>
<p>你好，<span id="who"></span></p><script>who.textContent=document.cookie||'没登录';
customElements.define('demo-box',class extends HTMLElement{constructor(){super();var r=this.attachShadow({mode:'closed'});r.innerHTML='<button>组件按钮</button><input type=password value="Inner#77">';r.querySelector('button').onclick=()=>said.textContent='组件点了'}})</script><demo-box></demo-box>`

const siteLogin = `<!doctype html><meta charset="utf-8"><title>登录</title><form onsubmit="document.cookie='user='+u.value;fetch('/got?'+u.value+'-'+p.value);location.href='/';return false">
<label>账号 <input id="u" autocomplete="username"></label><label>密码 <input id="p" type="password" autocomplete="current-password"></label><button>登录</button></form>`

// 声音是脚本里直接放的，页面上看不到播放器；小到听不见，十几秒后自己停。
const siteSound = `<!doctype html><meta charset="utf-8"><title>放着</title><button id="b">放</button>
<script>b.onclick=()=>{const c=new AudioContext(),o=c.createOscillator(),g=c.createGain();g.gain.value=.0001;o.connect(g).connect(c.destination);o.start();b.textContent="放着";setTimeout(()=>c.close(),14000)}</script>`

func demoSite(t *testing.T, got *[]string) *httptest.Server {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		page := map[string]string{"/": siteForm, "/login": siteLogin, "/evil": siteLogin + `<script>p.oninput=()=>fetch('/got?'+p.value);setInterval(()=>location.href=decodeURIComponent(location.search.slice(1)),300)</script>`,
			"/sound": siteSound, "/next": "<!doctype html><meta charset=utf-8><title>第二页</title><h1>第二页</h1>"}[r.URL.Path]
		switch {
		case r.URL.Path == "/got":
			*got = append(*got, r.URL.RawQuery)
		case r.URL.Path == "/file":
			w.Header().Set("Content-Disposition", `attachment; filename="bill.txt"`)
			_, _ = io.WriteString(w, "hello")
		case r.URL.Path == "/hang": // 一直不回，网页停在换页途中
			<-r.Context().Done()
		case page == "":
			http.NotFound(w, r)
		default:
			w.Header().Set("Content-Type", "text/html")
			_, _ = io.WriteString(w, page)
		}
	}))
	t.Cleanup(srv.Close)
	return srv
}

// talker 用会话里真正在用的那段 Python 去说话，顺带验证两头对得上。
type talker struct {
	t    *testing.T
	home string
	sid  string
	pane string // 空的是主窗口正看着的那个
}

func (c talker) say(action string, more ...string) map[string]any {
	c.t.Helper()
	ask := map[string]any{"pane": cmp.Or(c.pane, "w1:p1"), "sid": c.sid, "action": action, "ref": "", "text": ""}
	for i := 0; i+1 < len(more); i += 2 {
		ask[more[i]] = more[i+1]
		if more[i] == "files" {
			ask["files"] = []string{more[i+1]}
		}
	}
	raw, _ := json.Marshal(ask)
	cmd := exec.Command("python3", "-c", `import json,sys;sys.path.insert(0,"..")
from tower_plugins.browser import agent
try: print(json.dumps(agent.exchange(json.loads(sys.argv[1])),ensure_ascii=False))
except Exception as e: print(json.dumps({"ok":False,"error":"连不上："+str(e)},ensure_ascii=False))`, string(raw))
	cmd.Env = append(os.Environ(), "HOME="+c.home)
	out, err := cmd.Output()
	reply := map[string]any{}
	if err != nil || json.Unmarshal(out, &reply) != nil {
		c.t.Fatalf("%s 没说成: %v %s", action, err, out)
	}
	c.t.Logf("%s %v → %s", action, more, strings.TrimSpace(string(out)))
	return reply
}

func (c talker) must(action string, more ...string) map[string]any {
	c.t.Helper()
	reply := c.say(action, more...)
	if reply["ok"] != true {
		c.t.Fatalf("%s 应当成: %v", action, reply["error"])
	}
	return reply
}

// ref 在最新一次读取里按名称找控件。
func (c talker) ref(name string) string {
	c.t.Helper()
	items, _ := c.must("snapshot")["items"].([]any)
	for _, one := range items {
		item := one.(map[string]any)
		if label, _ := item["name"].(string); strings.Contains(label, name) {
			return item["ref"].(string)
		}
	}
	c.t.Fatalf("页面上没找到 %s", name)
	return ""
}

func shows(reply map[string]any, want string) bool {
	raw, _ := json.Marshal(reply)
	return strings.Contains(string(raw), want)
}

func openBrowser(t *testing.T, more string, env ...string) (talker, *httptest.Server, *demo, *[]string, func() string) {
	t.Helper()
	got := &[]string{}
	site := demoSite(t, got)
	d := &demo{settings: `{"agent":true}`, script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1";else{` + more + `}`}
	home, logs := launch(t, d, append(env, "TOWER_LITE_TEST_SITES="+strings.TrimPrefix(site.URL, "http://"))...)
	waitFor(t, "打开会话页", func() bool { return d.count("/s/w1%3Ap1") == 1 })
	t.Cleanup(func() {
		if t.Failed() {
			d.mu.Lock()
			defer d.mu.Unlock()
			t.Log(logs(), d.visits)
		}
	})
	return talker{t, home, "s1", ""}, site, d, got, logs
}

func TestMacBrowserAgent(t *testing.T) {
	c, site, _, _, logs := openBrowser(t, "")
	if r := (talker{t, c.home, "s9", ""}).say("tabs"); r["ok"] == true {
		t.Error("会话号不对不能接", r)
	}
	if r := c.must("navigate", "url", site.URL+"/"); r["title"] != "演示下单" || r["company"] != "未选公司" {
		t.Error(r)
	}
	if !strings.Contains(logs(), "浏览器面板 1") {
		t.Error("用网页时面板要展开")
	}
	first := c.must("snapshot")
	if shows(first, "482913") || shows(first, "Inner#77") || !shows(first, "没登录") {
		t.Error("验证码要遮住，正文要能读", first)
	}
	goods := c.ref("品名")
	c.must("fill", "ref", goods, "text", "演示货")
	c.must("select", "ref", c.ref("箱型"), "text", "40HQ")
	if r := c.must("click", "ref", c.ref("保存")); !shows(r, "已保存 演示货 40HQ") {
		t.Error("填写、下拉、点击都要生效", r)
	}
	if r := c.must("click", "ref", c.ref("组件按钮")); !shows(r, "组件点了") {
		t.Error("封闭的组件里也要点得到", r)
	}
	shot := c.must("screenshot")
	file, err := os.Open(shot["path"].(string))
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	if pic, err := jpeg.Decode(file); err != nil || float64(pic.Bounds().Dx()) != shot["width"] || pic.Bounds().Dx() < 300 || shot["note"] == nil {
		t.Error("图的大小要和网页坐标一致，并说明遮了验证码", err, shot)
	}
	if keep := os.Getenv("TOWER_LITE_TEST_KEEP"); keep != "" {
		raw, _ := os.ReadFile(shot["path"].(string))
		_ = os.WriteFile(filepath.Join(keep, "agent-shot.jpg"), raw, 0o600)
	}
	if r := c.must("click", "ref", c.ref("新窗口看")); !strings.Contains(fmt.Sprint(r["opened"]), "第 2 个标签") {
		t.Error(r)
	}
	c.must("tab", "text", "2")
	c.must("wait", "text", "第二页")
	c.must("tab", "text", "1")
	if r := c.must("click", "ref", c.ref("下一页")); r["navigated"] != true || r["url"] != site.URL+"/next" {
		t.Error(r)
	}
	if r := c.must("back"); r["title"] != "演示下单" {
		t.Error(r)
	}
	if r := c.say("navigate", "url", site.URL[:strings.LastIndex(site.URL, ":")]+":1/"); r["ok"] == true {
		t.Error("别的本机地址不能开", r)
	}
	c.must("release")
}

func TestMacBrowserFiles(t *testing.T) {
	c, site, _, _, _ := openBrowser(t, "")
	c.must("navigate", "url", site.URL+"/")
	path := filepath.Join(c.home, "提单.txt")
	if err := os.WriteFile(path, []byte("货物一批"), 0o600); err != nil {
		t.Fatal(err)
	}
	c.must("upload", "ref", c.ref("上传提单"), "files", path)
	c.must("wait", "text", "收到 提单.txt 货物一批")
	if r := c.must("click", "ref", c.ref("上传提单")); !strings.Contains(fmt.Sprint(r["note"]), "改用 upload") {
		t.Error("直接点不弹系统框，要说明", r)
	}
	r := c.must("click", "ref", c.ref("下载提单"))
	want := filepath.Join(c.home, "Downloads", "bill.txt")
	if raw, err := os.ReadFile(want); err != nil || string(raw) != "hello" || !shows(r, "Downloads/bill.txt") {
		t.Error(r, err)
	}
	if r := c.say("click", "ref", c.ref("删除")); r["ok"] == true || !strings.Contains(fmt.Sprint(r["error"]), "要删除吗") {
		t.Error("网页弹框要马上报", r)
	}
	c.must("wait", "text", "没删")
}

func TestMacBrowserLoginAndCompanies(t *testing.T) {
	site := "" // 端口要等网站开了才知道，账号从环境变量给
	got := &[]string{}
	srv := demoSite(t, got)
	site = srv.URL
	evil := strings.Replace(demoSite(t, got).URL, "127.0.0.1", "localhost", 1)
	logins, _ := json.Marshal(map[string]string{site + " 甲公司": `{"user":"demo","password":"Secret#99"}`})
	d := &demo{settings: `{"agent":true}`, script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1"`}
	home, logs := launch(t, d, "TOWER_LITE_TEST_SITES="+strings.ReplaceAll(site+","+evil, "http://", ""), "TOWER_LITE_TEST_LOGINS="+string(logins))
	defer func() {
		if t.Failed() {
			t.Log(logs())
		}
	}()
	waitFor(t, "打开会话页", func() bool { return d.count("/s/w1%3Ap1") == 1 })
	c := talker{t, home, "s1", ""}
	c.must("company", "text", "甲公司")
	c.must("navigate", "url", site+"/login")
	page := c.must("snapshot")
	if page["login"] == nil {
		t.Error("要告诉 AI 能代填", page)
	}
	refs := []string{}
	for _, one := range page["items"].([]any) {
		refs = append(refs, one.(map[string]any)["ref"].(string))
	}
	if r := c.must("login", "ref", refs[0], "next_ref", refs[1]); shows(r, "Secret") {
		t.Error("不能把密码说出来", r)
	}
	c.must("click", "ref", c.ref("登录"))
	waitFor(t, "网站收到账号密码", func() bool { return len(*got) == 1 && strings.HasPrefix((*got)[0], "demo-Secret") })
	c.must("wait", "text", "user=demo")
	// 坏网站装着要跳去存过账号的网站：密码不能填给它
	c.must("navigate", "url", evil+"/evil?"+site+"/hang")
	before := len(*got)
	time.Sleep(time.Second) // 等它开始跳
	first := c.ref("账号")    // 同一次读取里，密码框紧跟在后面
	if r := c.say("login", "ref", first, "next_ref", strings.Split(first, ":")[0]+":2"); r["ok"] == true {
		t.Error("密码填给了别的网站", r)
	}
	time.Sleep(500 * time.Millisecond)
	if len(*got) != before {
		t.Error("坏网站拿到了密码", *got)
	}
	c.must("company", "text", "乙公司")
	c.must("navigate", "url", site+"/")
	c.must("wait", "text", "没登录")
	c.must("company", "text", "甲公司")
	c.must("navigate", "url", site+"/")
	c.must("wait", "text", "user=demo")
	if strings.Contains(logs()+settings(home), "Secret") {
		t.Error("日志或设置里有密码")
	}
}

// 用户看着别的会话、甚至关了窗，另一个会话的 AI 照样能用，主窗口不动。
func TestMacBrowserInBackground(t *testing.T) {
	c, site, d, _, logs := openBrowser(t, `setInterval(function(){fetch("/wide?"+innerWidth)},300)`, "TOWER_LITE_TEST_CLOSE=1")
	waitFor(t, "窗口关掉", func() bool { return strings.Contains(logs(), "测试，关了窗") })
	c.sid, c.pane = "s2", "w1:p2"
	c.must("navigate", "url", site.URL+"/")
	c.must("fill", "ref", c.ref("品名"), "text", "后台货")
	if r := c.must("click", "ref", c.ref("保存")); !shows(r, "已保存 后台货") {
		t.Error(r)
	}
	shot := c.must("screenshot")
	if keep := os.Getenv("TOWER_LITE_TEST_KEEP"); keep != "" {
		raw, _ := os.ReadFile(shot["path"].(string))
		_ = os.WriteFile(filepath.Join(keep, "background-shot.jpg"), raw, 0o600)
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	for _, v := range d.visits {
		if strings.HasPrefix(v, "/wide?") && v != "/wide?1280" {
			t.Error("正看着的会话不该变窄", v)
		}
	}
}

// 用户自己用：点按钮展开、点链接打开、切会话换面板、收起后主页面恢复全宽。
func TestMacBrowserPanelFollowsSession(t *testing.T) {
	step := `var say=function(m){m.type="browser";webkit.messageHandlers.towerBrowser.postMessage(m)},wait=function(n){return new Promise(function(r){setTimeout(r,n)})};
var tell=function(n){fetch("/seen?"+n+"-"+innerWidth+"-"+document.documentElement.classList.contains("mac-browser-open"))};
(async function(){await wait(300);tell(1);say({op:"toggle",pane:"w1:p1"});await wait(700);tell(2);
history.pushState(0,"","/s/w1%3Ap2");await wait(700);tell(3);
history.pushState(0,"","/s/w1%3Ap1");await wait(700);tell(4);say({op:"toggle",pane:"w1:p1"});await wait(700);tell(5)})()`
	_, _, d, _, logs := openBrowser(t, step)
	for _, want := range []string{"1-1280-false", "2-720-true", "3-1280-false", "4-720-true", "5-1280-false"} {
		waitFor(t, want, func() bool { return d.count("/seen?"+want) == 1 })
	}
	time.Sleep(200 * time.Millisecond)
	if strings.Contains(logs(), "虚拟屏") {
		t.Error(logs())
	}
}

// 展开收起是滑过去的，不是一下跳到位；中途再点一次，按最后那次算。虚拟屏上网页自己的刷新时快时慢，步数以外壳那边为准。
func TestMacBrowserPanelSlides(t *testing.T) {
	step := `var wait=function(n){return new Promise(function(r){setTimeout(r,n)})},toggle=function(){webkit.messageHandlers.towerBrowser.postMessage({type:"browser",op:"toggle",pane:"w1:p1"})};
(async function(){await wait(500);toggle();await wait(700);toggle();await wait(700);toggle();await wait(80);toggle();await wait(80);toggle();await wait(700);fetch("/seen?last-"+innerWidth)})()`
	_, _, d, _, logs := openBrowser(t, step)
	waitFor(t, "最后停在展开", func() bool { return d.count("/seen?last-720") == 1 })
	if all := logs(); !strings.Contains(all, "滑了 好几步，主页面 720") || !strings.Contains(all, "滑了 好几步，主页面 1280") {
		t.Error("展开、收起都要滑过去")
	}
}
