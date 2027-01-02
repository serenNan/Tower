"""rewind 前端键盘链路：单 Esc 只打断、窗口内第二下只打断一次且等 stop settle 后才开浮层、
stop 失败绝不 open、切 pane 时旧意图不影响新会话。浮层渲染断言在 test_rewind_modal_js_modal.py。

用 node 跑**真实** `window.tnEsc` 链（含 ESC_JS 包装）+ 假 DOM；不启浏览器、不连真实 pane。
"""
import unittest

from tests.rewind_modal_harness import (HARNESS, HAS_NODE, REW_CSS, REW_JS, ESC_JS,
                                       opens, picks, run_js, stops)


@unittest.skipUnless(HAS_NODE, "没有 node")
class TestSingleEscAlwaysInterrupts(unittest.TestCase):
    """用户定的交互：单 Esc = 打断。刚发过话也不许改道去 undo 撤回。"""

    def test_recent_send_still_interrupts_not_undo(self):
        got = run_js("(async function(){esLast={p:P,t:'刚发的话',at:Date.now()};t.value='';"
                     "esc();await flush();return {calls:calls,tv:t.value}})()")
        self.assertEqual(len(stops(got["calls"])), 1, got)
        self.assertEqual([c for c in got["calls"] if c["u"].endswith("/undo")], [], got)
        self.assertEqual(opens(got["calls"]), [], got)
        self.assertEqual(got["tv"], "", got)  # esc 不回填、不改草稿

    def test_undo_still_reachable_by_its_own_button(self):
        """undo 没被删：气泡上的「重试撤回」按钮仍然调 esUndo。"""
        self.assertIn("retry.onclick=function(){esUndo(s)}", ESC_JS)

    def test_first_esc_interrupts_immediately(self):
        got = run_js("(async function(){esc();await flush();return calls})()")
        self.assertEqual(len(stops(got)), 1, got)
        self.assertEqual(opens(got), [], got)

    def test_idle_session_does_not_interrupt(self):
        got = run_js("(async function(){LAST.status='空闲';esc();await flush();return calls})()")
        self.assertEqual(stops(got), [], got)

    def test_open_menu_takes_the_first_esc(self):
        """点开「更多」、番茄钟、通知后光标还在输入框里：第一下 Esc 留给小窗自己收起，不停会话；收起后再按才停。"""
        got = run_js("(async function(){var seen='',up=true;document.querySelectorAll=function(q){seen=q;return up?[{checkVisibility:function(){return true}}]:[]};"
                     "var e={key:'Escape',preventDefault:function(){e.no=1},stopImmediatePropagation:function(){e.cut=1}};"
                     "var took=window.tnEsc(e);await flush();var first=calls.length;up=false;now+=100;esc();await flush();"
                     "return {took:took,no:e.no||0,cut:e.cut||0,first:first,calls:calls,seen:seen}})()")
        self.assertEqual((got["took"], got["no"], got["cut"], got["first"]), (True, 0, 0, 0), got)  # 事件要继续传下去，小窗才听得到
        self.assertEqual(len(stops(got["calls"])), 1, got)
        self.assertEqual(opens(got["calls"]), [], got)  # 关小窗那一下不算双击的第一下
        for menu in (".head .menu[open]", ".tn-pomo-pop", ".notify-menu", ".lt-menu", ".tbctx", ".qd", "#docslist", "#rm-pop", "[role=menu]"):
            self.assertIn(menu, got["seen"])

    def test_hidden_menu_does_not_hold_back_esc(self):
        for gone in ("{checkVisibility:function(){return false}}", "{getClientRects:function(){return []}}"):  # 后一种：iOS 17.4 以前没有 checkVisibility
            got = run_js("(async function(){document.querySelectorAll=function(){return [" + gone + "]};"
                         "esc();await flush();return calls})()")
            self.assertEqual(len(stops(got)), 1, got)

    def test_composition_and_repeat_do_nothing(self):
        got = run_js("(async function(){esc({composing:true});esc({repeat:true});await flush();return calls})()")
        self.assertEqual(got, [])


