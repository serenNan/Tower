//go:build darwin && e2e

package main

import (
	"bytes"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

const appBinary = "packaging/bin/Tower.app/Contents/MacOS/Tower"

// demoPages 是附加功能的测试要的几页。
var demoPages = map[string]string{}

// demo 是假的 Tower 服务，页面脚本自己点来点去，把看到的结果记进 visits。
type demo struct {
	mu       sync.Mutex
	visits   []string
	now      string      // 轮到哪一步
	down     atomic.Bool // 整个服务不响应
	pageDown atomic.Bool // 探测正常，页面打不开
	script   string
	settings string            // 启动前就存着的设置
	ball     string            // 悬浮小球那一页的脚本；空的就没有这一页
	inbox    atomic.Value      // 通知收件箱里的内容
	turns    chan string       // 测试说一步，页面做一步
	prepare  func(home string) // 起程序前往临时 HOME 里放东西
}

func (d *demo) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/mirror/version" {
		d.mu.Lock()
		d.visits = append(d.visits, r.URL.RequestURI())
		d.mu.Unlock()
	}
	switch {
	case d.down.Load(), d.pageDown.Load() && r.URL.Path != "/mirror/version":
		panic(http.ErrAbortHandler)
	case r.URL.Path == "/mirror/version":
		fmt.Fprint(w, `{"version":"demo"}`)
	case r.URL.Path == "/notify-inbox":
		items, _ := d.inbox.Load().(string)
		fmt.Fprintf(w, `{"items":[%s]}`, items)
	case r.URL.Path == "/waitlist/m":
		fmt.Fprint(w, `{"running":2,"items":[{"pane":"w1:p1","title":"#1 演示","age":"刚停","urgency":"urgent"}]}`)
	case r.URL.Path == "/sessions/directory":
		fmt.Fprint(w, `{"view":{"session":{"pane":"w1:p1","sid":"s1"},"candidates":[{"pane":"w1:p1","sid":"s1"},{"pane":"w1:p2","sid":"s2"}]}}`)
	case r.URL.Path == "/turn":
		select {
		case d.now = <-d.turns:
		default:
		}
		if d.now == r.URL.RawQuery {
			fmt.Fprint(w, "go")
		}
	case r.URL.Path == "/tenant-sites":
		fmt.Fprint(w, `{"tenants":[{"company":"甲公司"},{"company":"乙公司"}]}`)
	case demoPages[r.URL.Path] != "":
		fmt.Fprint(w, demoPages[r.URL.Path])
	case r.URL.Path == "/voice/ball" && d.ball == "":
		http.NotFound(w, r)
	case r.URL.Path == "/voice/ball":
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		fmt.Fprintf(w, "<!doctype html><body><script>%s</script>", d.ball)
	case r.URL.Path == "/frame": // 装作别家的内嵌页来要麦克风
		w.Header().Set("Content-Type", "text/html")
		fmt.Fprint(w, `<script>navigator.mediaDevices.getUserMedia({audio:true}).then(function(){parent.postMessage("given","*")},function(){parent.postMessage("refused","*")})</script>`)
	case strings.HasSuffix(r.URL.Path, "/upload"):
		body, _ := io.ReadAll(r.Body)
		fmt.Fprintf(w, `{"path":"/tmp/upload-%s"}`, body)
	case r.URL.Path == "/file":
		w.Header().Set("Content-Disposition", `attachment; filename="演示.txt"`)
		fmt.Fprint(w, "hello")
	default:
		if d.ball != "" {
			time.Sleep(800 * time.Millisecond) // 小球比主页面先好
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		fmt.Fprintf(w, "<!doctype html><title>demo</title><h1>演示</h1><script>%s</script>", d.script)
	}
}

func (d *demo) count(uri string) (n int) {
	d.mu.Lock()
	defer d.mu.Unlock()
	for _, v := range d.visits {
		if v == uri {
			n++
		}
	}
	return n
}

