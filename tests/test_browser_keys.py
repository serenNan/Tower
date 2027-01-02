"""内置浏览器的快捷键跟插件走：开着时位置和默认键不变，关掉后设置里没有，Mac 原生菜单上的键也松开。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feature_file import FeatureFile  # noqa: E402

from tower_app.features.web.chat import keyboard_bindings  # noqa: E402

JS = """const window={webkit:{messageHandlers:{tower:{postMessage:m=>window.last=m}}}},self={},top=self,localStorage={getItem:()=>null,setItem(){}};
function addEventListener(){}
%s
console.log(JSON.stringify({rows:window.towerKeys.rows.map(r=>[r.group,r.id]),keys:window.last.keys}))"""


class BrowserKeys(FeatureFile):
    def read(self):
        return json.loads(subprocess.check_output(["node", "-e", JS % keyboard_bindings.runtime()], text=True))

    def test_follow_the_plugin(self):
        on = self.read()
        nav = [one for group, one in on["rows"] if group == "导航"]
        self.assertEqual(nav[-1], "browser")
        self.assertEqual(on["rows"][-1], ["内置浏览器", "webReset"])
        self.assertEqual(on["keys"]["browser"], ["MS+b"])
        self.set('{"browser": false}')
        off = self.read()
        self.assertFalse([row for row in off["rows"] if row[1] == "browser" or row[0] == "内置浏览器"])
        self.assertEqual(off["keys"]["browser"], [])


if __name__ == "__main__":
    unittest.main()