@unittest.skipUnless(HAS_NODE, "没有 node")
class TestSecondEscWaitsForStop(unittest.TestCase):
    def test_second_esc_only_interrupts_once(self):
        got = run_js("(async function(){esc();await flush();LAST.status='空闲';now+=200;esc();await flush();return calls})()")
        self.assertEqual(len(stops(got)), 1, got)
        self.assertEqual(len(opens(got)), 1, got)

    def test_does_not_open_before_stop_settles(self):
        """stop 还没回来就按第二下：不能抢在 stop 之前 open。"""
        got = run_js("(async function(){deferStop=true;esc();await flush();LAST.status='空闲';now+=200;esc();"
                     "await flush();drain();await flush();"
                     "var before=opens(calls).length;stopQ.res();await flush();await flush();"
                     "return {before:before,after:opens(calls).length}})()")
        self.assertEqual(got["before"], 0, got)
        self.assertEqual(got["after"], 1, got)

    def test_stop_failure_never_opens(self):
        got = run_js("(async function(){stopReply={ok:false,status:409,txt:'打断失败'};esc();await flush();"
                     "LAST.status='空闲';now+=200;esc();await flush();drain();await flush();"
                     "return {calls:calls,note:note.textContent}})()")
        self.assertEqual(opens(got["calls"]), [], got)
        self.assertIn("打断失败", got["note"])

    def test_network_failure_never_opens(self):
        got = run_js("(async function(){stopReply={ok:false,status:0,txt:''};"
                     "var realFetch=fetch;fetch=function(u,o){if(/\\/stop$/.test(u))return Promise.reject(new Error('boom'));"
                     "return realFetch(u,o)};esc();await flush();LAST.status='空闲';now+=200;esc();await flush();drain();await flush();"
                     "return {calls:calls,note:note.textContent}})()")
        self.assertEqual(opens(got["calls"]), [], got)

    def test_still_running_keeps_waiting_then_gives_up(self):
        # 本页刚打断过时有宽限（见 test_feed_lag_after_own_interrupt_still_opens）；没有宽限、会话又一直「在跑」才会一直等到放弃
        got = run_js("(async function(){rwSt={at:0,want:true};rwTyped=0;rwArm();await flush();drain();await flush();"
                     "return {calls:calls,note:note.textContent}})()")
        self.assertEqual(opens(got["calls"]), [], got)
        self.assertIn("稍后", got["note"])

    def test_outside_window_is_new_single_esc(self):
        got = run_js("(async function(){esc();await flush();now+=900;esc();await flush();return calls})()")
        self.assertEqual(len(stops(got)), 2, got)
        self.assertEqual(opens(got), [], got)

    def test_window_boundary_is_400ms(self):
        inside = run_js("(async function(){esc();await flush();LAST.status='空闲';now+=390;esc();await flush();return calls})()")
        outside = run_js("(async function(){esc();await flush();LAST.status='空闲';now+=410;esc();await flush();return calls})()")
        self.assertEqual(len(opens(inside)), 1, inside)
        self.assertEqual(opens(outside), [], outside)