// launch 用临时 HOME 起真程序：设置和下载都落在临时目录，不碰本机的。
func launch(t *testing.T, d *demo, env ...string) (home string, logs func() string) {
	t.Helper()
	if os.Getenv("TOWER_LITE_TEST_SCREEN") == "" {
		t.Skip("先开一块虚拟屏，把屏号写进 TOWER_LITE_TEST_SCREEN；不在用户的屏上测")
	}
	// 旧程序不认测试屏，会在用户的屏上开窗、叫醒正开着的那个
	if raw, err := os.ReadFile(appBinary); err != nil || !bytes.Contains(raw, []byte("会话页发来的浏览器消息看不懂")) {
		t.Fatalf("先跑 ./build.sh mac 打一个新的: %v", err)
	}
	srv := httptest.NewServer(d)
	// 通信口路径最长 104 字，系统给的临时目录太长
	home, err := os.MkdirTemp("/tmp", "tl")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(home) })
	saveSettings(t, home, d.settings)
	if d.prepare != nil {
		d.prepare(home)
	}
	if err := os.Mkdir(filepath.Join(home, "Downloads"), 0o700); err != nil {
		t.Fatal(err)
	}
	logFile, err := os.Create(filepath.Join(home, "log"))
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(appBinary)
	cmd.Env = append(append(os.Environ(), "HOME="+home, "TOWER_URL="+srv.URL), env...)
	cmd.Stdout, cmd.Stderr = logFile, logFile
	if err := cmd.Start(); err != nil {
		t.Fatalf("先跑 ./build.sh mac: %v", err)
	}
	t.Cleanup(func() {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		_ = logFile.Close()
		srv.CloseClientConnections()
		srv.Close()
	})
	return home, func() string { raw, _ := os.ReadFile(logFile.Name()); return string(raw) }
}

func waitFor(t *testing.T, what string, ok func() bool) {
	t.Helper()
	for end := time.Now().Add(15 * time.Second); time.Now().Before(end); time.Sleep(50 * time.Millisecond) {
		if ok() {
			return
		}
	}
	t.Fatalf("没等到：%s", what)
}

const clickAround = `
if(location.search===""){(async function(){
  var wait=function(){return new Promise(function(r){setTimeout(r,300)})};
  var link=function(href,target,name){var a=document.createElement("a");a.href=href;if(target)a.target=target;if(name)a.download=name;document.body.append(a);a.click();return wait()};
  window.open("https://example.com/open","_blank","noopener");await wait();
  await link("https://example.com/blank","_blank");
  await link("https://example.com/same");
  await link("file:///etc/hosts");
  await link("/file");await link("/file");
  await link(URL.createObjectURL(new Blob(["blob"])),"","生成的.txt");
  location.href="/s?done";
})()}`

func TestMacLinksAndDownloads(t *testing.T) {
	d := &demo{script: clickAround}
	home, logs := launch(t, d)
	waitFor(t, "点完一圈还留在 Tower 页面", func() bool { return d.count("/s?done") == 1 })
	for _, name := range []string{"演示.txt", "演示 (1).txt", "生成的.txt"} {
		waitFor(t, "下载 "+name, func() bool {
			got, err := os.ReadFile(filepath.Join(home, "Downloads", name))
			return err == nil && len(got) > 0
		})
	}
	for _, want := range []string{"open", "blank", "same"} {
		if !strings.Contains(logs(), "交给系统浏览器: https://example.com/"+want) {
			t.Errorf("外链 %s 没交给系统浏览器:\n%s", want, logs())
		}
	}
	if strings.Contains(logs(), "file:///") {
		t.Error("本机文件地址不该打开")
	}
}

// 标题栏融进页面：左栏给红黄绿按钮让位，页面确实顶到窗口最上面。
func TestMacTitlebarBlendsIn(t *testing.T) {
	d := &demo{script: `document.body.insertAdjacentHTML("beforeend",'<nav class="tn"></nav>');setTimeout(function(){
var pad=getComputedStyle(document.querySelector(".tn")).paddingTop,full=document.documentElement.classList.contains("mac-fullscreen");
if(location.search==="")location.href="/s?pad="+pad+"&height="+innerHeight+"&full="+full},500)`}
	launch(t, d)
	waitFor(t, "左栏让位 38、页面和 840 高的窗口一样高", func() bool { return d.count("/s?pad=38px&height=840&full=false") == 1 })
}

// 菜单全是中文；勾选变了 Wails 重摆一遍，也还是中文。
func TestMacMenuInChinese(t *testing.T) {
	d := &demo{settings: `{"ball":true}`} // 小球页不存在，勾会自己退回去，菜单因此重摆
	_, logs := launch(t, d)
	want := "Tower[关于 Tower,隐藏 Tower,隐藏其他,全部显示,退出 Tower],编辑[撤销,重做,剪切,拷贝,粘贴,粘贴并匹配样式,删除,全选,语音[开始朗读,停止朗读]"
	waitFor(t, "菜单摆了两次以上，都是中文", func() bool { return strings.Count(logs(), "菜单 "+want) >= 2 })
	for _, line := range strings.Split(logs(), "\n") {
		if _, menu, ok := strings.Cut(line, "Lite 菜单 "); ok && menu != "" && !strings.Contains(menu, "窗口[最小化,缩放,全屏") {
			t.Errorf("还有英文: %s", menu)
		}
	}
}

