import re, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "central-hub" / "scripts"))
import tower_plugins.docs.mirror_docs_ui as mirror_docs_ui  # noqa: E402
import tower_app.features.web.core.ui_theme as ui_theme
import tower_app.features.web.chat.mirror_sessions_ui as mirror_sessions_ui  # noqa: E402


class TestTheme(unittest.TestCase):
    def test_every_var_defined_light_and_dark(self):
        light, dark = ui_theme.TOKENS.split("@media (prefers-color-scheme:dark)")
        defined = set(re.findall(r"(--[\w-]+):", light)) | set(re.findall(r"(--fz[\w-]*):", dark))  # --fz 字号阶梯定义在暗色块之后（f4718b4），不分明暗
        for css in (mirror_sessions_ui.CSS, mirror_docs_ui.CSS):
            used = set(re.findall(r"var\((--[\w-]+)(?!,)(?=\))", css)) - {"--c", "--p", "--iw", "--ih", "--m"}  # --m 是每行内联的图标形状； 带兜底值的（--ui/--parent-depth 等内联或 JS 设置）不算；--c 是每行内联的状态色，--p 是任务进度环的内联百分比；--iw/--ih 是每张截图内联的宽高
            own = set(re.findall(r"(--[\w-]+):", css))  # CSS 自己声明的局部变量（--fz、--glass-* 等）
            self.assertFalse(used - defined - own, used - defined - own)
        self.assertLessEqual({v for v in re.findall(r"(--[\w-]+):", dark) if not v.startswith("--fz")}, defined)  # 暗色只覆盖已有 token

    def test_no_external_resources(self):
        for css in (mirror_sessions_ui.CSS, mirror_docs_ui.CSS):
            self.assertNotRegex(css, r"https?://(?!www\.w3\.org/2000/svg)|@import")

    def test_kit_classes_in_chat_css(self):
        for cls in (".sw", ".scrim", "body.sheet .side", ".act", ".spin", ".pill.stop", ".cfm", ".shot"):
            self.assertIn(cls, mirror_sessions_ui.CSS)
        self.assertNotIn("__COL__", mirror_sessions_ui.CSS)


if __name__ == "__main__":
    unittest.main()
