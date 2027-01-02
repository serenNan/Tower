"""提醒 UI：独立页面注入、转义、时间计算与待办 CAS 编辑，不访问真实文件。"""
import os
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.remind.mirror_ui_remind as ui
import tower_plugins.todo.mirror_backlog_ui as backlog


class TestReminderUi(unittest.TestCase):
    def test_inject_is_idempotent_and_keeps_body_token(self):
        h = '<html><head></head><body data-csrf="token"><main></main></body></html>'
        got = ui.inject(h)
        self.assertEqual(ui.inject(got), got)
        self.assertIn('id="remind-runtime"', got)
        self.assertIn('data-csrf="token"', got)
        for label in ('30 分钟', '1 小时', '2 小时', '明早 9 点', '自定义…', '打开会话', '10 分钟后', '完成'):
            self.assertIn(label, got)

    def test_byte_html_preserves_type_and_invalid_utf8_is_left_alone(self):
        page = '<html><head></head><body>讲解页</body></html>'.encode()
        got = ui.inject(page, 'csrf')
        self.assertIsInstance(got, bytes)
        self.assertIn(b'id="remind-runtime"', got)
        self.assertIn('讲解页'.encode(), got)
        self.assertEqual(ui.inject(got, 'csrf'), got)
        self.assertEqual(ui.inject(b'\xff<html>'), b'\xff<html>')

    def test_snapshot_version_never_replaces_csrf_and_injected_pages_get_token(self):
        self.assertNotIn('rmToken=data.tok', ui.JS)
        self.assertIn('rmToken=document.body.dataset.csrf', ui.JS)
        page = ui.inject('<html><head></head><body></body></html>', 'csrf<&"')
        self.assertIn('data-csrf="csrf&lt;&amp;&quot;"', page)

    def test_loop_skips_fetch_while_tab_hidden(self):
        loop = ui.JS[ui.JS.index('function rmLoop('):]
        self.assertIn('document.hidden?Promise.resolve():rmLoad()', loop)  # 切到后台只空转，不请求
        self.assertIn("if(!document.hidden)rmLoad()", ui.JS)  # 回到前台立即补一次

    def test_button_is_accessible(self):
        self.assertIn('aria-label="设置提醒"', ui.button())
        self.assertIn('aria-expanded="false"', ui.button())

    def test_alarm_is_line_svg_not_emoji(self):
        self.assertIn('viewBox="0 0 24 24"', ui.ALARM)
        self.assertIn('<svg', ui.button())
        self.assertNotIn('\u23f0', ui.button() + ui.JS + ui.CSS)
        self.assertNotIn('\u23f0', backlog._li(0, False, 'x'))

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_time_presets_use_beijing_clock_in_other_browser_timezones(self):
        code = ui.HELPERS + r'''
var now=new Date('2026-10-23T23:45:00+08:00'),out=[30,60,120,'morning'].map(x=>rmAt(x,now));
console.log(JSON.stringify({minutes:out.slice(0,3).map(x=>(x-now.getTime()/1000)/60),morning:new Date(out[3]*1000+28800000).getUTCHours(),day:new Date(out[3]*1000+28800000).getUTCDate(),past:rmCustom('2020-01-01T12:00',now),label:rmLeft(out[0],now.getTime()/1000),custom:rmCustom('2026-10-24T09:00',now)===out[3]}));
'''
        p = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=10, env={**os.environ, 'TZ': 'America/Los_Angeles'})
        self.assertEqual(p.returncode, 0, p.stderr)
        got = json.loads(p.stdout)
        self.assertEqual(got, {'minutes': [30, 60, 120], 'morning': 9, 'day': 24, 'past': None, 'label': '30分钟后', 'custom': True})

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_snapshot_then_post_keeps_csrf_and_old_notification_cannot_ack_new_time(self):
        apply = ui.JS[ui.JS.index('function rmApply('):ui.JS.index('function rmNoticeClear(')]
        post = ui.JS[ui.JS.index('function rmPost('):ui.JS.index('function rmDecorate(')]
        setup = r"""
var rmItems=[],rmHash=null,rmToken='original-csrf',rmGeneration=0,headers;
function rmDecorate(){}function rmModal(){}function rmNoticeCheck(){return false}
function fetch(url,options){headers=options.headers;return Promise.resolve({ok:true,json:()=>Promise.resolve({items:[],tok:'second-version'})})}
"""
        action = r"""
rmApply({items:[],tok:'first-version'});
rmPost({op:'ack',id:'r1',at:100}).then(()=>console.log(JSON.stringify({csrf:headers['X-Board-Token'],match:rmNoticeMatches({id:'r1',at:100,due:true},'r1',100),old:rmNoticeMatches({id:'r1',at:200,due:true},'r1',100),future:rmNoticeMatches({id:'r1',at:100,due:false},'r1',100)})));
"""
        p = subprocess.run(['node', '-e', setup + ui.HELPERS + apply + post + action], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), {'csrf': 'original-csrf', 'match': True, 'old': False, 'future': False})

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_pane_clock_ignores_acknowledged_past_and_selects_next_reminder(self):
        code = ui.HELPERS + r"""
var rows=[{id:'old',pane:'p',at:50,due:false},{id:'later',pane:'p',at:400,due:false},{id:'next',pane:'p',at:300,due:false}];
console.log(JSON.stringify([rmForPane(rows,'p',100).id,rmForPane([rows[0]],'p',100)||null,rmForPane([{id:'due',pane:'p',at:50,due:true}],'p',100).id]));
"""
        p = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), ['next', None, 'due'])

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_mobile_popover_stays_inside_viewport(self):
        code = ui.HELPERS + "console.log(JSON.stringify(rmPlacement({right:268,bottom:37},294,277,390,844)))"
        p = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), {'left': 12, 'top': 45})

    def test_narrow_screen_shows_only_alarm_icon_and_keeps_countdown_in_label(self):
        narrow = ui.CSS.split('@media(max-width:600px){')[-1]
        self.assertIn('.remind-btn .rm-label{display:none}', narrow)
        self.assertIn('.remind-btn.on{width:34px', narrow)
        self.assertIn("b.setAttribute('aria-label'", ui.JS)
        self.assertIn('rmLeft(item.at)', ui.JS.split("b.setAttribute('aria-label'")[1].split('}')[0])

    def test_narrow_top_bar_gives_title_room(self):
        import tower_app.features.web.chat.mirror_ui_kit as kit
        narrow = kit.KIT_CSS.split('@media (max-width:600px){')[-1]
        for rule in ('.head .acts{gap:2px}', '.head .pill.ico{width:30px}', '.sw{gap:4px;padding:0 4px;overflow:hidden}'):
            self.assertIn(rule, narrow)

    def test_narrow_top_bar_hides_open_out_and_materials(self):
        import tower_app.features.web.chat.mirror_ui_kit as kit
        narrow = kit.KIT_CSS.split('@media (max-width:600px){')[-1]
        self.assertIn('.head #docdir,.head #matbtn{display:none}', narrow)

    def test_status_row_labels_never_wrap_and_mode_label_truncates(self):
        import tower_app.features.web.chat.mirror_ui_mode as mode
        import tower_plugins.git_changes.mirror_ui_git as git
        self.assertIn('#gitmeta summary>*{white-space:nowrap;flex:none}', git.CSS)
        self.assertIn('flex-wrap:wrap', git.CSS.split('.gitbar{')[1].split('}')[0])
        css = mode.MODE_CSS.split('.mdl{')[1].split('}')[0]
        for rule in ('min-width:0', 'overflow:hidden', 'text-overflow:ellipsis', 'white-space:nowrap', 'max-width:100%'):
            self.assertIn(rule, css)

    def test_custom_time_is_two_inputs_not_datetime_local(self):
        import tower_plugins.todo.mirror_ui_todo_edit as todo
        self.assertNotIn('datetime-local', ui.HTML + ui.JS + todo.JS)
        self.assertIn('<input type="date" id="rm-date"', ui.HTML)
        self.assertIn('<input type="time" id="rm-time" step="300"', ui.HTML)
        self.assertIn('name="date" type="date"', todo.JS)
        self.assertIn('name="time" type="time" step="300"', todo.JS)

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_date_and_time_join_to_the_original_value_and_default_to_next_5_minutes(self):
        code = ui.HELPERS + r'''
var now=new Date('2026-10-23T23:58:10+08:00'),v=rmLocal(rmSlot(now)).split('T');
console.log(JSON.stringify({d:v[0],t:v[1],joined:rmJoin('2026-10-24','09:05'),empty:rmJoin('','09:05'),at:rmCustom(rmJoin('2026-10-24','09:00'),now),ref:rmCustom('2026-10-24T09:00',now),exact:rmLocal(rmSlot(new Date('2026-10-23T10:00:00+08:00')))}));
'''
        p = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=10, env={**os.environ, 'TZ': 'America/Los_Angeles'})
        self.assertEqual(p.returncode, 0, p.stderr)
        got = json.loads(p.stdout)
        self.assertEqual((got['d'], got['t'], got['joined'], got['empty']), ('2026-10-24', '00:00', '2026-10-24T09:05', ''))
        self.assertEqual(got['at'], got['ref'])
        self.assertEqual(got['exact'], '2026-10-23T10:05')

    def test_todo_editor_uses_reminder_details_and_escapes(self):
        detail = {'text': '<b>催客户</b>', 'at': 1792816200, 'task': 5, 'id': 'r1', 'pane': 'w3:p5', 'name': '#5 客户'}
        from tower_plugins.remind import mirror_remind_store as rstore
        with mock.patch.object(rstore, 'details', return_value=detail):
            h = backlog._li(0, False, '<b>催客户</b> ⏰ metadata')
        self.assertNotIn('<b>催客户</b>', h)
        self.assertIn('&lt;b&gt;催客户&lt;/b&gt;', h)
        self.assertIn('data-op="edit"', h)
        self.assertIn('class="td-remind"', h)
        self.assertNotIn('\u23f0 ', h.split('td-remind')[1].split('</span>')[0])
        self.assertIn('/s/w3%3Ap5', h)

    def test_todo_edit_preserves_compare_and_swap_and_rejects_extra_keys(self):
        d = {'op': 'edit', 'i': 0, 't': 'old full line', 'text': 'new', 'at': '', 'pane': ''}
        from tower_plugins.remind import mirror_remind_store as rstore
        with mock.patch.object(rstore, 'edit_todo', return_value=True) as edit, mock.patch.object(backlog, 'body', return_value='updated'):
            self.assertEqual(backlog.post(d)[0], 200)
            edit.assert_called_once_with(0, 'old full line', 'new', '', '')
            self.assertEqual(backlog.post(dict(d, evil=1))[0], 400)


if __name__ == '__main__':
    unittest.main()