// 点顶部空白是拖窗口，点按钮、弹层不是。拖动请求在测试模式下只记日志。
func TestMacDragsOnlyOnBlankTop(t *testing.T) {
	d := &demo{script: `if(location.search==="")setTimeout(function(){
var hit=function(html,sel){document.body.innerHTML=html;var e=new MouseEvent("mousedown",{bubbles:true,cancelable:true,clientY:10});document.querySelector(sel).dispatchEvent(e);return e.defaultPrevented?1:0};
location.href="/s?"+[hit("<p id=a>空白</p>","#a"),hit("<button id=a>钮</button>","#a"),hit('<div id=a style="cursor:pointer">能点</div>',"#a"),hit('<div id=a style="position:fixed;inset:0">遮罩</div>',"#a"),hit('<header class="bar" style="position:fixed"><b id=a>标题</b></header>',"#a"),(document.body.className="reading",hit('<div class="rd" id=a style="position:fixed;inset:0">阅读层</div>',"#a"))].join("")},500)`}
	_, logs := launch(t, d)
	waitFor(t, "只有空白、顶栏、阅读层顶部算拖窗口", func() bool { return d.count("/s?100011") == 1 })
	if strings.Contains(logs(), "虚拟屏") {
		t.Error(logs())
	}
}

// 屏号不对要直接退出，不能退回到用户的屏上。
func TestMacRefusesOtherScreens(t *testing.T) {
	launch(t, &demo{})                              // 借它查程序是不是新的、虚拟屏设了没有
	for _, screen := range []string{"999999", ""} { // 漏填也算不对
		cmd := exec.Command(appBinary)
		cmd.Env = append(os.Environ(), "HOME="+t.TempDir(), "TOWER_LITE_TEST_SCREEN="+screen)
		if out, err := cmd.CombinedOutput(); err == nil || !strings.Contains(string(out), "不能用") {
			t.Errorf("屏号 %q 应当拒绝: %v %s", screen, err, out)
		}
	}
}

// 窗口没在最前时，新通知要弹，菜单栏图标跟着更新；测试模式下都只记日志。
func TestMacNoticesAndTray(t *testing.T) {
	d := &demo{}
	d.inbox.Store(`{"id":"1","pane":"w1:p1","name":"旧的","body":"早就有"}`)
	_, logs := launch(t, d)
	waitFor(t, "图标：在跑 2、连上、有橙点", func() bool { return strings.Contains(logs(), "显示1 在跑2 连上1 橙点1 ") })
	waitFor(t, "读过一次收件箱", func() bool { return d.count("/notify-inbox") >= 1 })
	d.inbox.Store(`{"id":"2","pane":"w1:p2","name":"#2 演示","body":"做完了"}`)
	waitFor(t, "新通知", func() bool { return strings.Contains(logs(), "w1:p2｜#2 演示｜做完了") })
	if strings.Contains(logs(), "早就有") {
		t.Error("打开之前的旧通知不该弹")
	}
}

// 关窗不退出；点图标里的一行能把窗口叫回来，并打开那个会话。
func TestMacComesBackFromTray(t *testing.T) {
	d := &demo{}
	_, logs := launch(t, d, "TOWER_LITE_TEST_PICK=/s/w1%3Ap1")
	waitFor(t, "打开那个会话", func() bool { return d.count("/s/w1%3Ap1") == 1 })
	waitFor(t, "先藏起来，再叫回来", func() bool {
		return strings.Contains(logs(), "关窗后藏着: 1") && strings.Contains(logs(), "点过之后藏着: 0，抢了焦点: 0")
	})
}

// 点通知才打开程序：连上后直接到那个会话，不先绕回首页。
func TestMacOpensFromNotice(t *testing.T) {
	d := &demo{}
	launch(t, d, "TOWER_LITE_TEST_COLD=/s/w1%3Ap7")
	waitFor(t, "直接打开那个会话", func() bool { return d.count("/s/w1%3Ap7") == 1 })
	if d.count("/s") != 0 {
		t.Error("不该先打开首页")
	}
}

// 会话列表里有这条就点它，走页面自己的快速切换，不整页重开。
func TestMacPrefersListRow(t *testing.T) {
	d := &demo{script: `var a=document.createElement("a");a.href="/s/w1%3Ap1";a.setAttribute("href","/s/w1%3Ap1");a.onclick=function(e){e.preventDefault();fetch("/clicked")};document.body.append(a)`}
	launch(t, d, "TOWER_LITE_TEST_PICK=/s/w1:p1")
	waitFor(t, "点了列表里那条", func() bool { return d.count("/clicked") == 1 })
	if d.count("/s/w1%3Ap1") != 0 {
		t.Error("不该整页重开")
	}
}

