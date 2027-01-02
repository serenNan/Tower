"""无感更新（内容哈希、CSRF 静默续新、CSS 热换、现场保留）与轻量更新公告浮窗回归测试。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.core import mirror_ui_reload as reload_ui  # noqa: E402
from tower_app.features.web.core import mirror_update_notice as notice  # noqa: E402


def _strip_script(tag):
    return tag[tag.index(">") + 1: tag.rindex("</script>")]


class TestUpdateNoticeBackend(unittest.TestCase):
    def test_versions_are_stable_content_hashes(self):
        self.assertRegex(reload_ui.VERSION, r"^[0-9a-f]{12}$")
        self.assertRegex(reload_ui.CSS_VERSION, r"^[0-9a-f]{12}$")
        v2, c2 = reload_ui._compute_versions()
        self.assertEqual((reload_ui.VERSION, reload_ui.CSS_VERSION), (v2, c2))

    def test_changelog_rejects_invalid_or_same_rev(self):
        for bad in ("", "   ", "abc", "--exec=id", "HEAD~1", "deadbeef9999999"):
            res = notice.changelog_since(bad)
            self.assertEqual(res["items"], [], f"bad input should yield empty: {bad}")
        if notice.REV:
            self.assertEqual(notice.changelog_since(notice.REV)["items"], [])

    def test_changelog_returns_clean_items_from_ancestor(self):
        ok, prev = notice._git("rev-parse", "--short=10", "HEAD~2")
        if not ok or not prev or prev == notice.REV:
            self.skipTest("仓库历史不足 2 个提交")
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"TOWER_UPDATE_NOTICE_CACHE": str(Path(td) / "c.json")}):
                res = notice.changelog_since(prev, translator=lambda b: {x["sha"]: "大白话中文更新" for x in b})
        self.assertEqual(res["rev"], notice.REV)
        self.assertGreaterEqual(len(res["items"]), 1)
        for it in res["items"]:
            self.assertTrue(it["text"])
            self.assertFalse(re.match(r"^(feat|fix|perf)\([^)]*\):", it["text"], re.I))

    def test_clean_subject_strips_conventional_prefix(self):
        self.assertEqual(notice._clean_subject("feat(web): 无感更新浮窗"), "无感更新浮窗")
        self.assertEqual(notice._clean_subject("fix: 修复按钮点击"), "修复按钮点击")
        self.assertEqual(notice._clean_subject("普通提交说明"), "普通提交说明")

    def test_needs_zh_and_localization_with_sha_cache_and_fallback(self):
        self.assertTrue(notice._needs_zh("restore mobile composer safe-area bottom margin"))
        self.assertTrue(notice._needs_zh("修复 mobile composer safe-area bottom margin"))
        self.assertFalse(notice._needs_zh("修复手机端输入框底边被裁切"))

        with tempfile.TemporaryDirectory() as td:
            cache_file = Path(td) / "cache.json"
            with mock.patch.dict(os.environ, {"TOWER_UPDATE_NOTICE_CACHE": str(cache_file)}):
                notice._FAIL_UNTIL = 0.0
                calls = []

                def fake_trans(batch):
                    calls.append([x["sha"] for x in batch])
                    return {x["sha"]: "修复手机端输入框底边被裁切" for x in batch}

                items1 = [
                    {"sha": "aaa1111", "text": "restore mobile composer safe-area bottom margin"},
                    {"sha": "bbb2222", "text": "已是纯中文更新说明"},
                ]
                notice._localize_items(items1, translator=fake_trans)
                self.assertEqual(items1[0]["text"], "修复手机端输入框底边被裁切")
                self.assertEqual(items1[1]["text"], "已是纯中文更新说明")
                self.assertEqual(calls, [["aaa1111"]], "纯中文不调用模型")
                self.assertTrue(cache_file.exists())

                # 第二次命中缓存不再调用模型
                items2 = [{"sha": "aaa1111", "text": "restore mobile composer safe-area bottom margin"}]
                notice._localize_items(items2, translator=fake_trans)
                self.assertEqual(items2[0]["text"], "修复手机端输入框底边被裁切")
                self.assertEqual(len(calls), 1)

                # 模型失败时兜底返回原文不抛错
                def broken(_batch):
                    raise TimeoutError("down")

                items3 = [{"sha": "ccc3333", "text": "some english commit"}]
                notice._localize_items(items3, translator=broken)
                self.assertEqual(items3[0]["text"], "some english commit")

                # 默认路径触发失败后 60 秒冷却期内不再重复请求
                with mock.patch.object(notice.small_model, "call", side_effect=TimeoutError("down")) as m_call:
                    notice._localize_items([{"sha": "ddd4444", "text": "another english commit"}])
                    notice._localize_items([{"sha": "eee5555", "text": "third english commit"}])
                    self.assertEqual(m_call.call_count, 1)

                # JSON 容错：剥离 markdown 代码块
                self.assertEqual(
                    notice._parse_json_obj('```json\n{"a1": "优化显示效果"}\n```'),
                    {"a1": "优化显示效果"},
                )


NODE_SEAMLESS_HARNESS = r"""const vm=require("vm");
const RELOAD_SRC=__RELOAD_SRC__;
const NOTICE_SRC=__NOTICE_SRC__;

