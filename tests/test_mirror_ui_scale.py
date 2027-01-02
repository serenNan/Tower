"""mirror_ui_scale 单测：会话页对话区字号跟 --fz 阶梯（再乘 --ui），嵌入面板用父页宽度定 --fz。"""
import re, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as ms  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_app.features.web.chat.mirror_ui_scale as sc  # noqa: E402


class TestScale(unittest.TestCase):
    def test_body_follows_fz_wide_and_embed(self):
        self.assertIn("@media (min-width:900px){.b{font-size:var(--fz);line-height:1.65}", sc.CSS)
        self.assertIn("body.emb .b{font-size:var(--fz)", sc.CSS)
        self.assertIn("body.emb .say textarea{font-size:calc(var(--fz)*1.05)}", sc.CSS)
        self.assertNotIn("--fz:", sc.CSS)  # --fz 只在 ui_theme.TOKENS 定义一处
        self.assertIn(sc.CSS, ui.CSS)

    def test_embed_fz_follows_parent_width_and_ui(self):
        for k in ("parent.innerWidth", "w<901?15", "Math.min(17,15+(w-901)*.0021)", "var(--ui,1)", 'addEventListener("resize"'):
            self.assertIn(k, sc.EMBED_FZ_JS)

    def test_embed_fz_fixed_in_lite(self):
        js = re.search(r"<script>(.*)</script>", sc.EMBED_FZ_JS, re.S)[1]
        run = """const run=(ua,w)=>{let z;require('vm').runInNewContext(process.argv[1],{navigator:{userAgent:ua},parent:{innerWidth:w},addEventListener(){},document:{documentElement:{style:{setProperty:(k,v)=>z=v}}}});return z};
console.log(run('TowerLite/0.1',1000),run('TowerLite/0.1',1900),run('Safari',800),run('Safari',1900))"""
        out = subprocess.run(["node", "-e", run, js], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out, ["calc(%spx*var(--ui,1))" % n for n in ("17.00", "17.00", "15.00", "17.00")])

    def test_fz_script_only_in_embed_page(self):
        self.assertIn("mirror_embed.js() if embed", open(ms.__file__, encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
