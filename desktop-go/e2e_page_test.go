//go:build darwin && e2e

package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// dropPage 收到拖进来的文件就请外壳代传，传不成再请它弹选文件框。
const dropPage = `if(location.pathname==="/s")location.href="/s/w1%3Ap1";else if(!location.search){document.documentElement.style.height="100%";
var bridge=webkit.messageHandlers.towerFileAccess,id="0123456789abcdef",tok="a".repeat(64),name="";
addEventListener("dragover",function(e){e.preventDefault()});
addEventListener("drop",function(e){e.preventDefault();name=e.dataTransfer.files[0].name;
bridge.postMessage({op:"importDrop",id:id,pane:"w1:p1",name:name,index:0,count:1,tok:tok})});
window.towerDropImportResult=function(m){fetch("/told?"+[towerDropImportSupported,m.ok,m.path,m.size]);bridge.postMessage({op:"recover",id:id,name:name,index:0,count:1})};
window.towerDropAccessOpen=function(got){var i=document.createElement("input");i.type="file";document.body.append(i);
i.onchange=function(){fetch("/picked?"+(got===id)+encodeURIComponent(i.files[0].name))};i.click()};
window.towerDropAccessPickerDone=function(){fetch("/ordinary")};
setTimeout(function(){webkit.messageHandlers.towerTestDrop.postMessage(1)},500)}`

// 网页自己读不了的文件：先请外壳代传；外壳也不行就弹选文件框，停在那个文件上。
func TestMacDropImport(t *testing.T) {
	d := &demo{script: dropPage}
	file := filepath.Join(t.TempDir(), "报价.txt")
	if err := os.WriteFile(file, []byte("hello"), 0o600); err != nil {
		t.Fatal(err)
	}
	_, logs := launch(t, d, "TOWER_LITE_TEST_DROP="+file)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "外壳传上去了", func() bool { return d.count("/told?true,true,/tmp/upload-hello,5") == 1 })
	waitFor(t, "选文件框停在那个文件上", func() bool { return d.count("/picked?true%E6%8A%A5%E4%BB%B7.txt") == 1 })
	if d.count("/ordinary") != 0 {
		t.Error("不是普通选文件，不该说普通的选完了")
	}
}

// 别的 App 文件夹里的文件读不了：先弹框问那个文件夹，没人点就收起来，照旧弹选文件框
func TestMacDropAsksForTheFolder(t *testing.T) {
	home, err := os.MkdirTemp("/tmp", "tl")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(home)
	d := &demo{script: dropPage}
	file := filepath.Join(home, "Library/Containers/com.example.chat/Data/报价.txt")
	if err := os.MkdirAll(filepath.Dir(file), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(file, []byte("hello"), 0); err != nil {
		t.Fatal(err)
	}
	_, logs := launch(t, d, "TOWER_LITE_TEST_DROP="+file, "HOME="+home, "TOWER_LITE_TEST_ASK=3")
	waitFor(t, "弹过选文件夹框，没人点就收起来", func() bool { return strings.Contains(logs(), "没人点，收起来了 1") })
	waitFor(t, "照旧弹选文件框", func() bool { return d.count("/picked?true%E6%8A%A5%E4%BB%B7.txt") == 1 })
}

func TestMacPageSettings(t *testing.T) {
	d := &demo{settings: `{"tray":true}`, script: `if(location.search===""){var tell=webkit.messageHandlers.tower,say=function(k,op){tell.postMessage({type:k,op:op})};
window.tnMenuBar=function(s){fetch("/bar?"+s.supported+s.visible)};
window.tnApp=function(p){fetch("/app?"+p.supported+encodeURIComponent(p.state.state)+(p.state.server===location.origin)+/^\d/.test(p.state.version)+/B$/.test(p.state.cache))};
say("menuBar","query");setTimeout(function(){say("menuBar","hide");say("appInfo","query")},600);
var pick=document.createElement("input");pick.type="file";document.body.append(pick);window.towerDropAccessPickerDone=function(){fetch("/ordinary")};setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["run","pick.click()"])},900)}`}
	home, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "先回填现在的样子", func() bool { return d.count("/bar?truetrue") >= 1 })
	waitFor(t, "拨了就生效", func() bool { return d.count("/bar?truefalse") >= 1 })
	waitFor(t, "App 信息", func() bool { return d.count("/app?true%E5%B7%B2%E8%BF%9E%E6%8E%A5truetruetrue") == 1 })
	waitFor(t, "存下来了", func() bool {
		return strings.Contains(settings(home), `"tray": false`)
	})
	waitFor(t, "普通选文件选完要说一声", func() bool { return d.count("/ordinary") == 1 })
}

