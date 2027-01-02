"""镜像页打磨：主对话流里的「派出 subagent」卡片、subagent 页截图路由、确认卡/顶栏结构。复用 test_mirror_ctl 的假服务。"""
import base64, json, unittest

from tests.test_mirror_ctl import Ctl, PNG
import tower_app.features.web.chat.mirror_ui_appr as mirror_ui_appr
import tower_app.features.web.chat.mirror_ui_ctl as mirror_ui_ctl

NODE_HARNESS = r"""const vm=require("vm");
const SEG=__SEG__;
function mk(opts){
  const cls=new Set(), timers=[], resize=[], scrolls=[], scroll=[];
  const doc={body:{style:{setProperty(key,value){this[key]=value},removeProperty(key){delete this[key]}},classList:{add:c=>cls.add(c),remove:c=>cls.delete(c),toggle:(c,on)=>{on?cls.add(c):cls.delete(c)}},
                  documentElement:{clientHeight:800}},
    activeElement:null, addEventListener(t,f){this["on_"+t]=f}};
  const win={visualViewport:{height:800,offsetTop:0,addEventListener(t,f){if(t==="resize")resize.push(f);if(t==="scroll")scroll.push(f)}},
    innerHeight:800, scrollY:0, scrollTo(x,y){scrolls.push(y);this.scrollY=y}};
  const ctx={document:doc,window:win,visualViewport:win.visualViewport,matchMedia:()=>opts.coarse?{matches:true}:{matches:false},
    setTimeout:(f,ms)=>{timers.push(f);return f},clearTimeout:()=>{},gap:()=>opts.gap,console,
    t:null,draftFits:0,grow(){ctx.draftFits++},caReveal(field,position){ctx.revealed=position}};
  vm.createContext(ctx); vm.runInContext(SEG,ctx);
  return {ctx,doc,win,cls,timers,resize,scrolls,scroll};
}
const out={};
// 1 弹起 → 收起（vv 卡旧值、不再发 resize）
let e=mk({coarse:true,gap:500});
const ta={tagName:"TEXTAREA",value:"长草稿",selectionEnd:2,scrollHeight:300,clientHeight:110}; e.doc.activeElement=ta;e.ctx.t=ta;
e.win.visualViewport.height=480; e.win.visualViewport.offsetTop=120; e.resize.forEach(f=>f());
out.kbAfterFit=e.cls.has("kb"); out.height=e.doc.body.style.height; out.fitTop=e.doc.body.style.top;
out.limit=e.doc.body.style['--composer-limit'];out.revealed=e.ctx.revealed;
e.scroll.forEach(handler=>handler());out.draftFits=e.ctx.draftFits;
e.win.scrollY=200;
e.doc.on_focusout({target:{tagName:"TEXTAREA"}}); e.doc.activeElement={tagName:"BODY"};
e.timers.forEach(f=>f());
out.afterHideHeight=e.doc.body.style.height; out.afterHideTop=e.doc.body.style.top;
out.afterHideKb=e.cls.has("kb"); out.afterHideScrollY=e.win.scrollY;
out.restored=!e.doc.body.style['--composer-limit'];
// 2 非聚焦缩放：activeElement 不是输入框，视口变矮
let n=mk({coarse:true,gap:500});
n.doc.activeElement={tagName:"DIV"};
n.win.visualViewport.height=480; n.resize.forEach(f=>f());
out.scaleKb=n.cls.has("kb");
// 3 弹起后 iOS 滚 visualViewport：scroll 也要触发 fit，body.top 跟着更新
let s2=mk({coarse:true,gap:500}); s2.doc.activeElement={tagName:"TEXTAREA"};
s2.win.visualViewport.height=480; s2.win.visualViewport.offsetTop=40; s2.resize.forEach(f=>f());
out.scrollBound=s2.scroll.length; s2.win.visualViewport.offsetTop=120; s2.scroll.forEach(f=>f());
out.scrollTop=s2.doc.body.style.top;
// 4 双指放大（vv.scale=2）且输入框聚焦：不是键盘，不进 kb
let z=mk({coarse:true,gap:500}); z.doc.activeElement={tagName:"TEXTAREA"};
z.win.visualViewport.scale=2; z.win.visualViewport.height=480; z.resize.forEach(f=>f());
out.pinchKb=z.cls.has("kb"); out.pinchHeight=z.doc.body.style.height;
// 5 A→B 输入框切换：focusout(A) 时 B 已聚焦，三次检查都不该 unkb
let ab=mk({coarse:true,gap:500}); const A={tagName:"TEXTAREA"}, B={tagName:"INPUT"};
ab.doc.activeElement=A; ab.win.visualViewport.height=480; ab.resize.forEach(f=>f());
ab.doc.on_focusout({target:A}); ab.doc.activeElement=B; ab.doc.on_focusin({target:B});
ab.timers.forEach(f=>f());
out.switchKb=ab.cls.has("kb"); out.switchHeight=ab.doc.body.style.height;
const screen={coarse:true,gap:500},rotate=mk(screen);rotate.ctx.t=ta;
rotate.win.innerWidth=390;rotate.resize.forEach(handler=>handler());
screen.coarse=false;rotate.win.innerWidth=1024;rotate.resize.forEach(handler=>handler());
rotate.win.innerWidth=1100;rotate.resize.forEach(handler=>handler());out.rotateFits=rotate.ctx.draftFits;
console.log(JSON.stringify(out));
"""


