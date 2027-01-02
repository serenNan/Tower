"""来信跳转：从来信自己 .pp 的 pane 精确找左栏 a[data-pid] 或 .subw[data-sub] 再点；
同名不会串，目标不在线给提示，旧消息没有 .pp 仍退回按名字找。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a  # noqa: E402

HARNESS = r"""
var P="",mounts=[],hooks=[],clicked=[],note={textContent:""};
function el(tag){var n={tagName:(tag||"").toUpperCase(),dataset:{},children:[],listeners:{},
 textContent:"",style:{setProperty:function(){},getPropertyValue:function(){return""}},hidden:false};
 n.classList={contains:function(k){return (n.className||"").split(/\s+/).indexOf(k)>=0},
  add:function(){},remove:function(){},toggle:function(){}};
 n.addEventListener=function(k,fn){(n.listeners[k]||(n.listeners[k]=[])).push(fn)};
 n.appendChild=function(x){x.parentNode=n;n.children.push(x);return x};
 n.setAttribute=function(){};
 n.querySelector=function(sel){
  if(sel===".nm")return n._nm||null;
  if(sel===".pp")return n._pp||null;
  return null};
 n.closest=function(sel){return (n._closest&&n._closest(sel))||null};
 n.click=function(){clicked.push({pid:this.dataset.pid||"",sub:this.dataset.sub||"",nm:this._nm?this._nm.textContent:""})};
 return n}
var rows=[],subs=[];
var doc={listeners:{},body:el("BODY"),createElement:el};
doc.addEventListener=function(k,fn){(doc.listeners[k]||(doc.listeners[k]=[])).push(fn)};
doc.querySelectorAll=function(sel){if(sel==="#sidelist a[data-pid]")return rows;if(sel==="#sidelist .subw[data-sub]")return subs;return []};
doc.querySelector=function(){return null};
var document=doc;
function $(){return null}
function showFiles(){}
var c=el("DIV");
function peerWith(from,pane){var w=el("B"),p=el("DIV");
 w.tagName="B";w.dataset.from=from;w.textContent="来自 "+from;
 if(pane){var pp=el("SPAN");pp.className="pp";pp.textContent=pane;p._pp=pp}
 p.textContent="来自 "+from;
 w._closest=function(sel){if(sel===".peer .who[data-from]")return w;if(sel===".peer")return p;return null};
 c.appendChild(w);return w}
