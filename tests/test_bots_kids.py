"""总管页「手下的会话」：归组、一句话、卡住、进度这些数据，以及点过去、催一下、看过收走这些操作；这里不答题。设 BOTS_SHOTS=目录 会顺手存截图。"""
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import test_bots_browser as browser
from tests.test_bots_plugin import BOSS, TASK, Base
from tower_app.features.web.chat import mirror_send_receipts as receipt, mirror_sessions, mirror_ui_railsec
from tower_app.features.web.core import mirror_nav, mirror_ui_ask
from tower_app.features.web.core.ui_theme import TOKENS
from tower_plugins.bots import kids, mention, sidebar, snapshot

ASKS = {"turn": "t1", "asks": [{"key": "a", "n": 1, "text": "你拍 `首页`样式：去外框（建议）/保留外框", "notes": []}, {"key": "b", "n": 2, "text": "你做：刷新页面", "notes": []}]}


class KidsDataTest(Base):
    def setUp(self):
        super().setUp()
        self.now = time.time()
        self.replies = {"hub.questions": {}}
        self.enterContext(mock.patch.object(kids.plugins, "ask", lambda name, *_, default=None, **__: self.replies.get(name, default)))

    def extra(self, item=None, **pane):
        return kids.extra({**TASK, "status": "空闲", **pane}, {"state": "idle", "mt": self.now - 120, "mine": [], **(item or {})}, self.now)

    def note(self, text):
        with mock.patch.object(kids, "said", return_value="它说的"):
            self.replies["hub.questions"] = {"turn": "t", "asks": [{"text": text}]}
            return self.extra()["note"]

    def test_waiting_row_says_what_for(self):
        self.assertEqual(self.extra({"mine": [{"raw": "你拍 甲/乙"}]})["group"], "done")  # 刚回过它：旧的状态文件还写着在等，不算
        self.replies["hub.questions"] = ASKS
        got = self.extra()
        self.assertEqual((got["group"], got["note"], got["mins"]), ("ask", "2 件 · 首页样式", 2))  # 不带选项：答题在输入框上方
        self.assertEqual(self.extra(status="在跑")["group"], "run")
        self.assertEqual(self.note("你做：刷新页面"), "要你做：刷新页面")

    def test_without_the_answer_plugin_waiting_still_shows(self):
        del self.replies["hub.questions"]
        got = self.extra({"mine": [{"raw": "你拍 首页：甲/乙"}]})
        self.assertEqual((got["group"], got["note"]), ("ask", "首页"))
        self.assertEqual(self.extra()["group"], "done")

    def test_prompt_of_its_own_or_of_a_child(self):
        got = self.extra({"state": "blocked"}, status="等确认")
        self.assertEqual((got["group"], got["note"]), ("ask", "弹了选择框，要进会话里点"))
        self.assertEqual(self.extra({"state": "blocked"})["note"], "它派的会话弹了选择框")
        self.replies["hub.questions"] = ASKS
        self.assertEqual(self.extra({"state": "blocked"})["note"], "2 件 · 首页样式")  # 手下的会话弹了框，它自己问的事照样写

    def test_stuck_is_an_error_or_a_long_silence(self):
        self.assertEqual(self.extra({"stuck": "API Error: 500"})["note"], "接口报错，停住了")
        self.assertEqual(self.extra({"mt": self.now - 29 * 60}, status="在跑")["group"], "run")
        got = self.extra({"mt": self.now - 31 * 60}, status="在跑")
        self.assertEqual((got["group"], got["note"]), ("stuck", "31 分钟没动静"))
        self.assertEqual(self.extra({"mt": self.now - 9000})["group"], "done")  # 停着的会话安静多久都不算卡
        self.assertEqual(self.extra(sleeping=True)["group"], "sleep")

    def test_running_shows_what_it_is_doing(self):
        self.replies["task.read"] = {"goals": [{"title": "查原因", "done_at": "x"}, {"title": "修登录", "doing": True}, {"title": "上线"}]}
        got = self.extra(status="在跑")
        self.assertEqual((got["note"], got["plan"]), ("修登录", "1/3"))

    def test_note_is_one_clean_line(self):
        for text, want in (("**已上线，刷新就能用。**\n\n- **已做**：改了", "已上线，刷新就能用"), ("收到：〔等你〕第1条「颜色」：蓝色\n\nAWAITING: 无", ""),
                           ("## 结论\n- 好了", "好了"), ("## 全部通过", "全部通过"), ("3.5 秒降到 1 秒", "3.5 秒降到 1 秒"), ("2. 第二步好了", "第二步好了"), ("**结论：`AWAITING:` 不再漏。**\n\nAWAITING: 无", "结论：AWAITING: 不再漏"),
                           ("```bash\nls\n```\n跑完了", "跑完了"), ("```text\n没收尾的代码", ""), ("```npm test``` 过了\n\n可以合", "npm test 过了"), ("````md\n```\nx\n```\n````\n写好了", "写好了"), ("```sh\r\nls\r\n```\r\n跑完了", "跑完了"), ("| 表 |\n|---|\n看完了", "看完了"), ("在跑测试。等它完", "在跑测试"), ("AWAITING:\n1. 你拍 甲/乙", ""), ("", "")):
            self.assertEqual(kids.brief(text), want, text)
        self.assertEqual(len(kids.brief("长" * 300)), 80)

    def test_note_is_its_own_words_not_what_was_said_to_it(self):
        """别人派给它的话、系统通知都不能当成它的进度；记录没变不重读，读坏了也不连累别的行。"""
        path = self.tmp / "s.jsonl"
        row = lambda role, text: json.dumps({"type": role, "message": {"role": role, "content": [{"type": "text", "text": text}]}}) + "\n"
        path.write_text(row("assistant", "登录修好了。还剩上线") + row("user", "把右栏去掉"))
        kids._said.clear()
        with mock.patch.object(kids.sess, "transcript_path", return_value=str(path)), mock.patch.object(kids.sess, "_tail_lines", wraps=kids.sess._tail_lines) as read:
            self.assertEqual([self.extra(status="在跑")["note"], self.extra()["note"]], ["登录修好了"] * 2)
            self.assertEqual(read.call_count, 1)
        path.write_text(row("assistant", "早先说的") + json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "长" * 90000}]}}, ensure_ascii=False) + "\n")
        with mock.patch.object(kids.sess, "transcript_path", return_value=str(path)):  # 末尾全是工具输出：再往前找一次
            self.assertEqual(self.extra()["note"], "早先说的")
        with mock.patch.object(kids.sess, "transcript_path", return_value="opencode:abc"), mock.patch.object(kids.ai, "owner", return_value="opencode"), \
                mock.patch.object(kids.sess, "messages", return_value=[("ai", "", "库里读到的", "")]), mock.patch.object(kids.fail_log, "note") as logged:  # 记录不在普通文件里的工具
            self.assertEqual(self.extra()["note"], "库里读到的")
            logged.assert_not_called()
        with mock.patch.object(kids.sess, "transcript_path", side_effect=ValueError("坏了")), mock.patch.object(kids.fail_log, "note") as logged:
            self.assertEqual((self.extra()["group"], self.extra()["note"]), ("done", ""))
            logged.assert_called()

    def test_page_gets_it_and_summary_has_no_system_notice(self):
        path = self.tmp / "t.jsonl"
        said = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "登录修好了"}]}}
        path.write_text("".join(json.dumps(x) + "\n" for x in (said, {"type": "attachment", "attachment": {"type": "compact_file_reference", "displayPath": "../x.md"}})))
        self.assertEqual(mirror_sessions._last(str(path)), "登录修好了")
        groups = [("T", [BOSS, {**TASK, "status": "空闲"}])]
        with mock.patch.object(snapshot, "snapshot", return_value=snapshot.snapshot(groups=groups)):
            row = mention.mentions_for("w1:p1")["tasks"][0]
        self.assertEqual((row["group"], row["can_send"], row["key"]), ("done", True, receipt.identity(TASK)))  # 催它时按这个身份核对


