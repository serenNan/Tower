"""缺归属的会话：确认框里选「工作/个人」，未选不能确认；选了先写回台账再建作业。

台账已有 hub 就忽略请求里的选择（不覆盖、不重复写台账）；不按 space 猜归属。
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tests.park_wiring_fixture import Base, PANE, REAL_SID  # noqa: E402

import tower_plugins.parking.mirror_park_api as api  # noqa: E402
import tower_plugins.parking.mirror_park_button as btn  # noqa: E402
import tower_plugins.parking.mirror_park_state as st  # noqa: E402
import tower_plugins.parking.park_ledger as park_ledger  # noqa: E402
import tower_plugins.parking.park_store as ps  # noqa: E402


class HubBase(Base):
    """台账里那条任务没有 hub（老记录或刚建）；台账写回换成记账的假 subprocess。"""

    def setUp(self):
        super().setUp()
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        data['tasks'][0].pop('hub', None)
        self.ledger.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        self.runs = []
        self.sub = mock.Mock()
        self.sub.run = self.fake_run
        patcher = mock.patch.object(park_ledger, 'subprocess', self.sub)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, argv, **_kw):
        self.runs.append(list(argv))
        return mock.Mock(returncode=0, stdout='', stderr='')

    def post(self, body=None):
        handler = mock.Mock()
        api.post_park(handler, PANE, {'confirm': True} if body is None else body)
        return handler.reply.call_args[0][0], handler.reply.call_args[0][1]


class HubStateTest(HubBase):
    def test_state_reports_missing_hub_but_stays_clickable(self):
        got = st.park_state(PANE, pane=self.pane_row())
        self.assertTrue(got['eligible'], got)
        self.assertTrue(got['need_hub'], '缺归属要告诉前端加单选，不能因此把按钮变灰')

    def test_state_with_hub_does_not_need_choice(self):
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        data['tasks'][0]['hub'] = 'work'
        self.ledger.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        got = st.park_state(PANE, pane=self.pane_row())
        self.assertTrue(got['eligible'], got)
        self.assertFalse(got['need_hub'])


class HubPostTest(HubBase):
    def test_missing_hub_without_choice_is_refused_before_any_write(self):
        code, body = self.post()
        self.assertEqual(code, 409, body)
        self.assertEqual(json.loads(body)['reason'], '请选择工作或个人')
        self.assertEqual(self.jobs(), [], '没选归属就不能建作业')
        self.assertEqual(self.runs, [], '也不能动台账')

    def test_choice_is_written_back_to_ledger_before_creating_the_job(self):
        code, body = self.post({'confirm': True, 'hub': 'personal'})
        self.assertEqual(code, 202, body)
        self.assertEqual(len(self.runs), 1, self.runs)
        argv = self.runs[0]
        self.assertEqual(argv[1:], [str(park_ledger.tasks_py()), 'set', '1', '--hub', 'personal'])
        meta = ps.load(json.loads(body)['park_id'])[0]
        self.assertEqual(meta['task']['hub'], 'personal')

    def test_only_work_or_personal_is_accepted(self):
        for bad in ('', 'Work', 'both', 'work; rm -rf /'):
            code, body = self.post({'confirm': True, 'hub': bad})
            self.assertEqual(code, 400, (bad, body))
            self.assertIn('work', body)
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.runs, [])

    def test_unknown_body_keys_are_still_refused(self):
        code, body = self.post({'confirm': True, 'hub': 'work', 'pane': 'w3J:p9'})
        self.assertEqual(code, 400, body)
        self.assertEqual(self.jobs(), [])

    def test_existing_hub_ignores_the_body_choice(self):
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        data['tasks'][0]['hub'] = 'work'
        self.ledger.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        code, body = self.post({'confirm': True, 'hub': 'personal'})
        self.assertEqual(code, 202, body)
        self.assertEqual(self.runs, [], '台账已有归属就不该再写一次')
        self.assertEqual(ps.load(json.loads(body)['park_id'])[0]['task']['hub'], 'work')

    def test_status_code_comes_from_the_error_not_from_the_chinese_text(self):
        """改文案不能改状态码：resolve 返回 Refused(code) 就该按 code 回，不靠「请选择」子串。"""
        import tower_plugins.parking.park_hub as park_hub
        task = {'id': '1', 'title': 'x'}
        for reason, code in (('归属没定下来', 409), ('台账暂时读不了', 503)):
            refused = park_hub.Refused(reason, code)
            with mock.patch.object(park_hub, 'resolve', return_value=(task, refused)):
                got, body = self.post({'confirm': True, 'hub': 'work'})
            self.assertEqual(got, code, (reason, body))
            self.assertEqual(json.loads(body)['reason'], reason)
            self.assertEqual(self.jobs(), [])

    def test_resolve_reports_its_own_code(self):
        import tower_plugins.parking.park_hub as park_hub
        task, refused = park_hub.resolve({'id': '1'}, '')
        self.assertIsNone(task.get('hub'))
        self.assertEqual((refused.code, refused.reason), (409, '请选择工作或个人'))
        self.sub.run = lambda argv, **_kw: mock.Mock(returncode=1, stdout='', stderr='台账坏')
        _, refused = park_hub.resolve({'id': '1'}, 'work')
        self.assertEqual(refused.code, 503)

    def test_ledger_write_failure_refuses_instead_of_parking_without_hub(self):
        self.sub.run = lambda argv, **_kw: mock.Mock(returncode=1, stdout='', stderr='台账坏')
        code, body = self.post({'confirm': True, 'hub': 'work'})
        self.assertEqual(code, 503, body)
        self.assertIn('台账', body)
        self.assertEqual(self.jobs(), [])


class HubDialogTest(unittest.TestCase):
    def test_dialog_offers_two_choices_and_blocks_confirm_until_chosen(self):
        html = btn.dialog({'eligible': True, 'need_hub': True})
        self.assertIn('name="pk-hub"', html)
        self.assertIn('value="work"', html)
        self.assertIn('value="personal"', html)
        self.assertIn('>工作<', html)
        self.assertIn('>个人<', html)
        self.assertIn('class="pk-ok" disabled', html)

    def test_dialog_without_missing_hub_has_no_choice(self):
        html = btn.dialog({'eligible': True})
        self.assertNotIn('pk-hub', html)
        self.assertNotIn('class="pk-ok" disabled', html)


class NumberlessHubTest(HubBase):
    """没编号的线（如 #2B）：选择只用于找总管，不写台账。"""

    def setUp(self):
        super().setUp()
        data = json.loads(self.ledger.read_text(encoding='utf-8'))
        data['tasks'] = []
        self.ledger.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        con = sqlite3.connect(self.db)
        con.execute('DELETE FROM agent_parents')  # 没父子登记才算「只能靠名字找总管」
        con.commit()
        con.close()
        self.agents['w3J:p9'] = 'claude'
        self.labels['w3J:p9'] = '工作总管'
        self.sids['w3J:p9'] = 'hub-work-sid'

    def test_state_asks_for_hub_so_it_can_be_routed(self):
        got = st.park_state(PANE, pane=self.pane_row())
        self.assertTrue(got['eligible'], got)
        self.assertTrue(got['need_hub'], got)

    def test_choice_routes_to_the_hub_and_leaves_the_ledger_alone(self):
        code, body = self.post({'confirm': True, 'hub': 'work'})
        self.assertEqual(code, 202, body)
        self.assertEqual(self.runs, [], '没编号的线不该写台账')
        meta = ps.load(json.loads(body)['park_id'])[0]
        self.assertEqual((meta['task']['hub'], meta['approval_kind'], meta['origin']['parent_session']),
                         ('work', 'manager', 'hub-work-sid'))

    def test_names_left_by_other_tests_do_not_rename_the_hub(self):
        """别的测试在共用的显示名文件里给同一个窗格起过名，不能盖掉这里的「工作总管」。"""
        shared = Path(tempfile.mkdtemp(dir=self.tmp)) / 'session-meta.json'
        shared.write_text(json.dumps({'migrated': True, 'sids': {}, 'panes': {'w3J:p9': {'name': '#1 别的线'}}}), encoding='utf-8')
        with mock.patch.dict(os.environ, {'TOWER_SESSION_META_FILE': str(shared)}):
            other = type(self)('test_choice_routes_to_the_hub_and_leaves_the_ledger_alone')
            result = other.run()
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)

    def test_offline_hub_falls_back_to_the_user(self):
        self.agents.pop('w3J:p9')
        code, body = self.post({'confirm': True, 'hub': 'personal'})
        self.assertEqual(code, 202, body)
        meta = ps.load(json.loads(body)['park_id'])[0]
        self.assertEqual((meta['approval_kind'], meta['approval_note']),
                         ('user', '个人总管不在线，改由你确认'))


if __name__ == '__main__':
    unittest.main()
