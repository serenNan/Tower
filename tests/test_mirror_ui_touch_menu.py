"""会话列表手机长按出菜单：有台账的行带紧急三档（仍走 /ledger/tag）+ 置顶项，无台账只带置顶项（复用行内 .pin 的 /pins 通道）；
长按松手不导航、不误点菜单首项；滚列表撤掉长按、滚动或点外部关菜单。桌面右键三项由 test_mirror_ui_linetag 覆盖。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.chat.mirror_sessions_ui import CSS, JS  # noqa: E402
from tower_app.features.web.home.mirror_ui_linetag import LT_JS  # noqa: E402
from tower_app.features.web.home.mirror_ui_pin import PIN_JS  # noqa: E402
from tower_app.features.web.home.mirror_ui_pinsort import SORT_JS  # noqa: E402
from tests import jsguard  # noqa: E402


class TestTouchMenu(unittest.TestCase):
    def test_long_press_menu_offers_tags_and_pin(self):
        for label in ('urgent:"急"', 'normal:"普通"', 'later:"稍后"', '"置顶":"取消置顶"'):
            self.assertIn(label, LT_JS)
        self.assertIn("aria-pressed", LT_JS)  # 当前档带勾

    def test_row_without_ledger_lists_notification_controls(self):
        self.assertNotIn("if(!pb&&!a.dataset.id)return", LT_JS)
        self.assertIn('手机 Bark', LT_JS)
        self.assertIn('电脑桌面', LT_JS)
        self.assertIn('ltOpen(a,sx,sy,true)', PIN_JS)
        # 有台账的行仍出三档；置顶项按 data-on 说反话：on=1 表示"点了就置顶"
        self.assertIn('(a.dataset.id||a.dataset.lpane)?["urgent","normal","later"]', LT_JS)
        self.assertIn('pb.dataset.on==="1"?"置顶":"取消置顶"', LT_JS)

    def test_pinned_row_can_still_reach_menu(self):
        self.assertIn('e.pointerType!=="mouse"&&!e.target.closest(".pin-grip")', SORT_JS)
        self.assertIn('e.target.closest(".pin-grip")', PIN_JS)
        self.assertIn('touch-action:none', CSS[CSS.index('.pin-grip'):])

    def test_pin_choice_not_swallowed_by_long_press_guard(self):
        self.assertIn("lpOpen&&Math.abs(e.clientX-sx)<12", PIN_JS)  # 只吞松手那一下，菜单里的点照常放行

    def test_touchend_swallows_synthetic_mousedown(self):
        # 松手后浏览器会补一条 mousedown 砸在行上：长按成功那次 touchend 必须主动掐掉，否则菜单立刻被关
        self.assertIn('if(lpOpen){held=true;if(e.cancelable)e.preventDefault()}', PIN_JS)
        self.assertIn('{passive:false}', PIN_JS)
        self.assertNotIn('document.addEventListener("mousedown"', LT_JS)  # 关菜单只走 pointerdown，避免重复

    def test_desktop_menu_position_unchanged(self):
        self.assertIn("touch?y-m.offsetHeight-12:y", LT_JS)

    def test_menu_does_not_hijack_scrolling(self):
        self.assertIn("touch-action:manipulation", CSS)

    def test_pin_item_reuses_existing_write_channel(self):
        # 菜单里的置顶按钮自带 data-pin/data-on，直接命中 document 上已有的 [data-pin] 写入口；
        # 转发已分离的行内按钮在轮询换行后会失效（不再冒泡到 document）
        self.assertIn("pi.dataset.pin=pb.dataset.pin", LT_JS)  # 值走 dataset，不拼进 innerHTML（原值已 HTML 转义）
        self.assertNotIn("pb.click()", LT_JS)
        self.assertIn('fetch("/pins"', PIN_JS)
        self.assertIn('if(b.classList.contains("pinic"))b.title="失败，重试";else b.textContent="失败，重试"', PIN_JS)  # 失败仍有可见反馈

    def test_failure_keeps_menu_for_retry(self):
        self.assertIn("if(k.classList.contains(\"pinitem\"))return;", LT_JS)  # 置顶项不先关菜单，成功才关

    def test_multitouch_moves_nothing(self):
        self.assertIn("if(e.touches.length>1){clearTimeout(lp);lp=null;if(typeof pCancel===\"function\")pCancel();return}", PIN_JS)

    def test_release_does_not_tap_through(self):
        self.assertIn("if(lpOpen)", PIN_JS)  # 长按后松手那次 click 直接吞掉
        self.assertIn('held&&e.target.closest("a")', PIN_JS)  # 左滑/长按都不进会话

    def test_scroll_cancels_long_press_and_closes_menu(self):
        self.assertIn("clearTimeout(lp)", PIN_JS)
        self.assertIn('document.querySelector(".side")', LT_JS)  # 滚动容器是 .side，scroll 不冒泡
        self.assertIn('"scroll",ltClose', LT_JS)
        self.assertNotIn("lockScroll", PIN_JS)  # 不全局阻止滚动

    def test_scripts_valid_and_no_undefined_calls(self):
        js = jsguard.scripts(JS)[0]
        self.assertEqual([n for n in jsguard.undefined_calls(js) if n.startswith(("lt", "lp"))], [])
        for s in jsguard.scripts(JS):
            self.assertEqual(jsguard.check_syntax(s), "")


if __name__ == "__main__":
    unittest.main()
