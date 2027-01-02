"""输入框长高、收回时对话停在哪：用页面里真实的 grow，在真浏览器里量。"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_chat as chat

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%}.main{display:flex;flex-direction:column;height:100vh}
#chat{flex:1;min-height:0;overflow-y:auto}.b{height:40px}
#say{display:flex;align-items:flex-end}#say.multi{flex-wrap:wrap}
#txt{flex:1;box-sizing:border-box;height:44px;max-height:40vh;resize:none;font:16px/24px sans-serif;padding:10px;border:0}
</style></head><body><div class="main"><div id="chat"></div>
<form id="say"><textarea id="txt" rows="1"></textarea><button type="submit">发</button></form></div><script>
var $=function(i){return document.getElementById(i)},c=$("chat"),f=$("say"),t=$("txt"),esBusy=false,atts=[];
for(var i=0;i<60;i++){var b=document.createElement("div");b.className="b";b.textContent="消息"+i;c.appendChild(b)}
function gap(){return c?c.scrollHeight-c.scrollTop-c.clientHeight:0}
__GROW__
t.addEventListener("input",grow);
/* 苹果内核在收回那一刻把位置顶掉，Chromium 不会：收回时手动顶一下，照样要放回来 */
var fit=growFit;growFit=function(){fit();if(window.push)c.scrollTop-=push};
c.scrollTop=c.scrollHeight;
</script></body></html>"""

DRIVE = r"""
const assert=require("node:assert/strict");const {createRequire}=require("node:module");
const {chromium}=createRequire(__PW__+"/")("playwright");
const painted=p=>p.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(done)))));
const at=p=>p.evaluate(()=>({gap:Math.round(gap()),top:Math.round(c.scrollTop),form:t.clientHeight}));
(async()=>{const browser=await chromium.launch({headless:true,executablePath:__SHELL__});
try{for(const width of [390,1200]){
  const page=await browser.newPage({viewport:{width,height:700}});await page.setContent(__PAGE__);await page.focus("#txt");
  const first=(await at(page)).form;
  for(let i=0;i<14;i++){await page.keyboard.type("字");await page.keyboard.press("Shift+Enter");await painted(page);assert.ok((await at(page)).gap<=1,`${width} 打到第 ${i+1} 行离底 `+(await at(page)).gap)}
  assert.ok((await at(page)).form>first+100,"输入框应已长高");
  for(let i=0;i<20;i++)await page.keyboard.press("Backspace");
  await painted(page);assert.ok((await at(page)).gap<=1,width+" 删字收回后仍在底部");
  // 放回多行原话：不带输入事件，连量两次
  await page.fill("#txt","");await page.evaluate(()=>{window.push=80;t.value="一\n二\n三\n四\n五";grow();grow()});await painted(page);
  assert.ok((await at(page)).gap<=1,width+" 放回原话后离底 "+(await at(page)).gap);
  // 输入框下面多出一行提示：下一次打字就贴回最底部，不留空隙
  await page.evaluate(()=>{f.style.marginBottom="21px"});await painted(page);
  await page.evaluate(()=>{t.value+="字";grow()});await painted(page);
  assert.ok((await at(page)).gap<=1,width+" 多出提示后打字离底 "+(await at(page)).gap);
  // 翻历史：原地不动
  await page.evaluate(()=>{c.scrollTop=300});await painted(page);
  await page.evaluate(()=>{t.value+="\n六";grow()});await painted(page);
  assert.equal((await at(page)).top,300,width+" 翻历史时打字不挪位置");
  // 刚发送：清空时不插手，平滑滚到自己那条不被打断；翻历史时发、在底部发都一样
  for(const from of ["翻历史","底部"]){
    await page.evaluate(from=>{window.push=0;t.value="一\n二\n三\n四";grow();c.scrollTop=from==="底部"?c.scrollHeight:300},from);await painted(page);
    await page.evaluate(()=>{var b=document.createElement("div");b.className="b";b.textContent="我发的";c.appendChild(b);c.scrollTo({top:c.scrollHeight,behavior:"smooth"});t.value="";grow()});
    await page.waitForTimeout(1200);await painted(page);
    assert.ok((await at(page)).gap<=1,`${width} 在${from}发送后离底 `+(await at(page)).gap)}
  // 单行发送：仍是平滑滚过去，不会一下跳到底
  await page.evaluate(()=>{t.value="一";grow();c.scrollTop=c.scrollHeight});await painted(page);
  const left=await page.evaluate(()=>{var b=document.createElement("div");b.className="b";b.textContent="又一条";c.appendChild(b);c.scrollTo({top:c.scrollHeight,behavior:"smooth"});t.value="";grow();return gap()});
  assert.ok(left>1,width+" 单行发送被改成了直接跳到底");
  await page.waitForTimeout(1200);await painted(page);assert.ok((await at(page)).gap<=1,width+" 单行发送后应滚到底");
  await page.close()}
console.log("COMPOSER SCROLL OK")}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});
"""


class ComposerScrollTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_chat_keeps_place_while_composer_resizes(self):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器")
        from tests.test_mirror_nav_perf import ShellUnavailable, cached_shell

        try:
            shell, playwright = cached_shell()
        except ShellUnavailable as exc:
            self.skipTest(f"真浏览器不可用：{exc}")
        js = chat.EXT_JS
        grow = js[js.index("function ready(){"):js.index("function cxUnknown(")]
        code = (DRIVE.replace("__PW__", json.dumps(playwright)).replace("__SHELL__", json.dumps(shell))
                .replace("__PAGE__", json.dumps(PAGE.replace("__GROW__", grow))))
        result = subprocess.run(["node", "-e", code], text=True, capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("COMPOSER SCROLL OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
