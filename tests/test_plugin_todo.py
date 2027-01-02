"""todo 插件：开关切换、/todo 404、导航顺序、todo_nudge 关停静默、setup_* 新旧路径兼容。"""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from feature_file import FeatureFile  # noqa: E402
from test_mirror_server import Base, srv  # noqa: E402

from tower_plugins.remind import mirror_ui_remind as remind_ui  # noqa: E402
from tower_app.features.web.core import mirror_nav as nav, mirror_plugins as plugins, mirror_ui_dock as dock, mirror_ui_navprefs as navprefs  # noqa: E402


class TodoPluginTest(Base, FeatureFile):
    def setUp(self):
        Base.setUp(self)
        FeatureFile.setUp(self)

    def test_manifest_nav_and_routes_toggle(self):
        one = next(p for p in plugins.ALL if p.id == "todo")
        self.assertEqual((one.name, one.category, one.icon), ("待办", "tasks", "square-check-big"))
        # 导航顺序：/todo 在 /voice 之后；分组在「看一眼」的 ledger 之后
        order = [path for path, *_ in nav.TABS]
        self.assertLess(order.index("/voice"), order.index("/todo"))
        self.assertIn("todo", dict(dock.GROUPS)["看一眼"])
        self.assertIn("todo", dock.SPARE)

        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TODO_FILE": str(tmp / "todo.md")}))
        self.set("{}")
        self.assertEqual(self.req("GET", "/todo")[0], 200)
        self.assertEqual(self.req("GET", "/todo/m")[0], 200)
        import http.client
        tok = json.loads(self.req("GET", "/plugins/m")[1])["token"]
        def post_todo(payload):
            c = http.client.HTTPConnection(self.host, timeout=5)
            c.request("POST", "/todo", body=json.dumps(payload), headers={"X-Board-Token": tok, "Origin": f"http://{self.host}"})
            r = c.getresponse()
            st = r.status
            r.read()
            c.close()
            return st
        self.assertEqual(post_todo({"op": "add", "t": "测一条"}), 200)

        self.set('{"todo": false}')
        self.assertEqual(self.req("GET", "/todo")[0], 404)
        self.assertEqual(self.req("GET", "/todo/m")[0], 404)
        self.assertEqual(post_todo({"op": "add", "t": "不该写入"}), 404)
        self.assertNotIn("/todo", [p for p, *_ in nav.visible_tabs()])

    def test_dock_spare_order_restored(self):
        self.assertEqual(dock.SPARE[:2], ("todo", "command"))

    def test_navprefs_has_single_todo(self):
        self.assertEqual(navprefs.KEYS.count("todo"), 1)
        self.assertEqual(navprefs.PATHS.count("/todo"), 1)
        self.assertEqual(navprefs.PATHS, tuple(h for h, _, _ in nav.TABS if h != "/"))

    def test_remind_modal_without_todo_plugin(self):
        import shutil, subprocess
        page = "<html><head></head><body></body></html>"
        self.set("{}")
        on_html = remind_ui.inject(page, "tok")
        self.assertIn('data-todo="1"', on_html)
        self.set('{"todo": false}')
        off_html = remind_ui.inject(page, "tok")
        self.assertIn('data-todo="0"', off_html)
        if shutil.which("node"):
            modal_fn = remind_ui.JS[remind_ui.JS.index("function rmModal("):remind_ui.JS.index("function rmPosition(")]
            action_fn = remind_ui.JS[remind_ui.JS.index("function rmAction("):remind_ui.JS.index("document.addEventListener('click'")]
            js = r"""
var rmItems=[{id:'r1',pane:'',text:'买菜',due:true,at:100,created:40}],rmBusy=false,rmDue='',rmPrevious=null,rmHasTodo=false,navTo=[];
var btn={textContent:'',disabled:false,dataset:{rmAction:'ack'},focus(){}};
var els={'rm-modal':{hidden:true,querySelector(s){return btn},querySelectorAll(){return [btn]}},'rm-action-error':{textContent:''},'rm-title':{innerHTML:'',appendChild(){}},'rm-sub':{textContent:''}};
function rmEl(id){return els[id]}function rmClose(){}
var document={activeElement:null,createTextNode(t){return t}};
var window={towerReminderNavigate(u){navTo.push(u)}};
function rmPost(){return Promise.resolve({items:[]})}
""" + modal_fn + action_fn + r"""
rmModal();
var labelOff=btn.textContent;
rmAction(btn);
setTimeout(()=>{console.log(JSON.stringify({labelOff,navTo}))},10);
"""
            p = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout), {"labelOff": "知道了", "navTo": []})

    def test_setup_relocated_and_old_shim_works(self):
        from tower_app.features.sessions.setup import setup_cli as new_cli
        from tower_app.features.sessions.todo import setup_cli as old_cli
        self.assertIs(old_cli.main, new_cli.main)


if __name__ == "__main__":
    unittest.main()