@unittest.skipUnless(HAS_NODE, "没有 node")
class TestOpenReadiness(unittest.TestCase):
    """前端就绪判据（LAST/canStop，feed 滞后）与后端（pane.status，实时）不同步：
    刚被本页打断过的一段窗口内放开就绪，其它原因一律不重试。"""

    def test_feed_lag_after_own_interrupt_still_opens(self):
        """打断成功但 feed 还没刷新（LAST 仍「在跑」）：不应被自己挡在门外。"""
        got = run_js("(async function(){esc();await flush();now+=200;esc();await flush();drain();await flush();"
                     "return {opens:opens(calls),stops:stops(calls)}})()")
        self.assertEqual(len(got["opens"]), 1, got)
        self.assertEqual(len(got["stops"]), 1, got)

    def test_readiness_window_is_finite(self):
        """宽限有上限：超过 RW_TYPED 就回到「还得等」，不能永久放行。"""
        got = run_js("(async function(){esc();await flush();now+=RW_TYPED+1;LAST.status='在跑';"
                     "return rwReady()})()")
        self.assertFalse(got)

    def test_busy_409_is_retried_briefly(self):
        """「还在跑」可能只是 feed 滞后：限次重试，不是一次就放弃。"""
        got = run_js("(async function(){openReply={status:409,txt:'会话还在跑'};"
                     "esc();await flush();LAST.status='空闲';now+=200;esc();await flush();drain();await flush();"
                     "return {opens:opens(calls)}})()")
        self.assertGreater(len(got["opens"]), 1, got)
        self.assertLessEqual(len(got["opens"]), 11, got)  # RW_MAX 上限，不会无限重试

    def test_busy_retry_gives_up_with_readable_note(self):
        got = run_js("(async function(){openReply={status:409,txt:'会话还在跑'};"
                     "esc();await flush();LAST.status='空闲';now+=200;esc();await flush();"
                     "for(var i=0;i<40;i++){drain();await flush()}"
                     "return {opens:opens(calls),note:note.textContent}})()")
        self.assertIn("还在跑", got["note"], got)

    def test_non_busy_409_is_reported_not_retried(self):
        """树不在屏上/草稿/认不出屏这类 409 重试也不会有别的结果：只报原文，不重试。"""
        got = run_js("(async function(){openReply={ok:false,status:409,txt:'Session Tree 已经不在屏幕上了'};"
                     "esc();await flush();LAST.status='空闲';now+=200;esc();await flush();drain();await flush();"
                     "return {opens:opens(calls),note:note.textContent}})()")
        self.assertEqual(len(got["opens"]), 1, got)  # 只发了一次，没有重试
        self.assertIn("Session Tree", got["note"])

    def test_shut_clears_readiness_window(self):
        got = run_js("(async function(){esc();await flush();rwShut(true);return rwTyped})()")
        self.assertEqual(got, 0)


@unittest.skipUnless(HAS_NODE, "没有 node")
class TestMountSwitchesPane(unittest.TestCase):
    def test_remount_replaces_modal_and_drops_pending_intent(self):
        got = run_js("(async function(){esc();await flush();now+=200;esc();await flush();"
                     "var first=rwP;P='other';t.value='';mounts.forEach(function(m){m()});"
                     "return {same:rwP===first,on:rwOn,want:rwSt.want,at:rwSt.at,parent:!!rwP.parentNode,"
                     "mask:rwP.className,id:rwP.id}})()")
        self.assertFalse(got["same"], got)
        self.assertFalse(got["on"], got)
        self.assertFalse(got["want"], got)
        self.assertEqual(got["at"], 0)
        self.assertTrue(got["parent"])
        self.assertIn("rwmask", got["mask"])
        self.assertEqual(got["id"], "rwp")

    def test_old_pane_response_does_not_paint_new_pane(self):
        got = run_js("(async function(){deferStop=true;esc();await flush();P='other';mounts.forEach(function(m){m()});"
                     "stopQ.res();await flush();drain();await flush();"
                     "return {opens:opens(calls).length,on:rwOn,note:note.textContent}})()")
        self.assertEqual(got["opens"], 0, got)
        self.assertFalse(got["on"])

    def test_remount_clears_stale_double_esc_state(self):
        got = run_js("(async function(){esc();await flush();LAST.status='空闲';P='other';mounts.forEach(function(m){m()});"
                     "now+=100;esc();await flush();return calls})()")
        # 新 pane 的第一下 Esc 是「单 Esc」：只打断，不算第二下、不开浮层
        self.assertEqual(len(opens(got)), 0, got)


