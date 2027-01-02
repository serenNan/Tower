import unittest

from tower_app.features.web.chat.mirror_history_edit import EDIT_CSS, EDIT_JS


class HistoryButtonOrderTest(unittest.TestCase):
    def test_confirm_on_top_with_theme_color(self):
        self.assertIn(".history-confirm .row{display:flex;flex-direction:column;gap:8px}", EDIT_CSS)
        self.assertIn(".history-confirm .ab.pri{background:var(--acc);color:var(--acc-fg);border-color:var(--acc);font-weight:600}", EDIT_CSS)

    def test_confirm_appended_before_cancel_and_cancel_focused(self):
        tail = EDIT_JS[EDIT_JS.index("var dialog=rwEl('dialog'"):]
        self.assertLess(tail.index("actions.appendChild(confirm)"), tail.index("actions.appendChild(cancel)"))
        self.assertIn("dialog.appendChild(actions)", tail)
        self.assertIn("rwEl('button','ab pri','确认回退并编辑')", tail)
        self.assertIn("rwEl('button','ab sec','取消')", tail)
        self.assertIn("dialog.showModal();cancel.focus()", tail)
        self.assertNotIn("confirm.focus()", tail)

    def test_cancel_still_closes_dialog(self):
        tail = EDIT_JS[EDIT_JS.index("var cancel=rwEl"):]
        self.assertIn("cancel.onclick=function(){dialog.close()}", tail)


if __name__ == '__main__':
    unittest.main()