def kid(pid, name, group, **more):
    return {"id": pid, "name": name, "state": "idle", "waiting": group == "ask", "urgent": False, "summary": "", "group": group, "note": "", "plan": "",
            "mins": 3, "mt": int(time.time()) - 180, "key": "key-" + pid, "can_send": True, "ago": "3 分钟前", **more}


TASKS = [kid("w1:p21", "#A 外观优化", "ask", mins=12, note="2 件 · 首页样式"), kid("w1:p22", "#P <b>产品研究", "ask", mins=5, note="要你做：刷新页面"),
         kid("w1:p23", "#T 选择框", "ask", mins=1, can_send=False, note="弹了选择框，要进会话里点"),
         kid("w1:p24", "#G 机器人方案", "stuck", note="40 分钟没动静", mins=40),
         kid("w1:p25", "#M 开源整理", "run", note="正在跑测试", plan="4/7", mins=8), kid("w1:p26", "#J 接单分析", "run", note="在读一份名字特别特别长长到一行肯定放不下的需求文档", mins=0),
         kid("w1:p27", "#H 论文完善", "done", note="第三章改完，已存好"),
         kid("w1:p28", "#K 上周的", "done", mt=1000, ago="9 天前"), kid("w1:p29", "#L 桌面壳", "sleep", can_send=False)]

