"""真实消息 upd 和轮询脚本：版本先比较、稀疏字段合并、过期响应隔离。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms
import tower_app.features.web.chat.mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_ui_tools import TOOLS_JS


@unittest.skipUnless(shutil.which("node"), "需要 node 执行前端脚本")
class TestMessageVersions(unittest.TestCase):
    def check(self, version):
        setup = r'''
var hooks=[],mounts=[],parsed=0,replaced=0,restored=0,c={querySelectorAll:()=>[]};
var window={addEventListener(){}},sessionStorage={getItem:()=>"{}"};
function restore(){restored++};var document={createElement(){parsed++;var n={dataset:{v:'two'}};return {firstChild:n,set innerHTML(h){}}}};
var x={dataset:{v:'one'},replaceWith(){replaced++}};
'''
        script = setup + TOOLS_JS + "upd(x," + json.dumps({"html": '<div data-v="two">new</div>', **version}) + ");"
        script += "console.log(JSON.stringify([parsed,replaced,restored]));"
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_unchanged_version_does_not_parse_html(self):
        self.assertEqual(self.check({"v": "one"}), [0, 0, 0])

    def test_changed_and_legacy_messages_keep_update_restore(self):
        for version in ({"v": "two"}, {}):
            with self.subTest(version=version):
                self.assertEqual(self.check(version), [1, 1, 1])


@unittest.skipUnless(shutil.which("node"), "需要 node 执行 loop")
class TestSparseFeed(unittest.TestCase):
    def run_js(self, code):
        source = ui.JS.split('var TOK=""', 1)[1].split('document.addEventListener("visibilitychange"', 1)[0]
        setup = r'''
var P='p1',FEED='/s/p1/m',c={},document={hidden:false},window={},seen=[],queue=[],requests=[];
var hooks=[d=>seen.push(JSON.parse(JSON.stringify(d)))];
function fetch(u){requests.push(u);var v=queue.shift();return v instanceof Promise?v:Promise.resolve({ok:true,json:()=>Promise.resolve(v)})}
function setTimeout(){return 1};function clearTimeout(){};
async function flush(){for(var i=0;i<15;i++)await Promise.resolve()};
'''
        script = setup + 'var TOK=""' + source + "\n(async()=>{" + code + ";console.log(JSON.stringify({seen,requests,last:typeof LAST==='undefined'?null:LAST}))})().catch(e=>{console.error(e);process.exitCode=1})"
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_sparse_null_clears_and_part_fields_do_not_stay_in_baseline(self):
        data = self.run_js("queue=[{tok:'a',msgs:[{id:'1'}],side:'old',appr:{q:'ask'},main:'heavy',nav:'nav',sw:'sw',bodyclass:'',pid:'p1'},"
                           "{tok:'b',appr:null}];loop();await flush();loop();await flush()")
        self.assertEqual(data["seen"][-1]["side"], "old")
        self.assertIsNone(data["seen"][-1]["appr"])
        self.assertEqual(data["seen"][-1]["msgs"], [{"id": "1"}])
        for field in ("main", "nav", "sw", "bodyclass", "pid"):
            self.assertNotIn(field, data["last"])

    def test_old_pane_response_does_not_merge_into_new_pane(self):
        data = self.run_js("var old;queue=[new Promise(ok=>old=ok)];loop();P='p2';FEED='/s/p2/m';gen++;"
                           "queue=[{tok:'new',msgs:[],side:'new pane'}];poll();await flush();"
                           "old({ok:true,json:()=>Promise.resolve({tok:'old',side:'old pane'})});await flush()")
        self.assertEqual([d["side"] for d in data["seen"]], ["new pane"])
        self.assertEqual(data["last"]["side"], "new pane")
