"""上级路由：只认现有真数据契约；父 SID 变化但锚点一致仍算同一上级；解析不到就拒，不代发。"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.parking.park_batch as park_batch
import tower_plugins.parking.park_route as pr


def peer(pane, sid, terminal='t1', workspace='w3J', tab='tab1', name=None):
    return {'name': name or ('n-' + pane), 'runtime': 'claude', 'pane': pane, 'session_id': sid,
            'terminal_id': terminal, 'workspace_id': workspace, 'tab_id': tab}


class RouteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / 'msg.sqlite3'
        con = sqlite3.connect(self.db)
        con.executescript("""
            CREATE TABLE agent_parents (child_session TEXT PRIMARY KEY, parent_session TEXT NOT NULL,
                source TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE agent_pane_parents (child_pane TEXT PRIMARY KEY, parent_session TEXT NOT NULL,
                child_anchor TEXT NOT NULL, parent_anchor TEXT NOT NULL, registered_by TEXT NOT NULL,
                updated_at TEXT NOT NULL, invalid_reason TEXT NOT NULL DEFAULT '');
        """)
        con.commit()
        con.close()
        self._old = os.environ.get('TOWER_AGENT_MESSAGES_DB')
        os.environ['TOWER_AGENT_MESSAGES_DB'] = str(self.db)
        self._oldhub = os.environ.get('TOWER_HUB_SESSIONS')
        os.environ.pop('TOWER_HUB_SESSIONS', None)

    def tearDown(self):
        if self._old is None:
            os.environ.pop('TOWER_AGENT_MESSAGES_DB', None)
        else:
            os.environ['TOWER_AGENT_MESSAGES_DB'] = self._old
        if self._oldhub is None:
            os.environ.pop('TOWER_HUB_SESSIONS', None)
        else:
            os.environ['TOWER_HUB_SESSIONS'] = self._oldhub
        self._tmp.cleanup()

    def set_session_parent(self, child, parent):
        con = sqlite3.connect(self.db)
        con.execute("INSERT OR REPLACE INTO agent_parents VALUES (?,?,'set_pane_parent','2026-11-13T00:00:00')",
                    (child, parent))
        con.commit()
        con.close()

    def set_pane_parent(self, child_pane, parent_sid, child_anchor=None, parent_anchor=None, invalid=''):
        child_anchor = child_anchor or peer(child_pane, 'sess-child')
        parent_anchor = parent_anchor or peer('w3J:p0', parent_sid)
        con = sqlite3.connect(self.db)
        con.execute("INSERT OR REPLACE INTO agent_pane_parents VALUES (?,?,?,?,?,'2026-11-13T00:00:00',?)",
                    (child_pane, parent_sid, json.dumps(child_anchor), json.dumps(parent_anchor), parent_sid, invalid))
        con.commit()
        con.close()

    # ---------- 1. 会话级绑定 ----------
    def test_session_parent_wins(self):
        self.set_session_parent('sess-1', 'sess-parent')
        got = pr.resolve(pane='w3J:p1', session='sess-1')
        self.assertEqual((got['verdict'], got['parent_session'], got['via']), ('ok', 'sess-parent', 'agent_parents'))

    # ---------- 2. pane 级锚点绑定 ----------
    def test_pane_anchor_binding_when_parent_sid_changed(self):
        # 父 SID 过期（库里记的是老 sid），但终端/工作区/tab 锚点一致 -> 仍是同一上级
        self.set_pane_parent('w3J:p1', 'sess-old',
                             parent_anchor=peer('w3J:p0', 'sess-old'))
        got = pr.resolve(pane='w3J:p1', session='sess-1',
                         peers=[peer('w3J:p1', 'sess-1'), peer('w3J:p0', 'sess-new')])
        self.assertEqual((got['verdict'], got['parent_session'], got['via']), ('ok', 'sess-new', 'agent_pane_parents'))

    def test_parent_runtime_comes_from_discovered_peer_for_each_route(self):
        for runtime in ('claude', 'codex', 'pi'):
            with self.subTest(runtime=runtime):
                parent = dict(peer('w3J:p0', 'sess-parent'), runtime=runtime)
                self.set_session_parent('sess-1', 'sess-parent')
                self.assertEqual(pr.resolve(pane='w3J:p1', session='sess-1',
                                           peers=[parent])['parent_runtime'], runtime)
                self.set_pane_parent('w3J:p2', 'sess-parent')
                self.assertEqual(pr.resolve(pane='w3J:p2', session='sess-2',
                                           peers=[parent])['parent_runtime'], runtime)
                os.environ['TOWER_HUB_SESSIONS'] = json.dumps({'work': 'sess-parent'})
                self.assertEqual(pr.resolve(pane='w3J:p3', session='sess-3', hub='work',
                                           peers=[parent])['parent_runtime'], runtime)

    def test_pane_binding_rejects_when_anchor_moved(self):
        self.set_pane_parent('w3J:p1', 'sess-old', parent_anchor=peer('w3J:p0', 'sess-old', tab='tab-old'))
        got = pr.resolve(pane='w3J:p1', session='sess-1',
                         peers=[peer('w3J:p1', 'sess-1'), peer('w3J:p0', 'sess-new', tab='tab-new')])
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('锚点', got['reason'])

    def test_pane_name_only_never_matches(self):
        # 没有任何绑定，只有 pane 名字看起来像别人的子：不许猜
        got = pr.resolve(pane='w3J:p1', session='sess-1',
                         peers=[peer('w3J:p1', 'sess-1'), peer('w3J:p0', 'sess-other')])
        self.assertEqual(got['verdict'], 'ok')
        self.assertEqual(got['approval_kind'], 'user')

    def test_marked_invalid_binding_is_not_used(self):
        self.set_pane_parent('w3J:p1', 'sess-parent', invalid='登记的生命周期锚点已变化')
        got = pr.resolve(pane='w3J:p1', session='sess-1',
                         peers=[peer('w3J:p1', 'sess-1'), peer('w3J:p0', 'sess-parent')])
        self.assertEqual(got['verdict'], 'refuse')

    # ---------- 3. 台账 hub 映射 ----------
    def test_hub_mapping_used_only_when_configured(self):
        os.environ['TOWER_HUB_SESSIONS'] = json.dumps({'work': 'sess-work-hub', 'personal': 'sess-personal-hub'})
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='work')
        self.assertEqual((got['verdict'], got['parent_session'], got['via']), ('ok', 'sess-work-hub', 'hub_config'))
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='personal')
        self.assertEqual(got['parent_session'], 'sess-personal-hub')

    def test_hub_not_configured_uses_user_without_guessing(self):
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='work')
        self.assertEqual(got['verdict'], 'ok')
        self.assertEqual(got['approval_kind'], 'user')
        self.assertEqual(got['approval_note'], '没解析到总管，改由你确认')

    def test_hub_found_by_exact_session_name(self):
        """没人配环境变量时按精确名字找总管：工作分类找工作总管，个人分类找想法总管。"""
        peers = [peer('w3J:p1', 'sess-1'),
                 peer('w3J:p5', 'sess-work', name='工作总管'),
                 peer('w3J:p6', 'sess-personal', name='想法总管')]
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='work', peers=peers)
        self.assertEqual((got['verdict'], got['parent_session'], got['parent_pane'], got['via']),
                         ('ok', 'sess-work', 'w3J:p5', 'hub_name'))
        self.assertEqual(got['approval_kind'], 'manager')
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='personal', peers=peers)
        self.assertEqual((got['parent_session'], got['parent_pane']), ('sess-personal', 'w3J:p6'))

    def test_personal_hub_answers_to_both_names(self):
        """个人总管改名前后两个中文名都算同一条上级，不许因改名认不出。"""
        peers = [peer('w3J:p1', 'sess-1'), peer('w3J:p6', 'sess-personal', name='个人总管')]
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='personal', peers=peers)
        self.assertEqual((got['verdict'], got['parent_session'], got['via']),
                         ('ok', 'sess-personal', 'hub_name'))
        self.assertIn('个人总管', park_batch.HUB_OF_MANAGER)
        self.assertIn('想法总管', park_batch.HUB_OF_MANAGER)

    def test_fix_hub_by_name_resolves_to_the_work_hub(self):
        peers = [peer('w3J:p1', 'sess-1'), peer('w3J:p5', 'sess-work', name='工作总管')]
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='fix', peers=peers)
        self.assertEqual(got['parent_session'], 'sess-work')

    def test_offline_hub_falls_back_to_user_with_its_own_reason(self):
        peers = [peer('w3J:p1', 'sess-1')]
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='work', peers=peers)
        self.assertEqual((got['verdict'], got['approval_kind']), ('ok', 'user'))
        self.assertEqual(got['approval_note'], '工作总管不在线，改由你确认')
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='personal', peers=peers)
        self.assertEqual(got['approval_note'], '个人总管不在线，改由你确认')

    def test_duplicate_hub_names_fall_back_to_user(self):
        peers = [peer('w3J:p1', 'sess-1'),
                 peer('w3J:p5', 'sess-a', name='工作总管'),
                 peer('w3J:p6', 'sess-b', name='工作总管')]
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='work', peers=peers)
        self.assertEqual((got['verdict'], got['approval_kind']), ('ok', 'user'))
        self.assertEqual(got['approval_note'], '工作总管有多个同名会话，改由你确认')

    def test_env_config_wins_over_name_lookup(self):
        os.environ['TOWER_HUB_SESSIONS'] = json.dumps({'work': 'sess-env'})
        peers = [peer('w3J:p1', 'sess-1'), peer('w3J:p5', 'sess-work', name='工作总管')]
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='work', peers=peers)
        self.assertEqual((got['parent_session'], got['via']), ('sess-env', 'hub_config'))

    def test_fix_hub_falls_back_to_work_hub(self):
        os.environ['TOWER_HUB_SESSIONS'] = json.dumps({'work': 'sess-work-hub'})
        got = pr.resolve(pane='w3J:p1', session='sess-1', hub='fix')
        self.assertEqual((got['verdict'], got['parent_session']), ('ok', 'sess-work-hub'))

    # ---------- 4. 无编号 / 常驻会话 ----------
    def test_resident_or_numberless_session_uses_user_confirmation(self):
        got = pr.resolve(pane='w3J:p1', session='sess-1', numberless=True)
        self.assertEqual(got['verdict'], 'ok')
        self.assertEqual(got['approval_kind'], 'user')

    def test_missing_session_refuses(self):
        got = pr.resolve(pane='w3J:p1', session='')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('会话', got['reason'])

    # ---------- 5. 消息发送身份 ----------
    def test_request_uses_real_caller_identity_only(self):
        self.set_session_parent('sess-1', 'sess-parent')
        got = pr.request_args(park_id='p-1', generation='g1', sender='sess-1', parent='sess-parent')
        self.assertEqual(got['verdict'], 'ok')
        self.assertEqual(got['parent_session'], 'sess-parent')  # 只发给真实上级
        self.assertEqual(got['idempotency_key'], 'park:p-1:request:g1:v1')
        self.assertIn('p-1', got['text'])
        # 内容里带着可直接执行的 ready 与 continue（不是只推进到文档就完事）
        self.assertEqual(len(got['commands']), 2)
        self.assertIn('ready', got['commands'][0])
        self.assertIn('continue', got['commands'][1])
        self.assertRegex(got['text'], '非源窗口|别的窗口|本窗口外')

    def test_request_refuses_forged_sender(self):
        got = pr.request_args(park_id='p-1', generation='g1', sender='sess-forged', real='sess-1', parent='sess-parent')
        self.assertEqual(got['verdict'], 'refuse')
        self.assertIn('身份', got['reason'])


if __name__ == '__main__':
    unittest.main()
