"""设置里的「布局」：自动 / 平板布局 / 电脑布局；按设备存 localStorage，靠改写 @media 的宽度/方向条件 + matchMedia 包装让全站断点一致。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_settings as settings
import tower_app.features.web.core.mirror_ui_layout as ui


def run_node(pref, queries, screen=(820, 1180)):
    """在 node 里跑 HEAD 脚本（桩掉 window/document），返回 {原条件: 改写后}。"""
    body = ui.JS
    fixture = (
        "global.window=global;const store={'tn-layout':%s};global.localStorage={getItem:k=>store[k]??null,setItem(k,v){store[k]=v}};"
        "global.screen={width:%d,height:%d};global.matchMedia=q=>({q});global.MutationObserver=function(){this.observe=()=>{}};"
        "global.document={styleSheets:[],head:{},body:null,addEventListener(){},querySelector(){return null},querySelectorAll(){return[]},documentElement:{}};"
        "%s\nconst out={};for(const q of %s)out[q]=window.matchMedia(q).q;console.log(JSON.stringify(out))"
        % (json.dumps(pref), screen[0], screen[1], body, json.dumps(queries))
    )
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(fixture)
    try:
        r = subprocess.run(["node", f.name], capture_output=True, text=True, timeout=20)
    finally:
        Path(f.name).unlink()
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


QS = ["(min-width:1100px) and (orientation:landscape)", "(orientation:portrait),(max-width:820px)", "(max-width:899px)",
      "(min-width:901px)", "(max-width:600px)", "(pointer:coarse)", "(prefers-color-scheme: dark)", "(min-width: 1264px)"]
T, F = "(min-width:0px)", "(min-width:100000px)"


class LayoutPanelTest(unittest.TestCase):
    def test_panel_three_options_in_settings(self):
        for value, label in (("auto", "自动"), ("tablet", "平板布局"), ("desktop", "电脑布局")):
            self.assertIn(f'data-layout="{value}"', ui.PANEL)
            self.assertIn(label, ui.PANEL)
        self.assertIn("<h4>布局</h4>", settings.PANEL)
        self.assertIn(ui.CSS, settings.CSS)

    def test_head_injected_first_and_storage_guarded(self):
        out = settings.inject("<html><head><style>body{color:red}</style></head></html>")
        self.assertLess(out.index('id="mirror-layout"'), out.index("<style>"))
        self.assertIn("try{", ui.JS)
        self.assertIn("catch(e)", ui.JS)

    def test_css_scoped(self):
        for part in ui.CSS.replace("}", "}\n").splitlines():
            if part.strip():
                self.assertRegex(part.strip(), r"^\.stg-(lv\.stg-)?layout")

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_auto_leaves_queries_untouched(self):
        out = run_node("auto", QS)
        self.assertEqual(out, {q: q for q in QS})

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_phone_ignores_desktop_choice(self):
        out = run_node("desktop", QS, screen=(390, 844))
        self.assertEqual(out, {q: q for q in QS})

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_desktop_mode_rewrites_width_and_orientation(self):
        out = run_node("desktop", QS)
        self.assertEqual(out["(min-width:1100px) and (orientation:landscape)"], f"{T} and {T}")
        self.assertEqual(out["(orientation:portrait),(max-width:820px)"], f"{F},{F}")
        self.assertEqual(out["(max-width:899px)"], F)
        self.assertEqual(out["(min-width:901px)"], T)
        self.assertEqual(out["(max-width:600px)"], F)
        self.assertEqual(out["(min-width: 1264px)"], T)
        self.assertEqual(out["(pointer:coarse)"], "(pointer:coarse)")  # 非宽度/方向条件不动
        self.assertEqual(out["(prefers-color-scheme: dark)"], "(prefers-color-scheme: dark)")

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_tablet_mode_is_narrow_portrait(self):
        out = run_node("tablet", QS, screen=(1600, 900))
        self.assertEqual(out["(min-width:1100px) and (orientation:landscape)"], f"{F} and {F}")
        self.assertEqual(out["(orientation:portrait),(max-width:820px)"], f"{T},{T}")
        self.assertEqual(out["(max-width:899px)"], T)
        self.assertEqual(out["(min-width:901px)"], F)
        self.assertEqual(out["(max-width:600px)"], F)  # 平板不是手机：不套手机版
        self.assertEqual(out["(min-width: 1264px)"], F)

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_rewrite_idempotent(self):
        once = run_node("desktop", QS)
        results = sorted(set(once.values()))
        self.assertEqual(run_node("desktop", results), {v: v for v in results})


if __name__ == "__main__":
    unittest.main()
