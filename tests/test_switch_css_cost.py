"""切会话时整页样式只该算一遍：会话页容器的状态由脚本挂类名，样式不用 :has() 往里找。

`.main:has(…) .x` 这种写法，里面任何一处变动都要把整块重算；切一次会话要变几十处，实测慢一倍多。
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_mirror_ui_appr import DOM
from tower_app.features.web.chat import mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_ui_appr import APPR_JS
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
PAGE = """<!doctype html><meta charset="utf-8"><style>__CSS__</style><body><div class="wrap"><div class="main" id="main"><div class="cw"><div class="chat" id="chat">
<div class="tpw">卡片</div></div><button class="latest" style="display:block">最新</button><div class="qj"><button>问</button></div></div><div class="appr" id="appr"></div></div></div></body>"""
DRIVER = r"""
import { resolveShell, loadPlaywright } from "__SHELL__";
import fs from "node:fs";
const { chromium } = await loadPlaywright();
const browser = await chromium.launch({ executablePath: resolveShell().shell });
const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
await page.setContent(fs.readFileSync(process.argv[2], "utf8"));
const out = await page.evaluate(() => {
  const $ = s => document.querySelector(s), main = $(".main"), cw = $(".cw"), o = {};
  const see = (name, cls, mcls = "", body = "") => { cw.className = "cw " + cls; main.className = "main " + mcls; document.body.className = body;
    o[name] = [getComputedStyle(cw).paddingBottom, getComputedStyle($(".chat")).paddingBottom, getComputedStyle($(".latest")).display, getComputedStyle($(".qj")).display, getComputedStyle($(".latest")).visibility] };
  see("plain", ""); see("buttons", "qj-in"); see("typing", "qj-in", "", "kb"); see("rail", "lw qj-in"); see("railLatest", "lw qj-in lat-on");
  see("approve", "qj-in", "appr-on"); see("topOpen", "", "qtop-on");
  $(".tpw").hidden = true; see("noCard", "qj-in"); see("noCardRail", "lw qj-in"); return o });
console.log(JSON.stringify(out));
await browser.close();
"""


def selectors(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [s for head in re.findall(r"([^{}]+)\{", css) if not head.strip().startswith("@") for s in split(head, ",")]


def split(text, seps):
    """按最外层的分隔符切开，括号里的不算。"""
    out, depth, cur = [], 0, ""
    for ch in text:
        depth += ch in "([" or -(ch in ")]")
        if not depth and ch in seps:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return [x for x in out + [cur.strip()] if x]


KEPT = {"body.kb .wrap>.side+.main:has(.say.multi)"}  # 只在平板横屏打字时用


def costly(css):
    """会话页容器带着 :has() 往自己里面找；只看后面兄弟的（~、+）不算。"""
    box = re.compile(r"(?:#main|\.main|\.cw)(?![\w-])")
    return [s for s in selectors(css) if s not in KEPT and any(re.search(r":has\((?!\s*[~+])", part) and box.search(re.sub(r"\(.*\)", "", part)) for part in split(s, " >+~"))]


class SwitchCssCost(unittest.TestCase):
    def test_containers_do_not_search_their_children(self):
        self.assertEqual(costly(ui.page_css()), [])

    def test_guard_catches_the_old_ways(self):
        for old in ("body:not(.kb) .main:not(:has(.appr:not(:empty))) .cw:has(>.qj){a:b}", ".main:has(.appr:not(:empty)) .latest{a:b}", ".cw:not(.lw):has(>.qj)>.chat{a:b}",
                    "@media (min-width:1px){.main:has(.cp-top .qnav-open) .cw>.latest{a:b}}", ".cw:has(>.qj){a:b}", ".main:has(.appr:not(:empty)){a:b}"):
            self.assertEqual(len(costly(old)), 1, old)
        self.assertEqual(costly(".chat:has(>.tpw){a:b}.main.railon .cw{a:b}.cw:has(~.say.multi){a:b}"), [])

    @unittest.skipUnless(NODE, "没有 node")
    def test_each_state_looks_as_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "d.mjs").write_text(DRIVER.replace("__SHELL__", (ROOT / "tests/tools/playwright_shell.mjs").as_uri()), encoding="utf-8")
            (Path(tmp) / "p.html").write_text(PAGE.replace("__CSS__", ui.page_css()), encoding="utf-8")
            done = subprocess.run([NODE, str(Path(tmp) / "d.mjs"), str(Path(tmp) / "p.html")], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        got = {k: v[0] for k, v in json.loads(done.stdout).items()}
        full = json.loads(done.stdout)
        self.assertEqual(got, {"plain": "0px", "buttons": "48px", "typing": "0px", "rail": "0px", "railLatest": "48px", "approve": "0px", "topOpen": "0px", "noCard": "48px", "noCardRail": "0px"})
        self.assertEqual((full["noCard"][1], full["noCardRail"][1] == "8px"), ("8px", False))
        self.assertEqual(full["approve"][1:4], ["14px", "none", "none"])  # 要批准时两组按钮都收起，卡片底下也不留带
        self.assertEqual((full["buttons"][2], full["topOpen"][4], full["plain"][4]), ("block", "hidden", "visible"))

    @unittest.skipUnless(NODE, "没有 node")
    def test_approval_card_marks_the_page(self):
        script = DOM.replace("function $(id){return null}", 'var on=[],page={classList:{toggle:function(k,v){on.push([k,v])}}};function $(id){return id==="main"?page:null}')
        script += EXT_JS + APPR_JS + ';ap=element();appr({q:"去哪",msg:"等",opts:[]});appr({q:"去哪",msg:"等",opts:[]});appr(null);mounts.forEach(function(f){try{f()}catch(e){}});console.log(JSON.stringify(on))'
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertEqual(json.loads(done.stdout), [["appr-on", True], ["appr-on", False], ["appr-on", False]])  # 没变不重复挂；换会话先摘掉

    @unittest.skipUnless(NODE, "没有 node")
    def test_latest_button_marks_its_column(self):
        js = ui.page_js()
        start = js.index("function sync(){")
        script = ('var far=0,unseen=0,on=[],c={closest:function(){return null}},btn={style:{},parentNode:{classList:{toggle:function(k,v){on.push([k,v])}}}};'
                  'function gap(){return far}function label(){}' + js[start:js.index("\n", start)] + ';sync();far=500;sync();var shown=btn.style.display;far=3;sync();console.log(JSON.stringify([on,shown,btn.style.display]))')
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertEqual(json.loads(done.stdout), [[["lat-on", False], ["lat-on", True], ["lat-on", False]], "block", "none"])


if __name__ == "__main__":
    unittest.main()
