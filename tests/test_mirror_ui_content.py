"""执行真实完整内容分页JS；不启动浏览器，不访问网络。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms
from tower_app.features.web.chat.mirror_ui_content import CONTENT_JS


@unittest.skipUnless(shutil.which("node"), "需要node")
class TestContent(unittest.TestCase):
    def run_js(self, code):
        setup = "var mounts=[],P='p1',FEED='/s/p1/m',c={},requests=[],queue=[];"
        setup += "function fetch(u){requests.push(u);return Promise.resolve(queue.shift())};"
        result = subprocess.run(["node", "-e", setup + CONTENT_JS + "\n(async()=>{" + code +
                                 ";console.log(JSON.stringify({state,requests}))})()"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_pages_append_exact_text_and_finish(self):
        got = self.run_js("var state={text:'',next:null,eof:false};"
            "queue=[{ok:true,json:async()=>({text:'头<&',next:'page2',eof:false,masked:true,revision:'r'})},"
            "{ok:true,json:async()=>({text:'尾中文',next:null,eof:true,masked:true,revision:'r'})}];"
            "await fullLoad('output','call/1',state,()=>{});await fullLoad('output','call/1',state,()=>{})")
        self.assertEqual(got["state"]["text"], "头<&尾中文")
        self.assertTrue(got["state"]["eof"])
        self.assertIn("ref=call%2F1", got["requests"][0])
        self.assertTrue(got["requests"][1].endswith("&cursor=page2"))

    def test_source_changed_and_missing_are_explicit(self):
        for status, expected in [(409, "来源已变化"), (404, "来源未保存")]:
            with self.subTest(status=status):
                got = self.run_js(f"var state={{text:'已读',next:'p2',eof:false}};queue=[{{ok:false,status:{status}}}];"
                                  "await fullLoad('output','call',state,()=>{})")
                self.assertIn(expected, got["state"]["error"])
                self.assertEqual(got["state"]["text"], "已读")

    def test_old_pane_response_does_not_modify_content(self):
        got = self.run_js("var state={text:'',next:null,eof:false},resolve;"
            "fetch=u=>new Promise(ok=>resolve=ok);var pending=fullLoad('text','id',state,()=>{});"
            "P='p2';resolve({ok:true,json:async()=>({text:'old',eof:true,masked:true,revision:'r'})});await pending")
        self.assertEqual(got["state"]["text"], "")

    def test_real_panel_uses_text_content_and_continuation_button(self):
        got = self.run_js(r'''var state={text:'',next:null,eof:false};
var elements=[];function element(){var el={children:[],dataset:{},textContent:'',append(...xs){this.children.push(...xs)},
appendChild(x){this.children.push(x)},querySelector(s){return this.children.find(x=>s==='pre'?x.tag==='pre':s==='.full-status'?x.className==='full-status':x.dataset.fullNext)},remove(){}};
Object.defineProperty(el,'innerHTML',{set(){throw Error('不能把内容作为HTML渲染')}});return el}
document={createElement(tag){var el=element();el.tag=tag;elements.push(el);return el}};
var owner=element(),panel=fullPanel(owner,'output','id',state);
queue=[{ok:true,json:async()=>({text:'<img onerror=evil()>',eof:true,next:null,masked:true,revision:'r'})}];
await fullLoad('output','id',state,()=>fullPaint(panel,state));
state.rendered=panel.querySelector('pre').textContent;state.hidden=panel.querySelector('[data-full-next]').hidden;
state.label=panel.querySelector('.full-status').textContent''')
        self.assertEqual(got["state"]["rendered"], "<img onerror=evil()>")
        self.assertTrue(got["state"]["hidden"])
        self.assertIn("已到记录结尾", got["state"]["label"])

    def test_repeated_cursor_does_not_duplicate_text(self):
        got = self.run_js("var state={text:'第一页',next:'p2',eof:false};"
            "queue=[{ok:true,json:async()=>({text:'重复',next:'p2',eof:false,masked:true,revision:'r'})}];"
            "await fullLoad('output','id',state,()=>{})")
        self.assertEqual(got["state"]["text"], "第一页")
        self.assertIn("游标没有前进", got["state"]["error"])

    def test_real_server_response_with_masked_false_loads(self):
        """服务端本地展示原文，返回 masked:false（tests/test_mirror_content 钉死）：前端不能把它当成响应不完整。"""
        got = self.run_js("var state={text:'',next:null,eof:false};"
            "queue=[{ok:true,json:async()=>({text:'短消息正文',next:null,eof:true,masked:false,revision:'4f13c37d'})}];"
            "await fullLoad('text','eb3790d790b7',state,()=>{})")
        self.assertEqual(got["state"].get("error"), "")
        self.assertEqual(got["state"]["text"], "短消息正文")
        self.assertTrue(got["state"]["eof"])

    def test_malformed_responses_name_the_missing_part(self):
        for body, expected in [("{next:null,eof:true,revision:'r'}", "没有正文"),
                               ("{text:'x',next:null,revision:'r'}", "版本号或结束标记"),
                               ("{text:'x',next:null,eof:false,revision:'r'}", "游标没有前进")]:
            with self.subTest(expected=expected):
                got = self.run_js("var state={text:'',next:null,eof:false};"
                                  f"queue=[{{ok:true,json:async()=>({body})}}];await fullLoad('text','id',state,()=>{{}})")
                self.assertIn(expected, got["state"]["error"])
                self.assertNotIn("响应不完整", got["state"]["error"])