function makeEnv(opts){
  const store=Object.assign({}, opts.storage||{});
  const sessionStorage={
    getItem:k=>(k in store?store[k]:null),
    setItem:(k,v)=>{store[k]=String(v)},
    removeItem:k=>{delete store[k]}
  };
  const docListeners={}, winListeners={};
  const headChildren=[], bodyChildren=[], byId={};
  function mkEl(tag,id){
    const classes=new Set();
    const el={
      tagName:tag.toUpperCase(), id:id||"", className:"", textContent:"", innerHTML:"", value:"",
      hidden:false, dataset:{}, children:[], scrollTop:0, scrollHeight:500, clientHeight:200,
      selectionStart:0, selectionEnd:0,
      classList:{add:c=>classes.add(c), remove:c=>classes.delete(c), contains:c=>classes.has(c)},
      setAttribute(k,v){this[k]=v},
      appendChild(c){if(c.id)byId[c.id]=c; c.parentNode=this; this.children.push(c); return c},
      insertBefore(c,ref){if(c.id)byId[c.id]=c; c.parentNode=this; const i=this.children.indexOf(ref); if(i>=0)this.children.splice(i,0,c); else this.children.push(c); return c},
      addEventListener(t,f){this["on_"+t]=f},
      dispatchEvent(){},
      remove(){const k=this.parentNode.children;k.splice(k.indexOf(this),1);if(byId[this.id]===this)delete byId[this.id]},
      setSelectionRange(s,e){this.selectionStart=s;this.selectionEnd=e}
    };
    if(id)byId[id]=el;
    return el;
  }
  const head=mkEl("head"), body=mkEl("body");
  const themeLink=mkEl("link","tn-theme-css"); head.appendChild(themeLink);
  if(opts.pageCss){const first=mkEl("style","mirror-page-css");first.textContent=opts.pageCss;head.appendChild(first);head.appendChild(mkEl("style","after"))}
  body.dataset.csrf="tok_old";
  const say=mkEl("form","say"); say.dataset.tok="tok_old";
  const side=mkEl("aside"); side.className="side"; side.dataset.tok="tok_old"; side.scrollTop=opts.sideScroll||0;
  const txt=mkEl("textarea","txt"); txt.value=opts.draft||""; txt.selectionStart=opts.selStart||0; txt.selectionEnd=opts.selEnd||0;
  const chat=mkEl("div","chat"); chat.scrollTop=opts.chatScroll||0; chat.scrollHeight=opts.chatHeight||1000; chat.clientHeight=300;
  const doc={
    readyState:"complete", hidden:!!opts.hidden, head, body,
    createElement:tag=>mkEl(tag),
    getElementById:id=>byId[id]||null,
    querySelector:sel=>{
      if(sel===".side")return side;
      if(sel.includes("#tn-theme-css"))return themeLink;
      return null;
    },
    querySelectorAll:sel=>sel==="[data-tok]"?[say,side]:[],
    getSelection:()=>({isCollapsed:true}),
    addEventListener:(t,f)=>{(docListeners[t]=docListeners[t]||[]).push(f)},
    defaultView:null
  };
  let reloads=0, replaces=0;
  const fetchCalls=[];
  const loc={href:"http://mirror"+(opts.pathname||"/s/w1:p1"), origin:"http://mirror", pathname:opts.pathname||"/s/w1:p1", hash:"",
    reload:()=>{reloads++}, replace:()=>{replaces++}};
  let fetchImpl=opts.fetchImpl;
  const win={
    location:loc, document:doc, sessionStorage, scrollY:0,
    navigator:{userAgent:"Mozilla/5.0 Chrome/120"},
    performance:{now:()=>10000},
    fetch:(u,o)=>{fetchCalls.push(String(u)); return fetchImpl(String(u),o)},
    Event:function(n){this.type=n},
    addEventListener:(t,f)=>{(winListeners[t]=winListeners[t]||[]).push(f)}
  };
  win.top=win; doc.defaultView=win;
  const timers=[];
  const ctx={
    window:win, document:doc, location:loc, navigator:win.navigator, performance:win.performance,
    URL, Promise, console, WeakSet, Date, Event:win.Event,
    setTimeout:(f,ms)=>{timers.push(f);return timers.length}, clearTimeout:()=>{}, requestAnimationFrame:f=>f(),
    fetch:win.fetch
  };
  vm.createContext(ctx);
  vm.runInContext(NOTICE_SRC, ctx);
  vm.runInContext(RELOAD_SRC, ctx);
  return {
    win, doc, head, body, say, side, txt, chat, byId, store, fetchCalls, timers,
    get reloads(){return reloads}, get replaces(){return replaces},
    fireDOMContentLoaded:()=>{(docListeners.DOMContentLoaded||[]).forEach(f=>f())},
    fireVis:h=>{doc.hidden=h;(docListeners.visibilitychange||[]).forEach(f=>f())}
  };
}

