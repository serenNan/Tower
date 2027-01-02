"""原生回退 revision 切换时清理旧正文，保留本地未发送内容。"""
import json
import shutil
import unittest

from tests import test_mirror_codex_compose as compose_tests
from tower_app.features.web.chat.mirror_sessions_ui import JS


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestCanonicalHistoryUi(unittest.TestCase):
    run_js = compose_tests.TestDesktopSendState.run_js

    def test_revision_change_preserves_pending_draft_and_local_rejection(self):
        got = self.run_js('''HREV="old",HGEN=2,moreOld=false,loading=true,unseen=3;sync=()=>{};
var old=el("b ai");old.dataset.id="removed";var pending=el("b me pend"),rejected=el("b me err");
bubbles=[old,pending,rejected];type("现有草稿");atts=[{f:{name:"草稿文件"}}];
var originalQuery=c.querySelectorAll;c.querySelectorAll=q=>originalQuery(q).filter(x=>q.indexOf("[data-id]")<0||!!x.dataset.id);
rwHistoryRev("new");console.log(JSON.stringify([bubbles.map(x=>x.className),txt.value,atts.length,HREV,HGEN,moreOld,loading,unseen]));''')
        self.assertEqual(got, [["b me pend", "b me err"], "现有草稿", 1, "new", 3, True, False, 0])

    def test_same_revision_does_not_clear_existing_messages(self):
        got = self.run_js('''HREV="same",HGEN=2,moreOld=false,loading=true,unseen=3;sync=()=>{};
var old=el("b ai");old.dataset.id="kept";bubbles=[old];rwHistoryRev("same");
console.log(JSON.stringify([bubbles.length,HGEN,loading]));''')
        self.assertEqual(got, [1, 2, True])

    def test_old_pagination_response_cannot_restore_reverted_messages(self):
        start = JS.index("function older()")
        source = JS[start:JS.index("function add(", start)]
        got = self.run_js('eval(' + json.dumps(source) + ''');HREV="old",HGEN=1,moreOld=true,loading=false,unseen=0;sync=()=>{};
var first=el("b ai");first.dataset.id="first";bubbles=[first];c.querySelector=q=>q==="[data-id]"?first:null;
c.querySelectorAll=q=>bubbles.filter(x=>!!x.dataset.id);var inserted=0;c.insertAdjacentHTML=()=>{inserted++};
var page=deferred();fetch=()=>page.promise;older();rwHistoryRev("new");loading=true;
page.resolve({ok:true,json:()=>Promise.resolve({msgs:[{id:"stale",html:"old"}],more:false})});await flush();
console.log(JSON.stringify([inserted,loading,HGEN]));''')
        self.assertEqual(got, [0, True, 2])


if __name__ == "__main__":
    unittest.main()