// 浮窗里换会话；网页要认得自己在浮窗里。
func TestMacSessionPicker(t *testing.T) {
	d := &demo{script: `if(location.pathname==="/s")location.href="/s/w1%3Ap5";else if(webkit.messageHandlers.towerTestPick)setTimeout(function(){
webkit.messageHandlers.towerTestPick.postMessage("#float");setTimeout(function(){webkit.messageHandlers.towerTestPanel.postMessage(["sessions",""])},1500)},500);
else{document.title="甲";document.body.insertAdjacentHTML("beforeend",'<main id="main" data-pid="w1:p5"></main><div id="sidelist"><a data-pid="w1:p5"><b class="nm">甲</b></a><a data-pid="w1:p6"><b class="nm">乙</b></a></div>');
document.querySelectorAll("a").forEach(function(a){a.onclick=function(){fetch("/gone?"+a.dataset.pid+document.documentElement.classList.contains("mac-session-float"))}})}`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "列出会话", func() bool { return strings.Contains(logs(), "浮窗能换的会话: 甲、乙") })
	waitFor(t, "换到乙", func() bool { return d.count("/gone?w1:p6true") == 1 })
}

// 跳走的页不整份留在内存里：主窗口和会话浮窗都一样，后退就是重新载入。
func TestMacDropsOldPages(t *testing.T) {
	const back = `addEventListener("pageshow",function(e){if(e.persisted||sessionStorage.went)return fetch("/back?"+WHO+e.persisted);
sessionStorage.went=1;setTimeout(function(){location.href=location.pathname+"?next"},900)});`
	d := &demo{script: `var WHO=webkit.messageHandlers.towerTestPick?"main":"float";
if(location.search==="?next")setTimeout(function(){history.back()},900);
else if(location.pathname==="/s")location.href="/s/w1%3Ap5";
else if(WHO==="main"&&!sessionStorage.opened){sessionStorage.opened=1;setTimeout(function(){webkit.messageHandlers.towerTestPick.postMessage("#float");setTimeout(function(){location.reload()},1500)},500)}
else{` + back + `}`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "主窗口退回来了", func() bool { return d.count("/back?mainfalse")+d.count("/back?maintrue") >= 1 })
	waitFor(t, "浮窗退回来了", func() bool { return d.count("/back?floatfalse")+d.count("/back?floattrue") >= 1 })
	if d.count("/back?maintrue")+d.count("/back?floattrue") != 0 {
		t.Error("旧页还整份留着")
	}
}

// 整页跳多了要换个新的网页进程，把没拆干净的旧页一起退掉；这个标签里记着的、离开那一刻才存的（内嵌页也算）都还在，也能后退。
// 点下载链接页面并不走，不能当成要离开。
func TestMacRenewsPageProcess(t *testing.T) {
	d := &demo{script: `var n=+(sessionStorage.n||0),here=n,went=0;
addEventListener("pagehide",function(){went=1;sessionStorage.left=localStorage.left=here});
function next(){sessionStorage.n=n+1;location.href="/s/w1%3Ap1?"+(n+1)}
if(location.pathname==="/s")location.href="/s/w1%3Ap1?0";
else if(sessionStorage.back)fetch("/back"+location.search);
else if(n&&(sessionStorage.left!=n-1||localStorage.left!=n-1||sessionStorage.inner!=n-1))fetch("/lost?"+n);
else{var f=document.createElement("iframe");f.srcdoc="<script>addEventListener('pagehide',function(){sessionStorage.inner=parent.here})<\/script>";document.body.append(f);
if(n===6)setTimeout(function(){var a=document.createElement("a");a.href="/file";document.body.append(a);a.click();setTimeout(function(){went?fetch("/early"):next()},500)},150);
else if(n<10)setTimeout(next,150);
else{sessionStorage.back=1;setTimeout(function(){history.back()},150)}}`}
	_, logs := launch(t, d)
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "跳完再退一步", func() bool { return d.count("/back?9") == 1 })
	if n := strings.Count(logs(), "换了个新的网页进程"); n != 1 {
		t.Error("跳十来次该换一回进程，换了", n)
	}
}

// 一直在页里切会话不算整页跳：网页占得太多时外壳跟页面说一声，页面下一次整页打开就换进程，不用等跳够次数；刚换过的先不说，换完不再说。
func TestMacHeavyPageAsksForAFreshProcess(t *testing.T) {
	d := &demo{script: `if(location.pathname==="/s")location.href="/s/w1%3Ap1";
else if(location.pathname==="/s/w1%3Ap1"){var hold=[],timer=setInterval(function(){
if(hold.length<40)hold.push(new Array(1e6).fill(Math.random()));
if(window.towerHeavy===1){clearInterval(timer);fetch(performance.now()>4000?"/waited":"/hasty").then(function(){location.replace("/s/w1%3Ap2")})}},50)}
else setTimeout(function(){fetch("/after?"+window.towerHeavy)},2500)`}
	_, logs := launch(t, d, "TOWER_LITE_TEST_HEAVY=260,6")
	defer func() {
		if t.Failed() {
			t.Log(logs(), d.visits)
		}
	}()
	waitFor(t, "换到下一个会话", func() bool { return d.count("/after?0")+d.count("/after?1") == 1 })
	if n := strings.Count(logs(), "换了个新的网页进程"); n != 1 || d.count("/after?0") != 1 {
		t.Error("该换一回进程、换完就不算重了，换了", n)
	}
	if d.count("/hasty") != 0 {
		t.Error("进程刚起来就说重了")
	}
}