def agent_use(tid, desc, model=None, name="Agent"):
    inp = {"description": desc, "prompt": "干活", **({"model": model} if model else {})}
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}, "timestamp": "t9"}


class TestAgentCard(Ctl):
    def setUp(self):
        super().setUp()
        self.sub = self.f.with_suffix("") / "subagents"
        self.sub.mkdir(parents=True)

    def meta(self, aid, tid, model="claude-sonnet"):
        (self.sub / f"agent-{aid}.jsonl").write_text("")
        (self.sub / f"agent-{aid}.meta.json").write_text(json.dumps({"description": "x", "toolUseId": tid, "model": model}))

    def last(self):
        return self.feed()["msgs"][-1]["html"]

    def test_card_links_to_agent_via_tooluse_id(self):
        self.meta("a1b2c3d4e5", "tu_1")
        self.put(agent_use("tu_1", "查调用方 password=hunter2", "opus"))
        h = self.last()
        self.assertIn('class="b agt"', h)
        self.assertIn('href="/s/w1%3Ap1/a/a1b2c3d4e5"', h)
        self.assertIn("⧉ 派出 subagent：查调用方 password=hunter2 · opus", h)

    def test_model_falls_back_to_meta_and_task_name(self):
        self.meta("a1b2c3d4e5", "tu_1", model="claude-haiku")
        self.put(agent_use("tu_1", "老名字", name="Task"))
        self.assertIn("老名字 · claude-haiku", self.last())

    def test_unmatched_card_not_clickable(self):
        self.put(agent_use("tu_none", "对不上的"))
        h = self.last()
        self.assertIn("⧉ 派出 subagent：对不上的", h)
        self.assertNotIn("<a ", h)

    def test_duplicate_record_one_card_and_not_in_summary(self):
        self.put(agent_use("tu_1", "只一张"))
        self.put(agent_use("tu_1", "只一张"))
        self.assertEqual(sum("只一张" in m["html"] for m in self.feed()["msgs"]), 1)
        self.assertNotIn("只一张", self.req("GET", "/s")[1])  # 列表摘要不拿卡片当最后一条消息


class TestAgentImages(Ctl):
    def setUp(self):
        super().setUp()
        sub = self.f.with_suffix("") / "subagents"
        sub.mkdir(parents=True)
        self.af = sub / "agent-a1b2c3d4e5.jsonl"
        self.shot = {"type": "user", "isSidechain": True, "timestamp": "a2", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "x", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}]}]}}
        self.af.write_text(json.dumps({"type": "user", "isSidechain": True, "timestamp": "a1", "message": {"role": "user", "content": "任务"}}) + "\n" + json.dumps(self.shot) + "\n")
        (sub / "agent-a1b2c3d4e5.meta.json").write_text(json.dumps({"description": "截图任务"}))
        self.A = "/s/w1%3Ap1/a/a1b2c3d4e5"

    def test_page_and_feed_show_thumbnails_and_serve(self):
        d = json.loads(self.req("GET", self.A + "/m")[1])
        m = d["msgs"][-1]
        src = f'{self.A}/img/{m["id"]}/0'
        self.assertIn(f'src="{src}?s=1"', m["html"])
        self.assertIn(src, self.req("GET", self.A)[1])
        self.assertNotIn(PNG, json.dumps(d))
        code, body, r = self.req("GET", src)
        self.assertEqual((code, r.getheader("Content-Type")), (200, "image/png"))

    def test_img_route_rejections(self):
        i = json.loads(self.req("GET", self.A + "/m")[1])["msgs"][-1]["id"]
        for p in (f"{self.A}/img/{i}/1", f"{self.A}/img/000000000000/0", f"/s/w9%3Ap9/a/a1b2c3d4e5/img/{i}/0",
                  f"/s/w1%3Ap1/a/a999999999/img/{i}/0", f"/s/w1%3Ap1/a/..%2f..%2fs1/img/{i}/0", f"/s/w1%3Ap1/a/A1B2C3D4E5/img/{i}/0",
                  f"{self.A}/img/{i}/../0", f"{self.A}/img/{i}/0/x"):
            self.assertEqual(self.req("GET", p)[0], 404, p)
        self.assertEqual(self.post(f"{self.A}/img/{i}/0")[0], 404)

    def test_media_whitelist_and_size(self):
        for ts, media, data, want in (("a3", "image/svg+xml", PNG, None), ("a4", "image/png", base64.b64encode(b"x" * (10 * 1024 * 1024 + 8)).decode(), 413)):
            o = json.loads(json.dumps(self.shot))
            o["timestamp"] = ts
            blk = o["message"]["content"][0]["content"][0]["source"]
            blk["media_type"], blk["data"] = media, data
            with open(self.af, "a") as fh:
                fh.write(json.dumps(o) + "\n")
            ms = json.loads(self.req("GET", self.A + "/m")[1])["msgs"]
            m = ms[-1]
            if want is None:
                self.assertEqual(len(ms), 2)  # svg 不在白名单：不出缩略图，也不多出一条消息
            else:
                self.assertEqual(self.req("GET", f'{self.A}/img/{m["id"]}/0')[0], 413)