// 从访达拖文件进来，网页拿得到内容。
func TestMacFileDrop(t *testing.T) {
	d := &demo{script: `if(location.search===""){document.documentElement.style.height="100%";
addEventListener("dragover",function(e){e.preventDefault()});
addEventListener("drop",function(e){e.preventDefault();var f=e.dataTransfer.files[0];f.text().then(function(x){location.href="/s?"+encodeURIComponent(f.name+":"+x)})});
setTimeout(function(){webkit.messageHandlers.towerTestDrop.postMessage(1)},500)}`}
	file := filepath.Join(t.TempDir(), "demo.txt")
	if err := os.WriteFile(file, []byte("hello"), 0o600); err != nil {
		t.Fatal(err)
	}
	_, logs := launch(t, d, "TOWER_LITE_TEST_DROP="+file)
	defer func() {
		if t.Failed() {
			t.Log(logs())
		}
	}()
	waitFor(t, "网页读到拖进来的文件", func() bool { return d.count("/s?demo.txt%3Ahello") == 1 })
}

// 语音页要的几样：麦克风给、摄像头不给、收音能一段段处理、不点也能出声。用的是假麦克风。
func TestMacMicrophone(t *testing.T) {
	d := &demo{script: `if(location.search===""){(async function(){var out=[isSecureContext?1:0];try{
var ask=function(what){return navigator.mediaDevices.getUserMedia(what).then(function(s){return s},function(){return null})};
var stream=await ask({audio:true});out.push(stream?1:0);out.push(await ask({video:true})?1:0);
var sound=new AudioContext();await Promise.race([sound.resume(),new Promise(function(r){setTimeout(r,1000)})]);out.push(sound.state);
var code='registerProcessor("ear",class extends AudioWorkletProcessor{process(i){if(i[0][0])this.port.postMessage(1);return true}})';
await sound.audioWorklet.addModule(URL.createObjectURL(new Blob([code],{type:"text/javascript"})));
var node=new AudioWorkletNode(sound,"ear");sound.createMediaStreamSource(stream).connect(node);
out.push(await Promise.race([new Promise(function(r){node.port.onmessage=function(){r("heard")}}),new Promise(function(r){setTimeout(function(){r("silent")},3000)})]));
var other=document.createElement("iframe");other.allow="microphone";other.src="http://localhost:"+location.port+"/frame";document.body.append(other);
out.push(await Promise.race([new Promise(function(r){onmessage=function(e){r(e.data)}}),new Promise(function(r){setTimeout(function(){r("noanswer")},3000)})]));
}catch(e){out.push(e.name+e.message)}location.href="/s?"+out.join("-")})()}`}
	_, logs := launch(t, d)
	waitFor(t, "问完一圈", func() bool {
		d.mu.Lock()
		defer d.mu.Unlock()
		return strings.Contains(strings.Join(d.visits, " "), "/s?")
	})
	if d.count("/s?1-1-0-running-heard-refused") != 1 {
		t.Errorf("得到 %v\n%s", d.visits, logs())
	}
}

func TestMacResumesAfterOutage(t *testing.T) {
	d := &demo{script: `if(location.search==="")setTimeout(function(){location.href="/s?id=7"},1500)`}
	launch(t, d)
	waitFor(t, "首页打开", func() bool { return d.count("/s") == 1 })
	d.down.Store(true)
	waitFor(t, "断开时点了会话", func() bool { return d.count("/s?id=7") >= 1 })
	time.Sleep(1500 * time.Millisecond)
	before := d.count("/s?id=7")
	d.down.Store(false)
	waitFor(t, "恢复后回到断开前那一页", func() bool { return d.count("/s?id=7") > before })
	if d.count("/s") != 1 {
		t.Error("不该先绕回首页")
	}
}

func TestMacStopsWhenPageKeepsFailing(t *testing.T) {
	d := &demo{}
	d.pageDown.Store(true)
	_, logs := launch(t, d)
	waitFor(t, "失败三次", func() bool { return strings.Count(logs(), "页面打不开") == 3 })
	time.Sleep(3 * time.Second)
	if n := strings.Count(logs(), "页面打不开"); n != 3 {
		t.Errorf("应停在启动页，结果又试了，共 %d 次", n)
	}
}
