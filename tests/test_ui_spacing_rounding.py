"""讲解页 / 管家：圆角与表单间距对齐台账与待办基准，复用现有 --r/--r-sm/--r-lg，不改共享定义。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_app.features.web.core import ui_theme
from tower_plugins.docs import mirror_docs_ui
from tests import feature_file

mirror_steward_css = feature_file.plugin("steward", "mirror_steward_css")  # 没装时为 None


class TestSharedTokensUntouched(unittest.TestCase):

    def test_radius_tokens_keep_existing_values(self):
        for token in ("--r-sm:8px", "--r:10px", "--r-lg:16px"):
            self.assertIn(token, ui_theme.TOKENS)


class TestDocsRounding(unittest.TestCase):

    def setUp(self):
        self.css = mirror_docs_ui.CSS

    def test_cards_use_large_radius_token(self):
        self.assertIn(".pick{display:block;padding:12px 14px;border-radius:var(--r-lg)", self.css)
        self.assertIn(".more{margin:16px 16px 0;padding:12px 14px;border:1px solid var(--line);border-radius:var(--r-lg)", self.css)
        self.assertIn(".hl{list-style:none;margin:0 12px;padding:0;border:1px solid var(--line);border-radius:var(--r-lg)", self.css)
        self.assertIn(".pin-empty{", self.css)
        self.assertIn("border-radius:var(--r-lg);color:var(--mute)", self.css)

    def test_compact_controls_use_small_radius_token(self):
        self.assertIn(".tg{flex:none;display:inline-flex;align-items:center;height:19px;padding:0 6px;border-radius:var(--r-sm)", self.css)
        self.assertIn(".toc a{display:block;padding:6px 8px;border-radius:var(--r-sm)", self.css)
        self.assertIn(".tcx{display:flex;align-items:center;gap:8px;width:100%;flex:none;margin-bottom:6px;padding:6px 8px;border:0;border-radius:var(--r-sm)", self.css)
        self.assertIn(".meta .rep{display:inline-flex;align-items:center;gap:4px;height:22px;padding:0 8px;border-radius:var(--r-sm)", self.css)

    def test_form_input_matches_ledger_padding(self):
        self.assertIn("input.q{display:block;box-sizing:border-box;width:calc(100% - 24px);margin:10px 12px 0;min-height:38px;border:0;border-radius:var(--r);background:var(--sunk);padding:8px 12px", self.css)
        self.assertIn("padding:8px 12px", self.css)

    def test_pill_buttons_stay_capsule(self):
        self.assertIn(".cab button{", self.css)
        self.assertIn(".abar button,.abar a{", self.css)
        self.assertIn("border-radius:999px", self.css)


@unittest.skipUnless(feature_file.has('steward'), '没装管家')
class TestStewardRounding(unittest.TestCase):

    def setUp(self):
        self.css = mirror_steward_css.WORKSPACE_CSS

    def test_cards_use_large_radius_token(self):
        self.assertIn(".st-plan-card{display:flex!important;flex-direction:column;gap:5px;width:100%;min-width:0;text-align:left;padding:12px 14px!important;", self.css)
        self.assertIn("border-radius:var(--r-lg)!important;background:var(--card)!important", self.css)
        self.assertIn(".st-tools>section,.st-tools>#st-skill-list:not(:empty),.st-tools>details{border:1px solid var(--line);background:var(--bg);border-radius:var(--r-lg);padding:12px 14px", self.css)

    def test_form_controls_match_ledger(self):
        self.assertIn(".st-form input,.st-form select,.st-form textarea,#st-search{min-width:0;width:100%;background:var(--sunk);border:1px solid var(--line);border-radius:var(--r);padding:8px 12px", self.css)
        self.assertIn(".st-meta-box{margin-bottom:10px;padding:8px 12px;border-radius:var(--r)", self.css)
        self.assertIn(".st-tools .lform input,.st-tools .lform select{background:var(--sunk);border-color:var(--line);min-height:34px;padding:8px 12px", self.css)
        self.assertIn("#st-cand-search{min-width:0;width:100%;background:var(--sunk);border:1px solid var(--line);border-radius:var(--r);padding:8px 12px", self.css)
        rules = mirror_steward_css.RULES_CSS
        self.assertIn("#st-rules-dialog textarea{box-sizing:border-box;width:100%;resize:vertical;color:var(--fg);background:var(--bg);\n border:1px solid var(--line);border-radius:var(--r);padding:8px 12px", rules)

    def test_buttons_use_radius_tokens_and_keep_pills(self):
        self.assertIn(".st-wrap button{cursor:pointer;border:1px solid transparent;background:transparent;border-radius:var(--r);padding:7px 10px", self.css)
        self.assertIn(".st-wrap .lbtn{background:var(--acc);color:var(--acc-fg);border:0;border-radius:var(--r);min-height:34px", self.css)
        self.assertIn(".st-chip{", self.css)
        self.assertIn("border-radius:999px!important", self.css)
        self.assertIn(".st-mnav button{", self.css)
        self.assertIn("border-radius:999px!important", self.css)


if __name__ == "__main__":
    unittest.main()