STUB = r"""
var P="w1:p1",sl=document.getElementById("sidelist"),c=document.getElementById("chat"),hooks=[],mounts=[],stick=true,RT="work",__tnSleep=0,f=null,t=null;
var $=function(i){return document.getElementById(i)},esc=function(s){return String(s==null?"":s).replace(/[&<>"]/g,function(x){return"&#"+x.charCodeAt(0)+";"})};
function go(u){}function poll(){}function loadUntil(i,f){f(null)}function codexTabs(){return""}function RAIL(){return matchMedia("(min-width:1100px)").matches}
var CXHTML="",GOALH='<div class="gc"><input class="art-q"><p>核对昨晚测试</p></div>',ARTS=[],RP=false,RD1=true,RAIL_EXT={ime:false,railHtml:function(){return'<p>main</p>'}};
window.tnSide={session:function(){return""},open:function(u,n){LOG.push("side "+decodeURIComponent(u))},close:function(){}};
document.addEventListener("keydown",function(e){LOG.push("key "+e.key)});
"""

DRIVER = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
import fs from 'node:fs';
const html = fs.readFileSync(process.argv[2], 'utf8'), { feed, mentions } = JSON.parse(fs.readFileSync(process.argv[3], 'utf8')), shots = process.argv[4];
const browser = await loadPlaywright().chromium.launch({ executablePath: resolveShell().shell }), out = {};
try {
  await Promise.all([[390, 'light'], [390, 'dark'], [1280, 'light'], [1280, 'dark']].map(async ([width, theme]) => {
    const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme: theme }), sends = [], seen = out[width + theme] = { errors: [], sends };
    page.setDefaultTimeout(15000); page.on('pageerror', e => seen.errors.push(e.message)); await page.clock.install();
    let now = structuredClone(mentions), reply = [202, {}];
    await page.route('**/*', async r => {
      const q = r.request(), path = decodeURIComponent(new URL(q.url()).pathname), json = o => r.fulfill({ contentType: 'application/json', body: JSON.stringify(o) });
      if (path === '/bots/m') return json(feed);
      if (path === '/bots/mentions') return json(now);
      if (path.endsWith('/send')) { const h = q.headers(); sends.push([path, q.postDataJSON(), h['x-board-token'], h['x-send-identity']]); const [status, body] = reply; return r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }); }
      return r.fulfill({ contentType: 'text/html', body: html });
    });
    await page.goto('http://tower.test/s/w1:p1'); await page.evaluate(x => { document.documentElement.dataset.theme = x; }, theme);
    const phone = width < 900, root = phone ? '#kd-sheet' : '#rail', $ = (s, o) => page.locator(`${root} ${s}`, o), texts = s => $(s).allInnerTexts(), log = () => page.evaluate(() => LOG.splice(0));
    const refresh = async () => { const got = page.waitForResponse(/mentions/); await page.clock.runFor(15000); await (await got).finished(); await page.waitForTimeout(60); };
    const shot = async n => { if (shots) await page.screenshot({ path: `${shots}/手下-${n}-${width}-${theme}.png` }); };
    try {
      if (phone) { await page.locator('.kd-mi').waitFor({ state: 'attached' }); await page.waitForFunction(() => !document.querySelector('.kd-mi').hidden); seen.entry = await page.locator('.kd-mi').textContent(); await page.locator('details.menu>summary').click(); await page.click('.kd-mi'); }
      await $('.kd').waitFor(); await shot('忙');
      seen.pills = await texts('.kd-n'); seen.ask = await $('.kd-r:has(.w)').evaluateAll(x => x.map(r => [r.querySelector('.nm').textContent, r.querySelector('.sm').textContent, r.querySelector('.kd-end').textContent, r.dataset.kd]));
      seen.answer = await $('.kd :is(input, textarea, form)').count(); seen.acts = [...new Set(await $('[data-kd]').evaluateAll(x => x.map(b => b.dataset.kd)))].sort();
      seen.x = !phone || await page.evaluate(() => document.querySelector('#kd-sheet [data-bt-shut] svg').getBoundingClientRect().width > 10);
      seen.small = await page.evaluate(([r, min]) => [...document.querySelectorAll(r + ' .kd button')].filter(b => b.offsetParent && b.getBoundingClientRect().height < min).map(b => b.textContent), [root, phone ? 40 : 24]);
      seen.wide = await page.evaluate(r => [...document.querySelectorAll(r + ',' + r + ' .kd')].some(x => x.scrollWidth > x.clientWidth + 1), root);
      if (!phone) seen.tall = await page.evaluate(() => { const h = s => document.querySelector(s).getBoundingClientRect(); return [h('[data-sec=kids]').height <= h('#rail').height * .67, h('[data-sec=git]').bottom <= h('#rail').bottom + 1]; });

      // 催不动要说原因、能再催；催成了按钮变灰
      reply = [409, { error: '它刚好在忙' }]; await $('[data-kd=push]').click(); await $('.kd-stk .sm', { hasText: '没催成' }).waitFor(); seen.fail = await texts('.kd-stk .sm'); await shot('没催成'); reply = [202, {}];
      await $('[data-kd=push]').click(); for (let i = 0; i < 200 && sends.length < 2; i++) await page.waitForTimeout(25); seen.push = [sends.splice(0).map(x => [x[0], x[3]]), await $('[data-kd=push]').isDisabled()];
      seen.done = (await texts('.kd')).join().includes('#H 论文完善'); await $('[data-kd=seen]').click(); seen.gone = !(await texts('.kd')).join().includes('#H 论文完善');
      seen.fold = await $('.kd-zz').innerText(); await $('.kd-zz').click(); seen.folded = await texts('.kd-zl .nm'); await shot('展开休眠');
      if (!phone) { await $('.art-q').focus(); now.tasks[4].note = '换了一件'; await refresh(); await $('.kd', { hasText: '换了一件' }).waitFor(); seen.stay = await page.evaluate(() => document.activeElement.className); seen.fresh = (await texts('.kd')).join().includes('换了一件'); }
      await log(); await $('[data-kd=go]').first().click(); seen.side = await log(); if (phone) { seen.shut = !(await page.locator('#kd-sheet').isVisible()); await page.locator('details.menu>summary').click(); await page.click('.kd-mi'); }
      now.tasks = [{ ...structuredClone(mentions.tasks[0]), group: 'done' }]; await refresh(); await $('.kd-none').waitFor(); seen.calm = await texts('.kd-none'); await shot('没事');
    } catch (e) { seen.stuck = Object.keys(seen).pop() + ' 之后：' + String(e).slice(0, 300) + (await page.locator('.kd').last().innerText().catch(() => '')); await shot('卡住'); }
    await page.close();
  }));
} finally { await browser.close(); }
console.log(JSON.stringify(out));
""".replace("__SHELL__", (browser.ROOT / "tests/tools/playwright_shell.mjs").as_uri())


def page_html():
    from tower_app.features.web.chat import mirror_ui_diff
    src = mirror_ui_diff.DIFF_JS
    shell = src[src.index("function swapHtml"):src.index("function loadFiles")]
    css = ("*{box-sizing:border-box}body{display:flex;margin:0;height:100vh;font:15px var(--sans);background:var(--bg);color:var(--fg)}#main{flex:1;min-width:0}#sidelist{display:none}.rail{width:340px;padding:8px}"
           "@media(max-width:1099px){.rail{display:none}}.head{display:flex}.head .pop{position:absolute;right:0}.head .mi{min-height:44px}[hidden]{display:none!important}")
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<style>{TOKENS}{mirror_nav.CSS}{mirror_ui_railsec.RAILSEC_CSS}{sidebar.chat_css()}{css}</style></head><body data-csrf="tok-1"><div id="sidelist"></div>'
            f'<div id="main"><div class="head"><b class="nm">巡检助手</b><details class="menu"><summary>更多</summary><div class="pop">{sidebar.side_ui.menu_item({}, "t")}</div></details></div>'
            f'<div class="chat" id="chat"></div><form id="say" data-tok="tok-say"><textarea id="txt"></textarea></form></div><div class="rail" id="rail"></div>'
            f'<script>window.LOG=[];(function(){{{STUB}{mirror_ui_ask.JS}{browser.LT_JS}{mirror_ui_railsec.RAILSEC_JS}{shell}mounts=[];hooks=[];{sidebar.chat_js()}mounts.forEach(function(f){{f()}})}})()</script></body></html>')


class KidsBrowserTest(unittest.TestCase):
    maxDiff = None

    def test_progress_on_the_boss_page(self):
        data = {"feed": {**browser.FEED}, "mentions": {**browser.MENTIONS, "tasks": TASKS}}
        with tempfile.TemporaryDirectory() as tmp:
            files = {"drive.mjs": DRIVER, "page.html": page_html(), "data.json": json.dumps(data)}
            for name, text in files.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            done = subprocess.run(["node", *(str(Path(tmp) / n) for n in files), os.environ.get("BOTS_SHOTS", "")], capture_output=True, text=True, timeout=110)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        for size, seen in json.loads(done.stdout).items():
            with self.subTest(size=size):
                self.assertEqual((seen["errors"], seen.get("stuck")), ([], None))
                if size.startswith("390"):
                    self.assertEqual((seen["entry"], seen["shut"]), ("手下的会话 · 3 个等你", True))
                else:
                    self.assertEqual(seen["tall"], [True, True])  # 最高占三分之二，下面两块一直看得到
                self.assertTrue(seen["x"])
                self.assertEqual((seen["pills"], seen["small"], seen["wide"]), (["3 等你", "1 卡住"], [], False))
                self.assertEqual(seen["ask"], [["#A 外观优化", "2 件 · 首页样式", "等了 12 分钟", "go"], ["#P <b>产品研究", "要你做：刷新页面", "等了 5 分钟", "go"],
                                               ["#T 选择框", "弹了选择框，要进会话里点", "等了 1 分钟", "go"]])
                self.assertEqual((seen["answer"], seen["acts"]), (0, ["fold", "go", "push", "seen"]))  # 这里不答题：没有选项、没有输入框
                self.assertEqual(len(seen["fail"]), 1)
                self.assertIn("没催成：", seen["fail"][0])
                self.assertEqual(seen["push"], [[["/s/w1:p24/send", "key-w1:p24"]] * 2, True])
                self.assertEqual((seen["done"], seen["gone"]), (True, True))
                self.assertEqual((seen["fold"].strip(), seen["folded"]), ("2 个闲着、1 个休眠", ["#H 论文完善", "#K 上周的", "#L 桌面壳"]))
                self.assertEqual(seen["side"], ["side /s/w1:p21?embed=1"])
                self.assertEqual((seen.get("stay", "art-q"), seen.get("fresh", True)), ("art-q", True))
                self.assertEqual(seen["calm"], ["没人等你"])


if __name__ == "__main__":
    unittest.main()
