"""真实有序插入JS的轻量DOM验收，不启动浏览器。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms
from tower_app.features.web.chat.mirror_ui_order import ORDER_JS


@unittest.skipUnless(shutil.which("node"), "需要node")
class TestOrder(unittest.TestCase):
    def test_production_feed_uses_ordered_insert_and_gap_recovery(self):
        import tower_app.features.web.chat.mirror_sessions_ui as ui
        self.assertIn("function orderedInsert(msgs)", ui.JS)
        self.assertIn("needsCatch(msgs)", ui.JS)

    def run_js(self, code):
        setup = r'''
var mounts=[],P='p1',FEED='/s/p1/m',HGEN=1,requests=[],queue=[],order=[],updates=0;
var c={querySelector(s){var id=/data-id="([^"]+)"/.exec(s);return id?nodes[id[1]]||null:null},
querySelectorAll(){return order.map(id=>nodes[id])},insertBefore(node,anchor){var old=order.indexOf(node.dataset.id);if(old>=0)order.splice(old,1);
var i=anchor?order.indexOf(anchor.dataset.id):order.length;order.splice(i,0,node.dataset.id);nodes[node.dataset.id]=node}};
var nodes={};function node(id){return{dataset:{id},remove(){delete nodes[id];order=order.filter(x=>x!==id)}}};
var document={createElement(){return{firstElementChild:null,set innerHTML(h){this.firstElementChild=node(h)}}}};
function upd(){updates++};function swap(){return false};function restore(){};function deco(){};
function fetch(u){requests.push(u);return Promise.resolve(queue.shift())};function add(ms){orderedInsert(ms)};
function gap(){return 0};function down(){};function sync(){};
'''
        script = setup + ORDER_JS + "\n(async()=>{" + code + ";console.log(JSON.stringify({order,updates,requests}))})().catch(e=>{console.error(e);process.exitCode=1})"
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_late_item_inserts_before_existing_anchor_and_deduplicates(self):
        got = self.run_js("['a','c'].forEach(id=>c.insertBefore(node(id),null));"
            "orderedInsert([{id:'a',html:'a'},{id:'b',html:'b'},{id:'c',html:'c'}]);"
            "orderedInsert([{id:'a',html:'a'},{id:'b',html:'b'},{id:'c',html:'c'}])")
        self.assertEqual(got["order"], ["a", "b", "c"])

    def test_gap_recovery_fetches_all_pages_before_latest(self):
        got = self.run_js("c.insertBefore(node('a'),null);queue=["
            "{ok:true,json:async()=>({msgs:[{id:'b',html:'b'}],more_after:true})},"
            "{ok:true,json:async()=>({msgs:[{id:'c',html:'c'}],more_after:false})}];"
            "await catchUp([{id:'d',html:'d'}])")
        self.assertEqual(got["order"], ["a", "b", "c", "d"])
        self.assertTrue(got["requests"][1].endswith("?after=b"))

    def test_old_pane_catchup_response_is_ignored(self):
        got = self.run_js("c.insertBefore(node('a'),null);var resolve;fetch=u=>new Promise(ok=>resolve=ok);"
            "var waiting=catchUp([{id:'d',html:'d'}]);P='p2';HGEN++;"
            "resolve({ok:true,json:async()=>({msgs:[{id:'b',html:'b'}],more_after:false})});await waiting")
        self.assertEqual(got["order"], ["a"])

    def test_existing_nodes_are_not_moved_or_rebuilt(self):
        got = self.run_js("['a','c'].forEach(id=>c.insertBefore(node(id),null));"
            "var a=nodes.a,oldInsert=c.insertBefore;c.insertBefore=function(n,anchor){if(n===a)throw Error('已有节点被移动');oldInsert(n,anchor)};"
            "orderedInsert([{id:'a',html:'a'},{id:'b',html:'b'},{id:'c',html:'c'}])")
        self.assertEqual(got["order"], ["a", "b", "c"])

    def test_final_after_page_may_only_update_anchor_tool_group(self):
        got = self.run_js("c.insertBefore(node('a'),null);historyError=()=>{throw Error('工具结果更新误判游标未推进')};"
            "queue=[{ok:true,json:async()=>({msgs:[{id:'a',html:'a'}],more_after:false})}];"
            "await catchUp([{id:'a',html:'a'}])")
        self.assertEqual(got["order"], ["a"])
        self.assertGreaterEqual(got["updates"], 1)