function hdrs(map){return {get:k=>map[k]||null}}
const tick=()=>new Promise(r=>setTimeout(r,10));

(async()=>{
  const out={};
  // 1) 纯后端重启（VERSION/CSS 不变，CSRF + REV 变）：零刷新 + 更新 CSRF + 弹更新浮窗
  const e1=makeEnv({
    fetchImpl:(u)=>{
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"rev_new",items:[{sha:"123",text:"后端静默优化"}],total:1})});
      return Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v1","X-Tower-Mirror-Css":"c1","X-Tower-Mirror-Rev":"rev_new","X-Tower-Csrf":"tok_new"})});
    }
  });
  await e1.win.fetch("/s/w1:p1/m"); await tick();
  out.backend_reloads=e1.reloads+e1.replaces;
  out.backend_csrf=[e1.body.dataset.csrf, e1.say.dataset.tok, e1.side.dataset.tok];
  out.backend_card=!!(e1.byId["tn-upd"] && !e1.byId["tn-upd"].hidden);

  // 2) 纯重启无新提交（REV 不变）：零刷新且不弹浮窗
  const e2=makeEnv({
    fetchImpl:()=>Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v1","X-Tower-Mirror-Css":"c1","X-Tower-Mirror-Rev":"rev_old"})})
  });
  await e2.win.fetch("/s/w1:p1/m"); await tick();
  out.same_rev_reloads=e2.reloads+e2.replaces;
  out.same_rev_card=!!e2.byId["tn-upd"];

  // 3) 纯 CSS 变更：零刷新，拉 /mirror/css 注入 #mirror-hot-css 并弹浮窗
  const e3=makeEnv({
    fetchImpl:(u)=>{
      if(u==="/mirror/css")return Promise.resolve({ok:true,headers:hdrs({}),text:()=>Promise.resolve("body{color:red}")});
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"rev_css",items:[{sha:"456",text:"样式细节优化"}],total:1})});
      return Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v1","X-Tower-Mirror-Css":"c2","X-Tower-Mirror-Rev":"rev_css"})});
    }
  });
  await e3.win.fetch("/s/w1:p1/m"); await tick();
  out.css_reloads=e3.reloads+e3.replaces;
  out.css_hot_text=e3.byId["mirror-hot-css"]?e3.byId["mirror-hot-css"].textContent:"";
  out.css_before_theme=e3.head.children.indexOf(e3.byId["mirror-hot-css"])<e3.head.children.indexOf(e3.byId["tn-theme-css"]);
  out.css_card=!!(e3.byId["tn-upd"] && !e3.byId["tn-upd"].hidden);

  // 3a) 页面原来那份样式要被顶替，不能叠着放（新版删掉的旧规则会继续生效）；换第二次也只有一份
  let css="a{color:red}",ver="c2";
  const e3a=makeEnv({pageCss:"summary{display:block}",
    fetchImpl:(u)=>{
      if(u==="/mirror/css")return Promise.resolve({ok:true,headers:hdrs({}),text:()=>Promise.resolve(css)});
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"r",items:[],total:0})});
      return Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v1","X-Tower-Mirror-Css":ver,"X-Tower-Mirror-Rev":"r"})});
    }
  });
  await e3a.win.fetch("/s/w1:p1/m"); await tick();
  out.css_swapped=e3a.head.children.map(x=>[x.id,x.textContent]);
  const firstHot=e3a.byId["mirror-hot-css"];
  css="a{color:blue}";ver="c3";await e3a.win.fetch("/s/w1:p1/m"); await tick();
  out.css_new_node=e3a.byId["mirror-hot-css"]!==firstHot;
  out.css_again=e3a.head.children.map(x=>[x.id,x.textContent]);

  // 3b) 非 /s 页面遇到 CSS 变更不注入会话页 CSS
  const e3b=makeEnv({
    pathname:"/todo",
    fetchImpl:(u)=>{
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"rev_css2",items:[{sha:"457",text:"样式更新"}],total:1})});
      return Promise.resolve({ok:true,url:"http://mirror/todo/m",headers:hdrs({"X-Tower-Mirror-Version":"v1","X-Tower-Mirror-Css":"c2","X-Tower-Mirror-Rev":"rev_css2"})});
    }
  });
  await e3b.win.fetch("/todo/m"); await tick();
  out.non_s_no_hot=!e3b.byId["mirror-hot-css"] && !e3b.fetchCalls.includes("/mirror/css");

  // 4) JS/结构变更：前台不强行自动刷新，先弹带「立即更新」按钮的浮窗；点按钮立刻保存现场并刷新
  const e4=makeEnv({
    draft:"未发完的消息", selStart:2, selEnd:5, chatScroll:240, sideScroll:80,
    fetchImpl:(u)=>{
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"rev_js",items:[{sha:"789",text:"前端交互升级"}],total:1})});
      return Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v2","X-Tower-Mirror-Css":"c1","X-Tower-Mirror-Rev":"rev_js"})});
    }
  });
  await e4.win.fetch("/s/w1:p1/m"); await tick();
  out.js_fg_reloads=e4.reloads+e4.replaces;
  const goBtn=e4.byId["tn-upd"]&&e4.byId["tn-upd"].children.flatMap(c=>c.children||[]).find(x=>x.className==="tn-upd-go");
  out.js_has_go_btn=!!goBtn;
  if(goBtn&&goBtn.on_click)goBtn.on_click();
  out.js_reloads=e4.reloads+e4.replaces;
  out.js_has_snap=!!e4.store["mirror-snap:/s/w1:p1"];
  out.js_has_pending=!!e4.store["mirror-upd-pending"];

  // 4c) 前台收到新 JS 版本后，用户不点按钮、切到后台（hidden=true）即自动静默刷新
  const e4c=makeEnv({
    draft:"后台保留草稿", selStart:1, selEnd:4, chatScroll:180, sideScroll:40,
    fetchImpl:(u)=>{
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"rev_bg",items:[{sha:"790",text:"后台静默升级"}],total:1})});
      return Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v3","X-Tower-Mirror-Css":"c1","X-Tower-Mirror-Rev":"rev_bg"})});
    }
  });
  await e4c.win.fetch("/s/w1:p1/m"); await tick();
  out.bg_before_hide=e4c.reloads+e4c.replaces;
  e4c.fireVis(true); await tick();
  out.bg_after_hide=e4c.reloads+e4c.replaces;
  out.bg_has_snap=!!e4c.store["mirror-snap:/s/w1:p1"];

  // 4d) 切后台时正好在忙挂起重试，但用户立刻切回前台：重试到期时绝不在前台强刷
  const e4d=makeEnv({
    fetchImpl:(u)=>{
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"rev_d",items:[{sha:"791",text:"测试"}],total:1})});
      return Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v4","X-Tower-Mirror-Css":"c1","X-Tower-Mirror-Rev":"rev_d"})});
    }
  });
  e4d.win.__towerHold=()=>true;
  await e4d.win.fetch("/s/w1:p1/m"); await tick();
  e4d.fireVis(true); await tick();
  e4d.win.__towerHold=()=>false;
  e4d.fireVis(false);
  e4d.timers.slice().forEach(fn=>{try{fn()}catch(e){}});
  out.fg_return_reloads=e4d.reloads+e4d.replaces;

  // 4e) 已达上限 dn==='2' 不再弹无效按钮
  const e4e=makeEnv({
    storage:{"mirror-reloaded:v5":"2"},
    fetchImpl:()=>Promise.resolve({ok:true,url:"http://mirror/s/w1:p1/m",headers:hdrs({"X-Tower-Mirror-Version":"v5","X-Tower-Mirror-Css":"c1","X-Tower-Mirror-Rev":"rev_e"})})
  });
  await e4e.win.fetch("/s/w1:p1/m"); await tick();
  out.cap_card=!!e4e.byId["tn-upd"];

  const e4b=makeEnv({
    storage:e4.store,
    fetchImpl:(u)=>{
      if(u.startsWith("/mirror/changelog"))return Promise.resolve({ok:true,headers:hdrs({}),json:()=>Promise.resolve({rev:"rev_js",items:[{sha:"789",text:"前端交互升级"}],total:1})});
      return Promise.resolve({ok:true,headers:hdrs({})});
    }
  });
  e4b.fireDOMContentLoaded(); await tick();
  out.restored_draft=e4b.txt.value;
  out.restored_sel=[e4b.txt.selectionStart, e4b.txt.selectionEnd];
  out.restored_scroll=[e4b.chat.scrollTop, e4b.side.scrollTop];
  out.restored_card=!!(e4b.byId["tn-upd"] && !e4b.byId["tn-upd"].hidden);

  console.log(JSON.stringify(out));
})();
"""


class TestSeamlessNodeBehavior(unittest.TestCase):
    def test_seamless_reload_css_hotswap_and_notice(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 node")
        reload_src = _strip_script(reload_ui.script(version="v1", css_version="c1", rev="rev_old"))
        notice_src = _strip_script(notice.JS)
        harness = NODE_SEAMLESS_HARNESS.replace("__RELOAD_SRC__", json.dumps(reload_src)).replace(
            "__NOTICE_SRC__", json.dumps(notice_src)
        )
        r = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["backend_reloads"], 0)
        self.assertEqual(out["backend_csrf"], ["tok_new", "tok_new", "tok_new"])
        self.assertTrue(out["backend_card"])
        self.assertEqual(out["same_rev_reloads"], 0)
        self.assertFalse(out["same_rev_card"])
        self.assertEqual(out["css_reloads"], 0)
        self.assertEqual(out["css_hot_text"], "body{color:red}")
        self.assertTrue(out["css_before_theme"])
        self.assertEqual(out["css_swapped"], [["tn-theme-css", ""], ["mirror-hot-css", "a{color:red}"], ["after", ""]])
        self.assertTrue(out["css_new_node"])  # 深浅色、版式靠看到新节点才重新套用
        self.assertEqual(out["css_again"], [["tn-theme-css", ""], ["mirror-hot-css", "a{color:blue}"], ["after", ""]])
        self.assertTrue(out["css_card"])
        self.assertTrue(out["non_s_no_hot"])
        self.assertEqual(out["js_fg_reloads"], 0, "前台不应强行自动刷新")
        self.assertTrue(out["js_has_go_btn"], "前台应弹出带立即更新按钮的浮窗")
        self.assertEqual(out["js_reloads"], 1)
        self.assertTrue(out["js_has_snap"])
        self.assertTrue(out["js_has_pending"])
        self.assertEqual(out["bg_before_hide"], 0)
        self.assertEqual(out["bg_after_hide"], 1, "切到后台应自动静默刷新")
        self.assertTrue(out["bg_has_snap"])
        self.assertEqual(out["fg_return_reloads"], 0, "切后台遇忙再切回前台绝不应在前台强刷")
        self.assertFalse(out["cap_card"], "已达刷新上限时不应再弹无效更新按钮")
        self.assertEqual(out["restored_draft"], "未发完的消息")
        self.assertEqual(out["restored_sel"], [2, 5])
        self.assertEqual(out["restored_scroll"], [240, 80])
        self.assertTrue(out["restored_card"])


if __name__ == "__main__":
    unittest.main()
