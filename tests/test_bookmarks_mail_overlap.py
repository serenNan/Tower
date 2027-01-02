"""来信条悬停时，书签浮钮不能压住「右侧展开 / 已展开」、箭头和别的字。真浏览器逐条悬停量位置。"""
import json
import unittest

from tests import test_mirror_nav_perf as nav_perf
from tests.test_bots_browser import mail
from tower_app.features.web.chat import mirror_sessions_ui as ui
from tower_app.features.web.core.ui_theme import TOKENS
from tower_plugins.bookmarks import ui as bookmarks
from tower_plugins.bots import peers

FOOT = '<div class="bm-foot"><span class="bm-tag" hidden></span><button type="button" class="bm-b">' + bookmarks.BM_SVG + "</button></div>"


def row(key, *cls, bot=True, opened=False, button="右侧展开"):
    """真的来信条，加上书签脚本补的那块；bot=True 再加机器人页补的标记和按钮。"""
    html = mail(key, "w1:p2", "#2 甲线", "这封信的正文写得长一点，长到一行放不下，后面要省略掉才行，看看会不会和右边的按钮挤在一起，再补几个字")
    html = html[:html.rindex("</div>")] + FOOT + "</div>"
    if bot:
        cls = ("bt-pm", *cls)
        html = html.replace("</summary>", f'<button type="button" class="bt-o"><svg viewBox="0 0 24 24"></svg>{button}</button></summary>')
    html = html.replace("b peer pline", " ".join(("b peer pline", *cls)))
    return html.replace("<details", "<details open") if opened else html


ROWS = {"m1": row("m1"), "m2": row("m2", "on", button="已展开"), "m3": row("m3", opened=True), "m4": row("m4", "bm-on"),
        "m5": row("m5", bot=False), "m6": row("m6", bot=False, opened=True), "m7": row("m7", "bm-on", bot=False)}
PAGE = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>' + TOKENS + ui.CSS + peers.CSS + bookmarks.CSS
        + '</style><body><div class="chat" id="chat" style="height:auto;padding:20px">' + "".join(ROWS.values()) + "</div></body>")
MEASURE = """const out={};for(const theme of ['light','dark']){await page.evaluate(t=>{document.documentElement.dataset.theme=t},theme);
for(const id of IDS){const s=page.locator(`[data-id=${id}] summary`);await s.hover({position:{x:200,y:12}});await page.waitForTimeout(180);
out[theme+id]=await page.evaluate(id=>{const b=document.querySelector(`[data-id=${id}]`),k=b.querySelector('.bm-b'),r=k.getBoundingClientRect(),seen=r.width>0&&getComputedStyle(k).opacity>0.05;
const hit=(a,c)=>a.left<c.right-.5&&c.left<a.right-.5&&a.top<c.bottom-.5&&c.top<a.bottom-.5,s=b.querySelector('summary').getBoundingClientRect(),o=b.querySelector('.bt-o'),q=o&&o.getBoundingClientRect();
const parts=[...b.querySelectorAll('.bt-o,.who,.ps,.pt')].filter(e=>e.offsetWidth&&getComputedStyle(e).visibility!=='hidden').filter(e=>seen&&hit(r,e.getBoundingClientRect())).map(e=>e.className);
if(seen&&hit(r,{left:s.right-22,right:s.right,top:s.top,bottom:s.bottom}))parts.push('箭头');
const free=!q||[.08,.5,.92].every(x=>{const e=document.elementFromPoint(q.left+q.width*x,q.top+q.height/2);return e&&!!e.closest('.bt-o')});
return {seen,parts,free}},id)}}return out""".replace("IDS", json.dumps(list(ROWS)))


class MailRowOverlapTest(unittest.TestCase):
    def check(self, phone):
        got = nav_perf.PerfDockLayoutTest.run_browser(self, MEASURE, {"width": 390 if phone else 1000, "height": 900}, PAGE, phone=phone)
        for key, one in got.items():
            self.assertEqual((one["parts"], one["free"]), ([], True), key)
            if key[-2:] in ("m1", "m2", "m3", "m4"):
                self.assertFalse(one["seen"], key)  # 机器人页的来信条一律不放书签钮
        return got

    def test_desktop_hover(self):
        got = self.check(False)
        self.assertTrue(all(got[t + k]["seen"] for t in ("light", "dark") for k in ("m5", "m6", "m7")), "普通来信条照旧能收藏")

    def test_phone(self):
        self.check(True)


if __name__ == "__main__":
    unittest.main()
