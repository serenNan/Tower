"""工具块展开/收起状态按会话分开存：同一个 data-k 在 A 会话展开，不影响 B 会话。执行真实 TOOLS_JS 的 tget/tset/tapply。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms  # noqa: F401  初始化 scripts 导入路径
from tower_app.features.web.chat.mirror_ui_tools import TOOLS_JS

START = TOOLS_JS.index("function tkey(")
END = TOOLS_JS.index("var _restore=restore")
CODE = TOOLS_JS[START:END]


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestToolKey(unittest.TestCase):
    def run_js(self, body):
        src = ('var TK="mirror-tool",P="A",store={};var sessionStorage={getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=v}};'
               + CODE + body)
        r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_open_state_is_per_session(self):
        got = self.run_js('''tset("k1",true);P="B";var inB=tget()[tkey("k1")];P="A";
console.log(JSON.stringify({inB:inB===undefined,inA:tget()[tkey("k1")]}))''')
        self.assertTrue(got["inB"])
        self.assertEqual(got["inA"], 1)

    def test_old_unscoped_key_is_ignored(self):
        got = self.run_js('''store["mirror-tool"]=JSON.stringify({k1:1});
var el={dataset:{k:"k1"},classList:{toggle(a,b){this.v=b}}};tapply({querySelectorAll:()=>[el]});
console.log(JSON.stringify({v:el.classList.v===undefined}))''')
        self.assertTrue(got["v"])


if __name__ == "__main__":
    unittest.main()