function row(pid,name){var a=el("A");a.dataset.pid=pid;var nm=el("SPAN");nm.className="nm";nm.textContent=name;a._nm=nm;rows.push(a);return a}
function sub(pid,name){var w=el("SPAN");w.dataset.sub=pid;w._nm={textContent:name};subs.push(w);return w}
function fireClick(target){var e={target:target,preventDefault:function(){},stopPropagation:function(){}};
 (c.listeners.click||[]).forEach(function(fn){fn(e)})}
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestPeerJump(unittest.TestCase):
    def run_js(self, script):
        result = subprocess.run(["node", "-e", HARNESS + mirror_ui_a.JS +
                                 "\nmounts.forEach(fn=>fn());\n" + script],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_old_message_matches_split_code_after_rename(self):
        got = self.run_js('''
row("wrong","#3 同名");
row("right","#4 新标题");
fireClick(peerWith("#4 同名"));
console.log(JSON.stringify(clicked.map(item=>item.pid)));
''')
        self.assertEqual(got, ['right'])

    def test_pane_click_takes_exact_row_even_with_same_name_other_row(self):
        """按 .peer 自己的 pane 精确找 a[data-pid]：同名别的行在也不串。"""
        got = self.run_js("""
row("w3J:p1","#1 同名");
row("w3J:p2","#1 同名");
sub("w3J:c1","#1 同名");
var w=peerWith("#1 同名","w3J:p2");
fireClick(w);
console.log(JSON.stringify([clicked,note.textContent]));
""")
        self.assertEqual(got[0], [{"pid": "w3J:p2", "sub": "", "nm": "#1 同名"}])
        self.assertEqual(got[1], "")
        # 精确到 pane：不是按名字随便挑，也不是父行 a[data-pid]
        self.assertIn('a.dataset.pid===p', mirror_ui_a.JS)
        self.assertIn('a.dataset.sub===p', mirror_ui_a.JS)
        self.assertIn('.subw[data-sub]', mirror_ui_a.JS)
        self.assertIn('box.querySelector(".pp")', mirror_ui_a.JS)

    def test_pane_click_hits_online_sub_session_icon(self):
        """在线子会话在左栏是 .subw[data-sub]，按 pane 精确点它走已有局部切换。"""
        got = self.run_js("""
row("w3J:p1","#2 组长");
sub("w3J:c9","#2 执行者");
var w=peerWith("#2 执行者","w3J:c9");
fireClick(w);
console.log(JSON.stringify([clicked,note.textContent]));
""")
        self.assertEqual(got[0], [{"pid": "", "sub": "w3J:c9", "nm": "#2 执行者"}])
        self.assertEqual(got[1], "")
        # 精确到 pane：不是按名字随便挑，也不是父行 a[data-pid]
        self.assertIn('a.dataset.pid===p', mirror_ui_a.JS)
        self.assertIn('a.dataset.sub===p', mirror_ui_a.JS)
        self.assertIn('.subw[data-sub]', mirror_ui_a.JS)
        self.assertIn('box.querySelector(".pp")', mirror_ui_a.JS)

    def test_absent_pane_shows_hint_and_does_not_jump_to_same_name(self):
        """子会话已关但同名会话还在线：不能按名字误跳，必须提示找不到。"""
        got = self.run_js("""
row("w3J:p1","#2 执行者");
sub("w3J:pX","#2 别的");
var w=peerWith("#2 执行者","w3J:c9");
fireClick(w);
console.log(JSON.stringify([clicked,note.textContent]));
""")
        self.assertEqual(got[0], [])
        self.assertIn("#2 执行者", got[1])
        self.assertIn("找不到", got[1])

    def test_old_message_without_pane_still_jumps_by_name(self):
        """旧消息的来信没有 .pp：继续按原来的名字规则找会话。"""
        got = self.run_js("""
row("w3J:p1","#8 统计页");
sub("w3J:c1","#8 统计页");
var w=peerWith("#8 统计页","");
fireClick(w);
console.log(JSON.stringify([clicked,note.textContent]));
""")
        self.assertEqual(got[0], [{"pid": "w3J:p1", "sub": "", "nm": "#8 统计页"}])
        self.assertEqual(got[1], "")
        # 精确到 pane：不是按名字随便挑，也不是父行 a[data-pid]
        self.assertIn('a.dataset.pid===p', mirror_ui_a.JS)
        self.assertIn('a.dataset.sub===p', mirror_ui_a.JS)
        self.assertIn('.subw[data-sub]', mirror_ui_a.JS)
        self.assertIn('box.querySelector(".pp")', mirror_ui_a.JS)

    def test_name_fallback_uses_other_bubble_not_absent_pane(self):
        """同一会话里有旧消息也可能有新消息；每条只看自己所在的 .peer 下的 .pp。"""
        got = self.run_js("""
row("w3J:p1","#3 甲");
sub("w3J:c2","#3 乙");
var old=peerWith("#3 乙","");
var fresh=peerWith("#3 乙","w3J:c2");
fireClick(old);
var a=clicked.slice();clicked=[];
fireClick(fresh);
console.log(JSON.stringify([a,clicked]));
""")
        self.assertEqual(got[0], [{"pid": "w3J:p1", "sub": "", "nm": "#3 甲"}])
        self.assertEqual(got[1], [{"pid": "", "sub": "w3J:c2", "nm": "#3 乙"}])


if __name__ == "__main__":
    unittest.main()