@unittest.skipUnless(HAS_NODE, "没有 node")
class TestPickGuards(unittest.TestCase):
    def _list(self, extra=""):
        return ("rwList({level:'list',kind:'codex',items:[{i:0,id:'turn-1',text:'甲甲',sel:false},"
                "{i:1,id:'turn-2',text:'乙乙',sel:false}]});" + extra)

    def test_double_click_only_one_pick(self):
        got = run_js("(async function(){" + self._list() +
                     "var bs=rwC.querySelectorAll('.rwi');bs[0].onclick();bs[1].onclick();await flush();"
                     "return {picks:picks(calls).length,busy:rwBusy}})()")
        self.assertEqual(got["picks"], 1, got)

    def test_items_disabled_while_pick_in_flight(self):
        got = run_js("(async function(){" + self._list() +
                     "rwC.querySelectorAll('.rwi')[0].onclick();"
                     "var dis=rwC.querySelectorAll('.rwi').every(function(b){return b.disabled});"
                     "await flush();return {disabled:dis,tv:t.value}})()")
        self.assertTrue(got["disabled"], got)
        self.assertEqual(got["tv"], "甲甲")

    def test_late_response_after_close_does_not_touch_ui(self):
        got = run_js("(async function(){t.value='我的草稿';" + self._list() +
                     "rwC.querySelectorAll('.rwi')[0].onclick();rwShut(true);await flush();drain();await flush();"
                     "return {tv:t.value,on:rwOn,note:note.textContent}})()")
        self.assertEqual(got["tv"], "我的草稿", got)
        self.assertFalse(got["on"])
        self.assertNotIn("已回退", got["note"])

    def test_late_response_after_pane_switch_does_not_touch_new_pane(self):
        got = run_js("(async function(){t.value='原草稿';" + self._list() +
                     "rwC.querySelectorAll('.rwi')[0].onclick();P='other';t.value='';mounts.forEach(function(m){m()});"
                     "await flush();await flush();return {tv:t.value,on:rwOn}})()")
        self.assertEqual(got["tv"], "", got)
        self.assertFalse(got["on"])

    def test_structured_done_fills_input_without_act(self):
        got = run_js("(async function(){" + self._list() +
                     "rwC.querySelectorAll('.rwi')[0].onclick();await flush();"
                     "return {calls:calls,tv:t.value,open:rwOn,busy:rwBusy}})()")
        self.assertEqual([c["body"] for c in got["calls"]], [{"op": "pick", "id": "turn-1"}])
        self.assertEqual(got["tv"], "甲甲")
        self.assertFalse(got["open"])
        self.assertFalse(got["busy"])

    def test_pi_no_summary_also_counts_as_restored(self):
        """pi 的成功标志是 No summary：也要记回退快照，不能只认 Restore conversation。"""
        got = run_js("(async function(){"
                     "rwList({level:'list',kind:'pi',items:[{i:0,id:'pi-1',text:'甲',sel:false}]});"
                     "rwC.querySelectorAll('.rwi')[0].onclick();await flush();"
                     "return {tv:t.value,on:rwOn,note:note.textContent}})()")
        self.assertEqual(got["tv"], "乙乙", got)  # 回填用后端 text，不用列表截断文本
        self.assertFalse(got["on"])
        self.assertIn("放回输入框", got["note"])

    def test_failed_pick_never_clips_transcript(self):
        """后端没成功就只报错：不剪裁、不改输入框，绝不伪造已回退。"""
        got = run_js("(async function(){t.value='草稿';"
                     "rwList({level:'list',items:[{i:0,id:'fail',text:'甲',sel:false}]});"
                     "rwC.querySelectorAll('.rwi')[0].onclick();await flush();"
                     "return {tv:t.value,note:note.textContent,cut:rwLoad()}})()")
        self.assertEqual(got["tv"], "草稿", got)
        self.assertIsNone(got["cut"], got)
        self.assertIn("不在当前对话分支", got["note"])

    def test_claude_two_stage_still_sends_text(self):
        got = run_js("(async function(){"
                     "rwList({level:'list',items:[{i:1,text:'乙乙',sel:false}]});"
                     "rwC.querySelectorAll('.rwi')[0].onclick();await flush();"
                     "return calls})()")
        self.assertEqual([c["body"] for c in got], [{"op": "pick", "text": "乙乙"}])

    def test_act_button_not_double_submittable(self):
        got = run_js("(async function(){"
                     "rwList({level:'list',items:[{i:1,text:'乙乙',sel:false}]});"
                     "rwC.querySelectorAll('.rwi')[0].onclick();await flush();"
                     "var acts=rwC.querySelectorAll('.ab');acts[0].onclick();acts[0].onclick();await flush();"
                     "return {acts:calls.filter(function(c){return (c.body||{}).op==='act'}).length,tv:t.value}})()")
        self.assertEqual(got["acts"], 1, got)

    def test_pick_failure_keeps_draft(self):
        got = run_js("(async function(){t.value='我的草稿';"
                     "rwList({level:'list',items:[{i:0,id:'bad',text:'甲甲',sel:false}]});"
                     "rwC.querySelectorAll('.rwi')[0].onclick();await flush();"
                     "return {tv:t.value,note:note.textContent,open:rwOn,busy:rwBusy}})()")
        self.assertEqual(got["tv"], "我的草稿", got)
        self.assertFalse(got["open"])
