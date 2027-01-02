"""阅读页 Mac 按钮：原始公司名、资料夹存在性、单份深链、切换文件和窄屏样式。"""
import html.parser
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests.feature_file import needs, plugin
comp = plugin('company', 'mirror_company')
import tower_plugins.docs.mirror_docs_js as js
import tower_plugins.docs.mirror_docs_ui as ui
import tower_plugins.docs.mirror_docs_view as dv


class TestLine(unittest.TestCase):
    def test_numbered_awaiting_reaches_reader_without_changing_priority(self):
        pane = dict(id="w1:p7", name="#7 测试", status="空闲")
        with mock.patch.object(dv.mat, "for_pane", return_value=[]), mock.patch.object(dv.dix, "doc_url", return_value=None):
            for raw in ("1. 用户批甲 2. 用户定乙", "1. 用户批甲\n2. 用户定乙"):
                with self.subTest(raw=raw):
                    it = dv.prio._item(pane, None, {"awaiting": raw}, 1)
                    before = dict(it)
                    self.assertEqual(dv._line(it, None, [], {})["aw"], raw)
                    self.assertEqual(it, before)


    @needs('company')
    def test_company_is_raw_and_folder_requires_directory(self):
        co = "测试公司 token=样例"
        pane = dict(id="w1:p7", name="#7 测试", status="空闲")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(comp, "WORK", Path(tmp)), \
                mock.patch.object(dv.mat, "for_pane", return_value=[]), mock.patch.object(dv.dix, "doc_url", return_value=None):
            (Path(tmp) / co).mkdir()
            for company, folder in ((co, True), ("没有资料夹", False), ("", False)):
                with self.subTest(company=company):
                    it = dv.prio._item(pane, {"company": company}, None, 1)
                    line = dv._line(it, None, [], {})
                    self.assertEqual(line["co"], company)
                    self.assertEqual(line["folder"], folder)


class Buttons(html.parser.HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.items = []
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "button" and "data-body" in a:
            self.items.append((json.loads(a["data-body"]), a["title"]))


@unittest.skipUnless(shutil.which("node"), "没装 node")
class TestReader(unittest.TestCase):
    def setUp(self):
        self.docs = [dict(key="tower/方案.html", title="方案", url="/f/tower/方案.html", mt=1),
                     dict(key="tower/复盘.html", title="复盘", url="/f/tower/复盘.html", mt=2)]
        self.session = dict(id="w1:p7", name="#7 很长的会话标题" * 8, co='测试"公司<甲>', folder=True, docs=self.docs)
        self.data = dict(now=1, nrun=1, live=[self.session], done=[], none=[], hist=dict(closed=[], plain=[]), arch=[], cab=[])  # 同 mirror_docs_view.data()

    def run_reader(self, expr):
        source = "var D=" + js.JS.split("var D=", 1)[1].split("function sheet(", 1)[0]
        setup = ('var location={search:""},document={getElementById:function(){return{textContent:'
                 + json.dumps(json.dumps(self.data, ensure_ascii=False)) + '}}},matchMedia=function(){return{matches:false}};')
        r = subprocess.run(["node", "-e", setup + source + "console.log(JSON.stringify(" + expr + "))"],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def assert_buttons(self, body, key, folder=True):
        expected = [({"doc": key}, "在 Mac 上打开这份讲解页"), ({"reveal": key}, "在 Finder 里打开这份讲解页所在文件夹并选中它")]  # 文件夹按钮指向当前这份
        if folder:
            expected.append(({"folder": self.session["co"]}, "打开 " + self.session["co"] + " 资料夹（公司资料，不是本讲解页所在文件夹）"))
        for bar, end in (("rbar", "</div>"), ("ih", '<div class="tabs">')):
            toolbar = body.split('<div class="' + bar + '">', 1)[1].split(end, 1)[0]
            self.assertEqual(Buttons(toolbar).items, expected)
            self.assertEqual(toolbar.count('<svg '), len(expected))

    def test_pane_and_switch_follow_current_document(self):
        bodies = self.run_reader('(function(){st.sid="w1:p7";var a=reader(ctx());st.i=1;return[a,reader(ctx())]})()')
        for body, doc in zip(bodies, self.docs):
            self.assert_buttons(body, doc["key"])

    def test_doc_deep_link_finds_company(self):
        body = self.run_reader('(function(){st.key="tower/复盘.html";return reader(ctx())})()')
        self.assert_buttons(body, self.docs[1]["key"])

    def test_company_button_hidden_without_folder_or_company(self):
        for co, folder in ((self.session["co"], False), ("", True)):
            with self.subTest(co=co, folder=folder):
                self.session.update(co=co, folder=folder)
                body = self.run_reader('(function(){st.sid="w1:p7";return reader(ctx())})()')
                self.assert_buttons(body, self.docs[0]["key"], folder=False)

    def test_unmatched_doc_hides_company_button(self):
        self.data["live"] = []
        self.data["hist"]["plain"] = [self.docs[0]]
        body = self.run_reader('(function(){st.key="tower/方案.html";return reader(ctx())})()')
        self.assert_buttons(body, self.docs[0]["key"], folder=False)

    def test_narrow_toolbar_keeps_buttons_and_truncates_title(self):
        self.assertIn(".rbar>.ibtn,.rbar>.bk,.ih>.ibtn{flex:none}", ui.CSS)
        self.assertRegex(ui.CSS, r"\.rbar \.rt\{[^}]*min-width:0[^}]*text-overflow:ellipsis")


if __name__ == "__main__":
    unittest.main()