class TestUiStructure(unittest.TestCase):
    def test_question_area_not_clipped_at_20vh(self):
        self.assertNotIn("max-height:20vh", mirror_ui_appr.APPR_CSS)
        self.assertIn("max-height:30vh;overflow-y:auto", mirror_ui_appr.APPR_CSS)  # 方案 A：命令块最高 30vh，可滚动
        self.assertIn(".ab.pri{background:var(--acc)", mirror_ui_appr.APPR_CSS)  # 第一项黑底大按钮

    def test_mobile_single_row_bar_and_menu_entries(self):
        self.assertIn("margin-top:-47px", mirror_ui_ctl.CTL_CSS)
        self.assertNotIn(".nav", mirror_ui_ctl.CTL_CSS)  # 跳转链接统一走 mirror_nav

    def test_touch_keyboard_hide_resets_viewport_without_reload(self):
        js = mirror_ui_ctl.CTL_JS  # iPad Safari「添加到主屏」standalone 下键盘收起后视口不复位、点按错位
        self.assertNotIn("location.reload()", js)  # 不再整页刷新：输入框里可能是没发的草稿
        unkb = js[js.index("function unkb(){"):js.index("if(vv){vv.addEventListener")]
        self.assertNotIn("px", unkb)  # 收起不设像素高度
        self.assertIn('vv.addEventListener("resize",fit);vv.addEventListener("scroll",fit)', js)  # vv 绑 resize+scroll（弹起时 iOS 滚 vv，fit 要跟更新 body.top）
        self.assertIn('if(vv&&matchMedia("(pointer:coarse)").matches){', js)  # focusout 处理在触屏判断内
        self.assertIn('document.addEventListener("focusout"', js[js.index("(pointer:coarse)"):])

    def test_touch_keyboard_fits_only_when_editable_focused(self):
        js = mirror_ui_ctl.CTL_JS
        fit = js[js.index("function fit(){"):js.index("function unkb(){")]
        self.assertIn("/^(TEXTAREA|INPUT)$/.test(a.tagName)", fit)  # 只有聚焦输入框才算键盘弹起，避免双指缩放误判
        self.assertIn('kb=!!(vv&&ed&&(vv.scale||1)<1.2&&window.innerHeight-vv.height>120)', fit)

    def test_touch_keyboard_behavior(self):
        # node 真跑键盘段：弹起贴键盘 → 收起后（vv 卡旧值且不再发 resize）body 清空、位置复原；非聚焦缩放不进 kb
        seg = mirror_ui_ctl.CTL_JS
        seg = seg[seg.index("var vv=window.visualViewport;"):]
        return self.run_node(seg)

    def run_node(self, seg):
        import json, subprocess, shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 node")
        harness = NODE_HARNESS.replace("__SEG__", json.dumps(seg))
        r = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["kbAfterFit"], True, "聚焦输入框+视口变矮应弹起贴键盘")
        self.assertEqual(out["height"], "480px", "弹起时 body 高等于 vv 高")
        self.assertEqual(out.get("limit"), "192px")
        self.assertEqual(out.get("revealed"), 2)
        self.assertEqual(out["draftFits"], 1)
        self.assertTrue(out["restored"])
        self.assertEqual(out["rotateFits"], 2)
        self.assertEqual(out["afterHideHeight"], "", "收起后 body 高度交回 CSS，不残留像素")
        self.assertEqual(out["afterHideTop"], "", "收起后 body top 清空")
        self.assertEqual(out["afterHideKb"], False, "收起后 class kb 移除")
        self.assertEqual(out["afterHideScrollY"], 0, "收起后滚回顶部")
        self.assertEqual(out["scaleKb"], False, "非聚焦时视口变矮不进 kb")
        self.assertEqual(out["scrollBound"], 1, "vv 要绑 scroll")
        self.assertEqual(out["scrollTop"], "120px", "弹起时 vv 滚动要跟着更新 body.top")
        self.assertEqual(out["pinchKb"], False, "双指放大(vv.scale=2)不是键盘，不进 kb")
        self.assertEqual(out["pinchHeight"], "", "双指放大不改 body 高度")
        self.assertEqual(out["switchKb"], True, "输入框 A→B 切换时不该 unkb")
        self.assertEqual(out["switchHeight"], "480px", "输入框切换时 body 仍贴键盘")


if __name__ == "__main__":
    unittest.main()
