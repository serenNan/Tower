"""用户气泡来源前缀胶囊：服务端渲染、真实 transcript 夹具、乐观气泡与服务端同构。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_bubbles as bub
import tower_app.features.web.chat.mirror_ui_chat as chat
import tower_app.features.web.chat.mirror_ui_send_state as send_state
import tower_app.features.web.chat.mirror_md as md
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_srcpill as sp
from tower_app.features.web.core.mirror_transcript import _classify

NODE = shutil.which("node")
# 组长会话 c46ea97c 里真实的用户消息：两行〔等你〕被 Claude Code 包进 <pasted_content> 壳
REAL = ('\n\n<pasted_content id="2bc7">\n〔等你〕第1条「你拍 消息显示三件」：合并并重启（建议）\n'
        '〔等你〕第2条「你拍 之后审过的分支」：直接合并重启（建议）\n</pasted_content id="2bc7">\n')
MIXED = ("〔等你〕第1条「你拍 X」：做\n\n〔任务〕高度比旧值换算\n\n〔引用〕\n> 引文一行\n> 引文二行\n\n这句改一下\n\n主输入框的话，中间〔任务〕不动")


def pill(name):
    return f'<span class="src {sp._CLS[name]}"><i>〔</i>{name}<i>〕</i></span>'


def body(text, role="me"):
    return bub._bubble(role, "", text, "2026-11-19T14:45:24.975Z")[1]


class ServerSideTest(unittest.TestCase):
    def test_mark_only_line_start_and_skips_quotes_and_fences(self):
        self.assertEqual(sp.mark("〔任务〕甲"), "任务甲")
        self.assertEqual(sp.mark("正文〔任务〕中间"), "正文〔任务〕中间")
        self.assertEqual(sp.mark("> 〔引用〕引文里的"), "> 〔引用〕引文里的")
        self.assertEqual(sp.mark("〔别的〕不认"), "〔别的〕不认")
        self.assertEqual(sp.mark("```\n〔任务〕代码里\n```\n〔任务〕外面"), "```\n〔任务〕代码里\n```\n任务外面")

    def test_real_pasted_shell_sample_renders_two_pills(self):
        kind, _, text = _classify("user", REAL)  # 去壳在 transcript 层（main 已有），再认前缀
        self.assertEqual(kind, "me")
        out = body(text)
        self.assertEqual(out.count('class="src '), 2)
        self.assertNotIn("pasted_content", out)
        self.assertIn(pill("等你") + "第1条「你拍 消息显示三件」：合并并重启（建议）<br>" + pill("等你"), out)
        self.assertNotIn("", out)

    def test_quote_block_renders_as_blockquote_after_pill(self):
        out = body(MIXED)
        self.assertIn("<p>" + pill("引用") + "</p><blockquote><p>引文一行<br>引文二行</p></blockquote>", out)
        self.assertIn("<p>" + pill("任务") + "高度比旧值换算</p>", out)
        self.assertIn("主输入框的话，中间〔任务〕不动", out)  # 行中间的不动
        self.assertEqual(out.count('class="src '), 3)

    def test_text_content_keeps_raw_prefix_for_jump_and_preview(self):
        import re
        txt = re.sub(r"<[^>]+>", "", body("〔任务〕甲\n乙"))
        self.assertIn("〔任务〕甲", txt)  # 〔〕只是 display:none，textContent 里还在
        self.assertIn(".src i{display:none}", sp.SRC_CSS)

    def test_user_typed_sentinels_are_stripped_not_rendered_into_attributes(self):
        a, b = chr(0xE000), chr(0xE001)
        self.assertEqual(sp.mark("无前缀" + a + "任务" + b), "无前缀任务")  # 不含〔也要去
        out = body("http://a.com/" + a + "任务" + b + "/x")  # 审核样本：链接里夹哨兵
        self.assertNotIn('class="src ', out)
        inner = out.split('<div class="in">', 1)[1]  # 正文里不留哨兵（data-raw/data-send-text 是原文发送凭据，已转义，不在此列）
        self.assertNotIn(a, inner)
        self.assertNotIn(b, inner)
        self.assertIn('href="http://a.com/任务/x"', inner)
        self.assertNotRegex(out, r'href="[^"]*<span')
        out = body("```话术\n" + a + "任务" + b + "里面\n```\n〔任务〕外面")  # 话术块里夹哨兵
        self.assertEqual(out.count('class="src '), 1)  # 只有真行首前缀成胶囊
        self.assertNotRegex(out, r'data-raw="[^"]*<span')

    def test_only_user_bubbles_and_plain_text_untouched(self):
        self.assertNotIn('class="src ', body("〔任务〕甲", role="ai"))
        self.assertNotIn('class="src ', body("普通一句话"))
        self.assertIn('data-send-text="〔任务〕甲"', body("〔任务〕甲"))  # 发送凭据仍是原文


class WiringTest(unittest.TestCase):
    def test_css_js_bundled_and_optimistic_bubbles_use_srcfill(self):
        self.assertIn(sp.SRC_CSS, ui.CSS)
        self.assertIn(sp.SRC_JS, ui.JS)  # 经 mirror_ui_chat.EXT_JS 并进整页 JS
        self.assertIn(sp.SRC_JS, chat.EXT_JS)
        self.assertIn("srcFill(b.firstChild,v)", open(chat.__file__, encoding="utf-8").read())
        self.assertIn("srcFill(body,r.text)", open(send_state.__file__, encoding="utf-8").read())
        self.assertNotIn("b.firstChild.textContent=v", open(chat.__file__, encoding="utf-8").read())


DOM = r'''
function esc(s){return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")}
function node(tag){return {tag,className:"",children:[],_t:null,appendChild(c){this._t=null;this.children.push(c);return c},
 set textContent(v){this._t=String(v);this.children=[]},get textContent(){return this._t!==null?this._t:this.children.map(x=>x.text!==undefined?x.text:x.textContent).join("")}}}
var document={createElement:node,createTextNode:t=>({text:t})};
function ser(n){if(n.text!==undefined)return esc(n.text);var a=n.className?` class="${n.className}"`:"";if(n.tag==="br")return "<br>";
 return `<${n.tag}${a}>`+(n._t!==null?esc(n._t):n.children.map(ser).join(""))+`</${n.tag}>`}
'''


@unittest.skipUnless(NODE, "需要 node")
class OptimisticBubbleTest(unittest.TestCase):
    def client(self, text):
        src = DOM + sp.SRC_JS + "var el=node('div');srcFill(el,%s);console.log(JSON.stringify([el.children.map(ser).join(''),el.textContent]))" % json.dumps(text)
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def server(self, text):
        return sp.pills(md.render(sp.mark(text), chat=True))

    def test_client_dom_matches_server_html(self):
        _, _, real = _classify("user", REAL)
        for text in (real, MIXED, "〔任务〕单独一条", "〔引用〕\n> 只有引文", "〔等你〕甲\n〔等你〕乙\n\n〔引用〕\n> 引文\n\n批复\n\n主"):
            html_c, _ = self.client(text)
            self.assertEqual(html_c, self.server(text), text)

    def test_no_prefix_stays_plain_text_and_text_content_is_raw(self):
        got = self.client("普通 <b>一句</b>\n> 不是引用")
        self.assertEqual(got[1], "普通 <b>一句</b>\n> 不是引用")  # 无前缀走原来的 textContent，不解析成 HTML/引用
        got = self.client("〔任务〕甲")
        self.assertEqual(got[1], "〔任务〕甲")


if __name__ == "__main__":
    unittest.main()
