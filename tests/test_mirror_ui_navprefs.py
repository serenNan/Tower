"""设置里的「导航」分类：入口键与导航一致、head 里先套用、CSS 按 html 属性排序/隐藏、设置弹层分类版式。拖动和开关靠真浏览器验证。"""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tower_app.features.web.core import mirror_nav as nav, mirror_settings as stg, mirror_ui_navprefs as np

from tests.feature_file import here

ORDER = here(tuple("s steward voice c docs todo issues quota task radar creator orders command".split()))


class NavPrefsTests(unittest.TestCase):
    def test_paths_match_nav_tabs(self):
        self.assertEqual(np.PATHS, tuple(h for h, _, _ in nav.TABS if h != "/"))

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_js_syntax(self):
        for name, src in (("head", np.HEAD), ("ui", np.JS), ("stg", stg.JS)):
            body = "\n".join(re.findall(r"<script>(.*?)</script>", src, re.S))
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / f"{name}.js"
                f.write_text(body, encoding="utf-8")
                r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_head_sanitizes_storage(self):
        body = re.search(r"<script>(.*?)</script>", np.HEAD, re.S)[1]
        js = ("var store={};global.localStorage={getItem:k=>store[k]??null};var root={style:{p:{},setProperty(k,v){this.p[k]=v}},dataset:{}};"
              "global.document={documentElement:root};global.window=global;global.matchMedia=()=>({matches:false});"
              + body +
              ";var out=[];for(const v of [null,'坏数据','{\"o\":\"x\",\"h\":5}','{\"o\":[\"task\",\"zz\",\"task\"],\"h\":[\"s\",\"docs\",\"docs\"]}']){"
              "store['tn-nav']=v;window.__tnNav.put();out.push(JSON.stringify(window.__tnNav.ld())+'|'+root.dataset.tnh+'|'+root.style.p['--o-task'])}"
              "console.log(out.join('\\n'))")
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = r.stdout.strip().split("\n")
        said = lambda keys, hide="": '{"o":["' + '","'.join(keys) + '"],"h":[' + hide + ']}'
        rest = [k for k in ORDER if k != "task"]
        at = ORDER.index("task") + 1 if "task" in ORDER else "undefined"
        default = said(ORDER) + f"||{at}"
        self.assertEqual(rows[:3], [default] * 3)  # 空、坏 JSON、类型不对都回默认
        # 未知键丢掉、重复去掉、「会话」不能藏
        self.assertEqual(rows[3], said([*here(["task"]), *rest], '"docs"') + ("|docs|1" if "task" in ORDER else "|docs|undefined"))

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_phone_defaults_and_saved_choices(self):
        body = re.search(r"<script>(.*?)</script>", np.HEAD, re.S)[1]
        js = """
global.window=global;
global.matchMedia=()=>({matches:true});
global.document={documentElement:{dataset:{},style:{setProperty(){}}}};
let value=null;
global.localStorage={getItem(){if(value instanceof Error)throw value;return value}};
""" + body + """
for(value of [null,'{','{}','{"o":5,"h":[]}',new Error(),
              '{"o":["quota","s"],"h":[]}', '{"o":["quota","s"],"h":["docs"]}']){
    let pref=window.__tnNav.ld();
    console.log(pref.o.filter(k=>!pref.h.includes(k)).join(' '));
}
"""
        result = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), [" ".join(ORDER)] * 5 + [
            here("quota s steward voice c docs todo issues task radar creator orders command"),
            here("quota s steward voice c todo issues task radar creator orders command"),
        ])

    def test_css_orders_and_hides_by_html_attrs(self):
        for k in here(("voice", "docs", "steward")):
            self.assertIn(f'.tn a[href="/{k}"]{{order:var(--o-{k},{ORDER.index(k) + 1})}}', np.CSS)
        self.assertIn('html[data-tnh~="docs"] .tn a[href="/docs"]{display:none!important}', np.CSS)
        self.assertNotIn('data-tnh~="s"]', np.CSS)  # 会话不可藏
        self.assertIn(".tn .tn-set{order:99}", np.CSS)  # 设置钮始终最后
        self.assertIn(np.CSS, nav.CSS)

    def test_head_injected_on_every_page(self):
        viewport = '<meta name="viewport" content="width=device-width">'
        page = stg.inject(f"<html><head>{viewport}</head><body></body></html>")
        self.assertLess(page.index(viewport), page.index("window.__tnNav"))
        self.assertIn("window.__tnNav", page.split("</head>")[0])

    def test_settings_has_categories(self):
        for cat, name in stg.CATS:
            self.assertIn(f'data-cat="{cat}"', stg.PANEL)
            self.assertIn(f">{name}</button>", stg.PANEL)
        self.assertIn('id="tnNavList"', stg.PANEL.split('<section data-cat="nav"', 1)[1])
        self.assertIn('<div class="stg-more"></div>', stg.PANEL)  # App 壳的挂点还在
        self.assertIn("width:min(880px,94vw)", stg.CSS)
        self.assertIn("button[data-cat]", stg.JS)
        self.assertIn("__tnNavUi", stg.JS)


if __name__ == "__main__":
    unittest.main()
