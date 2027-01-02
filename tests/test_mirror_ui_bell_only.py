"""右上角只留通知铃铛：待你指示清单、会话名直达、⌘U / ⌘⇧U、设置里的「会话跳转」停用；代码留着，开关一改全部恢复。"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as mirror_sessions  # noqa: E402,F401  先进包，避免循环导入
import tower_plugins.notify.mirror_ui_notify_inbox as inbox  # noqa: E402
import tower_app.features.web.chat.keyboard_bindings as bindings  # noqa: E402
import tower_app.features.web.chat.mirror_keys as keys  # noqa: E402
import tower_app.features.web.chat.mirror_ui_waitlist as wl  # noqa: E402
import tower_app.features.web.core.mirror_settings as settings  # noqa: E402
import tower_app.features.web.core.mirror_ui_waitlist_global as wlg  # noqa: E402

ROWS = [dict(line="old", id="w1:p1", target="w1:p1", name="#8 未方", min=5, sum="", tag="urgent", hub="work", tid="8")]

RESTORED = """
import sys
sys.path[:0] = [%r, %r]
import tower_app.features.web.chat.mirror_ui_waitlist as wl
wl.ON = True
import tower_app.features.web.chat.mirror_sessions as mirror_sessions
import tower_app.features.web.chat.keyboard_bindings as b, tower_app.features.web.chat.mirror_keys as k
import tower_app.features.web.core.mirror_settings as s, tower_app.features.web.core.mirror_ui_waitlist_global as g
look = s.PANEL.split('data-cat="look"', 1)[1].split("</section>", 1)[0]
assert ("wlj", "⌘ U", "直接跳转到当前推荐的待你指示会话", False) in k.KEYS
assert ("wlu", "⌘ ⇧ U", "打开待你指示列表，↑↓ 选、Enter 进、Tab 切全部/工作/个人、Esc 关", False) in k.KEYS
assert "['wlj','直跳推荐待你指示','M+u'],['wlu','待你指示列表','MS+u']," in b.RUNTIME
assert 'data-jsty="group"' in look
assert "!wlgPlace())return;wlgBusy=true;" in g.JS
print("ok")
""" % (str(ROOT), str(ROOT / "skills/central-hub/scripts"))


class BellOnly(unittest.TestCase):
    def test_page_gets_nothing_to_show_but_mac_menu_bar_still_does(self):
        d = wl.data(ROWS, "w1:p2")
        self.assertEqual([d[k] for k in ("waitlist", "wlcount", "wrec", "wlhot", "wlidle")], ["", "", "", False, False])
        self.assertEqual(([x["title"] for x in d["items"]], d["counts"]["all"]), (["#8 未方"], 1))

    def test_other_pages_keep_the_bell_host_and_stop_polling(self):
        self.assertIn("!wlgPlace())return;return;wlgBusy=true;", wlg.JS)  # 照样摆位置（铃铛挂在它里面），但不再请求
        self.assertNotIn("__WL_OFF__", wlg.JS)
        self.assertIn(".wl-w.wlw-rec.none:has(.ni-bell),.wlg:has(.ni-bell){display:flex", inbox.CSS)

    def test_shortcuts_and_setting_are_gone(self):
        self.assertFalse({"wlj", "wlu"} & {k[0] for k in keys.KEYS})
        self.assertNotIn("待你指示", bindings.RUNTIME)
        self.assertNotIn("__WL_KEYS__", bindings.RUNTIME)
        self.assertNotIn("会话跳转", settings.PANEL)

    def test_switch_back_on_restores_everything(self):
        r = subprocess.run([sys.executable, "-W", "ignore", "-c", RESTORED], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "ok", r.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
