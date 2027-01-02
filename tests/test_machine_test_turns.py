"""测试排队：同类先来先跑、一个会话只跑一份。锁目录都是临时的，不碰真队列。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.tools import priority_pytest as probe
from tower_app.features.coordination import heavy_gate as gate
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, priority, turns

ROOT = Path(__file__).resolve().parents[1]
RUN = ("import sys; from tower_app.features.coordination import heavy_gate as g; "
       "g.LOAD_LIMIT = float('inf'); raise SystemExit(g.main(sys.argv[1:]))")  # 不看真实负载，忙时不误报


class Isolated(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {
            'TOWER_TEST_LOCK_DIR': str(self.root), 'TOWER_TEST_MODE_FILE': str(self.root / 'mode'),
            'TOWER_TASKS_FILE': str(self.root / 'tasks.json'), 'TOWER_TEST_LOG': str(self.root / 'log'),
            'TOWER_TEST_HUB': 'personal'}))
        for key in ('QUEUE_START', 'RUN_ID', 'PARENT_TICKET', 'WRAPPED_SOLO', 'UNTHROTTLED', 'TICKET', 'URGENT', 'NESTED', 'BOOSTED'):
            os.environ.pop('TOWER_TEST_' + key, None)
        os.environ.pop('HERDR_PANE_ID', None)
        self.now = time.monotonic()

    def wait(self, ago, hub='personal', pane=None, urgent=False, **env):
        """一份 ago 秒前开始排队的测试。"""
        with mock.patch.dict(os.environ, {**({'HERDR_PANE_ID': pane} if pane else {}), 'TOWER_TEST_URGENT': str(int(urgent)), **env}):
            wait = priority.Wait(hub, start=self.now - ago)
        self.addCleanup(wait.free)
        self.addCleanup(wait.close)
        return wait

    def ask(self, wait, solo=False):
        """来取一次；取到就占着，返回能放掉它的函数。"""
        fds = budget.try_command(self.root, solo, wait)
        if fds is None:
            return None

        def done():
            gate.release(fds)
            fds.clear()
            wait.free()
        self.addCleanup(done)
        return done

    def full(self):
        """占满两个位子。"""
        return [self.ask(self.wait(900)) for _ in range(2)]


class TurnTests(Isolated):
    def test_earlier_arrival_first_even_if_later_polls_first(self):
        for hub in ('personal', 'work'):
            with self.subTest(hub):
                running = self.full()
                early, late = self.wait(60, hub), self.wait(30, hub)
                self.assertIsNone(self.ask(late))
                self.assertIsNone(self.ask(early))
                running[0]()
                running[1]() if hub == 'work' else None  # 工作多一路启动位，执行位要空出来才看得出先后
                self.assertIsNone(self.ask(late))
                self.assertIn('前面还有 1 条', late.reason)
                first = self.ask(early)
                self.assertIsNotNone(first)
                second = self.ask(late)
                for done in (first, second, *running):
                    done and done()
                late.close()

    def test_pytest_start_and_command_share_one_order(self):
        running = self.full()
        early, late = self.wait(60), self.wait(30)
        self.assertIsNone(budget.reserve_workers(2, wait=early))
        self.assertIsNone(self.ask(late))
        for done in running:
            done()
        self.assertIsNone(self.ask(late))
        _, fds, count = budget.reserve_workers(2, wait=early)
        for fd in fds:
            self.addCleanup(os.close, fd)
        self.assertEqual(count, 2)

    def test_work_still_goes_before_earlier_personal(self):
        running = self.full()
        personal, work = self.wait(300), self.wait(1, 'work')
        self.assertIsNone(self.ask(personal))
        self.assertIsNone(self.ask(work))
        running[0]()
        self.assertIsNone(self.ask(personal))
        self.assertIsNotNone(self.ask(work))

    def test_personal_that_yielded_enough_keeps_its_place(self):
        running = self.full()
        personal, work = self.wait(priority.MAX_YIELD + 5), self.wait(1, 'work')
        self.assertIsNone(self.ask(personal))
        self.assertIsNone(self.ask(work))
        running[0]()
        self.assertIsNone(self.ask(work))
        self.assertIsNotNone(self.ask(personal))

    def test_head_waiting_for_mutex_does_not_idle_the_lane(self):
        solo = budget.try_solo(self.root)
        head, late = self.wait(60), self.wait(30)
        self.assertIsNone(self.ask(head, solo=True))
        done = self.ask(late)
        self.assertIsNotNone(done)
        os.close(solo)
        self.assertIsNotNone(self.ask(head, solo=True))

    def test_mutex_waiters_keep_their_own_order(self):
        """两份都要互斥锁：锁一空，先来的先拿，后来的先问也没用。"""
        solo = budget.try_solo(self.root)
        early, late = self.wait(60), self.wait(30)
        self.assertIsNone(self.ask(early, solo=True))
        self.assertIsNone(self.ask(late, solo=True))
        self.assertIsNone(budget.reserve_workers(1, True, late))
        os.close(solo)
        self.assertIsNone(self.ask(late, solo=True))
        self.assertIsNone(budget.reserve_workers(1, True, late))
        self.assertIsNotNone(self.ask(early, solo=True))

    def test_nested_run_goes_before_everyone(self):
        """外层占着位子等里层：里层不排在别人后面，别人也得让它，否则两份外层会互相等死。"""
        running = self.full()
        queued = self.wait(300)
        nested = self.wait(0, pane='w1:p1', TOWER_TEST_NESTED='1')
        self.assertIsNone(self.ask(queued))
        self.assertIsNone(self.ask(nested))
        running[0]()
        self.assertIsNone(self.ask(queued))
        self.assertIsNotNone(self.ask(nested))

    def lanes(self, count, hub='personal'):
        """占住几路启动位（像已经在跑的 pytest），返回 fd。"""
        _, fds, got = budget.reserve_workers(count, wait=self.wait(900, hub))
        self.assertEqual(got, count)
        for fd in fds:
            self.addCleanup(lambda fd=fd: fd in fds and os.close(fd))
        return fds

    def test_expired_personal_shares_the_extra_lane_only_while_work_waits(self):
        """常规启动位都占着：没有工作在等时个人不多占；有工作在等时，那一路按先后给，不空着也不饿死个人。"""
        self.lanes(2)
        expired, work = self.wait(priority.MAX_YIELD + 5), self.wait(1, 'work')
        self.assertIsNone(self.ask(expired), '只有个人时总数不能超过档位')
        self.assertIsNone(self.ask(work), '让满的个人先来')
        self.assertIsNotNone(self.ask(expired))
        self.assertIsNone(self.ask(work))
        self.assertEqual(budget.status()['reserved'], 3)

    def test_steady_work_does_not_starve_expired_personal(self):
        """工作一份接一份：占用在 2、3 路之间来回，让满的个人也要轮得到。"""
        self.lanes(1)
        running = [self.lanes(1, 'work'), self.lanes(1, 'work')]
        expired = self.wait(priority.MAX_YIELD + 5)
        self.assertIsNone(self.ask(expired))
        for turn in range(3):
            work = self.wait(1, 'work')
            self.assertIsNone(budget.reserve_workers(1, wait=work))
            os.close(running.pop(0).pop())
            late = budget.reserve_workers(1, wait=work)
            if self.ask(expired):
                return
            self.assertIsNotNone(late)
            running.append(late[1])
        self.fail('工作来了三份，让满的个人还没轮到')

    def test_nested_personal_and_work_do_not_yield_to_each_other(self):
        running = self.full()
        nested, work = self.wait(0, TOWER_TEST_NESTED='1'), self.wait(5, 'work')
        self.assertIsNone(self.ask(nested))
        self.assertIsNone(self.ask(work))
        running[0]()
        self.assertIsNone(self.ask(work))
        self.assertIsNotNone(self.ask(nested))

    def test_nested_takes_the_extra_lane_so_nobody_is_stuck(self):
        """外层自己占满常规启动位：里层用多出的一路，不然里层等外层、工作等里层，全队停住。"""
        self.lanes(2)
        nested, work = self.wait(0, TOWER_TEST_NESTED='1'), self.wait(5, 'work')
        self.assertIsNone(budget.reserve_workers(1, wait=self.wait(1)))
        got = budget.reserve_workers(1, wait=nested)
        self.assertIsNotNone(got)
        self.assertIsNone(budget.reserve_workers(1, wait=work), '总数上限不变')
        os.close(got[1][0])
        got = budget.reserve_workers(1, wait=work)
        self.assertIsNotNone(got)
        os.close(got[1][0])

    def test_second_mutex_waiter_does_not_block_plain_runs(self):
        solo = budget.try_solo(self.root)
        self.addCleanup(os.close, solo)
        for ago in (60, 50, 40):
            self.assertIsNone(self.ask(self.wait(ago), solo=True))
        self.assertIsNotNone(self.ask(self.wait(10)), '几份等锁的不该让位子空着')

    def test_boosted_night_run_uses_its_own_limit(self):
        running = self.full()
        self.assertIsNone(self.ask(self.wait(60)))
        (self.root / 'night').write_text('8')
        with mock.patch.dict(os.environ, TOWER_TEST_MODE_FILE=str(self.root / 'night')):
            _, fds, count = budget.reserve_workers(8, wait=self.wait(1, TOWER_TEST_BOOSTED='1'))
        for fd in fds:
            self.addCleanup(os.close, fd)
        self.assertEqual(count, 6)
        self.assertTrue(all(running))

    def test_boosted_runs_still_one_per_session(self):
        self.assertIsNotNone(self.ask(self.wait(90, pane='w1:p1')))
        self.assertIsNone(self.ask(self.wait(80, pane='w1:p1', TOWER_TEST_BOOSTED='1')))

    def test_entry_marks_boosted_and_nested_runs(self):
        seen = []
        boost = mock.Mock(check=lambda: True, env=lambda: {'TOWER_TEST_MODE_FILE': 'x'})
        with mock.patch.object(gate, '_run', lambda _c, env, _f, _s: seen.append(env) or 0), \
                mock.patch.object(gate.night_boost, 'start', return_value=boost):
            for per_case, boosted in ((True, True), (True, False), (False, False)):
                wait = self.wait(1)
                fds = {} if per_case else budget.try_command(self.root, False, wait)
                gate._launch(['pytest'], False, per_case, boosted, 'rid', fds, wait)
                gate.release(fds)
        self.assertEqual([env.get('TOWER_TEST_BOOSTED') for env in seen], ['1', None, None])
        self.assertEqual([env.get('TOWER_TEST_NESTED') for env in seen], [None, None, '1'], '没有窗格编号也要标')

    def test_dead_or_suspended_waiter_does_not_block(self):
        running = self.full()
        code = ("import os, sys, time\n"
                "from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, priority\n"
                "w = priority.Wait('personal', start=time.monotonic() - 500)\n"
                "assert budget.try_command(budget.lock_dir(), False, w) is None\n"
                "print('queued', flush=True); sys.stdin.read()")
        late = self.wait(30)
        for how in ('killed', 'suspended'):
            with self.subTest(how):
                proc = subprocess.Popen([sys.executable, '-c', code], cwd=ROOT, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True)
                self.addCleanup(lambda p=proc: (p.kill(), p.communicate()))
                self.assertEqual(proc.stdout.readline(), 'queued\n')
                self.assertIsNone(self.ask(late))
                self.assertIn('前面还有 1 条', late.reason)
                if how == 'killed':
                    proc.kill()
                    proc.wait(5)
                else:
                    ticket, = [p for p in (self.root / 'queue').iterdir() if p != late.ticket.path]
                    old = time.time() - turns.STALE - 1
                    os.utime(ticket, (old, old))
                self.assertIsNone(self.ask(late))
                self.assertNotIn('前面还有', late.reason or '')
        running[0]()
        self.assertIsNotNone(self.ask(late))

    def test_one_session_runs_one_and_others_pass(self):
        first = self.ask(self.wait(90, pane='w1:p1'))
        self.assertIsNotNone(first)
        second, third, other = self.wait(80, pane='w1:p1'), self.wait(70, pane='w1:p1'), self.wait(10, pane='w1:p2')
        self.assertIsNone(self.ask(third))
        self.assertIsNone(self.ask(second))
        self.assertIn('本会话', second.reason)
        self.assertIsNotNone(self.ask(other), '别的会话不该被这个会话的后几份挡住')
        first()
        self.assertIsNone(self.ask(third), '同一会话里也按先后')
        self.assertIsNotNone(self.ask(second))

    def test_session_waiting_work_does_not_make_personal_yield(self):
        """工作会话的第二份只是在等自己，空着的位子个人可以用。"""
        self.assertIsNotNone(self.ask(self.wait(90, 'work', 'w1:p1')))
        self.assertIsNone(self.ask(self.wait(80, 'work', 'w1:p1')))
        self.assertIsNotNone(self.ask(self.wait(10)))

    def test_no_pane_is_unlimited(self):
        self.assertTrue(all(self.full()))

    def test_load_waiter_keeps_place_but_not_against_direct_pytest(self):
        early, late, direct = self.wait(60), self.wait(30), self.wait(10)
        early.gated = late.gated = True
        self.assertFalse(budget.check_load(self.root, early, True))
        done = self.ask(direct)
        self.assertIsNotNone(done)
        done()
        self.assertIsNone(self.ask(late), '负载刚降下来，也得等先来的')
        with mock.patch.dict(os.environ, TOWER_TEST_RUN_ID='rid'):
            self.assertIsNone(budget.reserve_workers(1, wait=priority.Wait('personal')), '入口来的 pytest 也算受负载限制')

    def test_yielding_personal_says_it_waits_for_its_own_session(self):
        """个人让步期间号牌也写对：等自己的那份不算在别人前面。"""
        self.assertIsNotNone(self.ask(self.wait(90, pane='w1:p1')))
        marker = budget.try_lock(self.root / 'work-waiting-start.lock', shared=True)
        self.assertIsNone(self.ask(self.wait(80, pane='w1:p1')))
        os.close(marker)
        self.assertIsNotNone(self.ask(self.wait(10)))

    def test_wrapper_hands_its_ticket_to_pytest(self):
        """包装入口等过负载后，pytest 启动那几秒里位置不丢；拿到位子后号牌撤掉。"""
        running = self.full()
        late = self.wait(0)
        seen = []

        def run(_command, env, _fds, _slot):
            seen.append(self.ask(late))
            running[0]()
            running[1]()
            seen.append(self.ask(late))
            with mock.patch.dict(os.environ, env):
                child = priority.Wait('personal')
                self.addCleanup(child.free)
                _, fds, _ = budget.reserve_workers(1, wait=child)
            for fd in fds:
                self.addCleanup(os.close, fd)
            seen.append(self.ask(late) is not None)
            return 0
        early = self.wait(60)
        with mock.patch.object(gate, '_run', run):
            gate.acquire(self.root, False, 5, poll=.01, loadavg=lambda: (0,), per_case=True, wait=early)
            self.assertEqual(gate._launch(['pytest'], False, True, False, 'rid', {}, early), 0)
        self.assertEqual(seen, [None, None, True])
        self.assertEqual(list((self.root / 'queue').iterdir()), [])

    def test_work_handover_is_not_taken_by_earlier_personal(self):
        work = self.wait(1, 'work')
        gate.acquire(self.root, False, 5, poll=.01, loadavg=lambda: (0,), per_case=True, wait=work)
        self.assertIsNone(self.ask(self.wait(60)))
        self.assertIsNotNone(self.ask(self.wait(priority.MAX_YIELD + 5)))

    def test_handover_of_a_busy_session_does_not_block_others(self):
        self.assertIsNotNone(self.ask(self.wait(90, pane='w1:p1')))
        gate.acquire(self.root, False, 5, poll=.01, loadavg=lambda: (0,), per_case=True, wait=self.wait(80, pane='w1:p1'))
        self.assertIsNotNone(self.ask(self.wait(10)))


class EndToEndTests(Isolated):
    """真起入口进程。"""

    def start(self, code, pane, **env):
        proc = subprocess.Popen([sys.executable, '-c', RUN, '--', sys.executable, '-c', code], cwd=ROOT, text=True,
                                env=dict(os.environ, HERDR_PANE_ID=pane, TOWER_TEST_MAX_WAIT='30', **env),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: (proc.kill(), proc.communicate()))
        return proc

    def test_nested_run_in_same_session_does_not_wait_for_itself(self):
        inner = (f"import subprocess, sys; raise SystemExit(subprocess.call([sys.executable, '-c', {RUN!r}, '--', "
                 "sys.executable, '-c', 'print(\"inner ok\")']))")
        proc = self.start(inner, 'w1:p1')
        out = proc.communicate(timeout=30)[0]
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn('inner ok', out)

    def test_direct_pytest_without_pane_still_marks_children(self):
        (self.root / 'test_no_pane.py').write_text(
            'import os\ndef test_it():\n    assert os.environ["TOWER_TEST_NESTED"] == "1"\n')
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (ROOT, probe.PACKAGE))),
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='', PYTEST_PLUGINS='', TOWER_TEST_MAX_WAIT='12')
        result = subprocess.run([probe.interpreter(), '-m', 'pytest', '-q', '-p', 'tower_machine_tests.plugin',
                                 'test_no_pane.py'], cwd=self.root, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_direct_pytest_holds_the_session_and_marks_children(self):
        (self.root / 'test_direct_session.py').write_text(
            'import os\nfrom tower_machine_tests import budget\n'
            'def test_it():\n'
            '    assert os.environ["TOWER_TEST_NESTED"] == "1"\n'
            '    assert "TOWER_TEST_TICKET" not in os.environ\n'
            '    assert not os.path.exists(os.environ["GIVEN"])\n'
            '    assert budget.try_lock(budget.lock_dir() / "session-w1_p1.lock") is None\n')
        env = dict(os.environ, HERDR_PANE_ID='w1:p1', PYTHONPATH=os.pathsep.join(map(str, (ROOT, probe.PACKAGE))),
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='', PYTEST_PLUGINS='', TOWER_TEST_MAX_WAIT='12')
        ticket = turns.Ticket(self.root)
        self.addCleanup(ticket.drop)
        env['TOWER_TEST_TICKET'] = env['GIVEN'] = str(ticket.path)
        result = subprocess.run([probe.interpreter(), '-m', 'pytest', '-q', '-p', 'tower_machine_tests.plugin',
                                 'test_direct_session.py'], cwd=self.root, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lock = budget.try_lock(self.root / 'session-w1_p1.lock')
        self.assertIsNotNone(lock, '跑完要放掉')
        os.close(lock)

    def test_nested_pytest_shares_the_command_lane(self):
        (self.root / 'test_inner.py').write_text('def test_it():\n    pass\n')
        inner = (f'import subprocess; raise SystemExit(subprocess.call([{probe.interpreter()!r}, "-m", "pytest", "-q", '
                 f'"-p", "no:cacheprovider", {str(self.root / "test_inner.py")!r}]))')
        proc = self.start(inner, 'w1:p1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
        out = proc.communicate(timeout=60)[0]
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn('1 passed', out)

    def test_wrapper_pytest_inside_a_command_drops_its_ticket(self):
        """命令里再套 tower-test pytest：里层沿用外层的位子，号牌要当场撤掉，别白挡别人。"""
        (self.root / 'test_inner.py').write_text(
            'from tower_machine_tests import budget\n'
            'def test_it():\n    assert list((budget.lock_dir() / "queue").iterdir()) == []\n')
        inner = (f"import subprocess, sys; raise SystemExit(subprocess.call([sys.executable, '-c', {RUN!r}, '--', "
                 f"{probe.interpreter()!r}, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', "
                 f"{str(self.root / 'test_inner.py')!r}]))")
        proc = self.start(inner, 'w1:p1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
        out = proc.communicate(timeout=60)[0]
        self.assertEqual(proc.returncode, 0, out)

    def test_help_prints_usage_without_queueing(self):
        result = subprocess.run([sys.executable, '-c', RUN, '--help'], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0)
        self.assertIn('tower-test', result.stdout)
        self.assertFalse((self.root / 'log').exists())


class UrgentTests(Isolated):
    """标了「急」的会话先拿位子。"""

    def test_urgent_personal_goes_before_earlier_work(self):
        running = self.full()
        work, urgent = self.wait(60, 'work'), self.wait(1, urgent=True)
        self.assertIsNone(self.ask(work))
        self.assertIsNone(self.ask(urgent))
        running[0]()
        self.assertIsNone(self.ask(work))
        self.assertIsNotNone(self.ask(urgent))

    def test_yields_at_most_ten_minutes(self):
        running = self.full()
        work, urgent = self.wait(priority.MAX_YIELD + 5, 'work'), self.wait(1, urgent=True)
        self.assertIsNone(self.ask(work))
        self.assertIsNone(self.ask(urgent))
        running[0]()
        self.assertIsNone(self.ask(urgent))
        self.assertIsNotNone(self.ask(work))

    def test_running_suites_yield_next_case(self):
        with mock.patch.dict(os.environ, TOWER_TEST_URGENT='0'):
            cases = priority.Wait('work', cases=True)
        with mock.patch.dict(os.environ, TOWER_TEST_URGENT='1'):
            urgent = priority.Wait('personal', cases=True)
        self.addCleanup(cases.close)
        self.addCleanup(urgent.close)
        held = [budget.try_case(False, False) for _ in range(2)]
        self.assertIsNone(budget.try_case(False, False, urgent))
        gate.release(held[0])
        self.assertIsNone(budget.try_case(False, False, cases))
        self.assertIn('急', cases.notice)
        got = budget.try_case(False, False, urgent)
        self.assertIsNotNone(got)
        gate.release(got)
        gate.release(held[1])
        got = budget.try_case(False, False, cases)
        self.assertIsNotNone(got)
        gate.release(got)

    def test_waiting_for_something_else_holds_nobody_back(self):
        """急的在等互斥锁或等负载降下来：位子空着，别人照跑。"""
        solo = budget.try_solo(self.root)
        self.addCleanup(os.close, solo)
        work, urgent = self.wait(1, 'work'), self.wait(60, urgent=True)
        self.assertIsNone(self.ask(urgent, solo=True))
        done = self.ask(work)
        self.assertIsNotNone(done)
        done()
        urgent.close()
        loaded = self.wait(60, urgent=True)
        self.assertFalse(budget.check_load(self.root, loaded, True))
        self.assertIsNotNone(self.ask(self.wait(1, 'work')))

    def test_office_case_goes_to_the_urgent_one_next(self):
        """普通的连着跑要 Office 锁的用例，放锁马上又来拿：急的在等，下一次该给急的；不用锁的照跑。"""
        def cases(urgent):
            with mock.patch.dict(os.environ, TOWER_TEST_URGENT=str(int(urgent))):
                wait = priority.Wait('work', cases=True)
            self.addCleanup(wait.close)
            return wait
        plain, other, urgent = cases(False), cases(False), cases(True)
        held = budget.try_case(True, False, plain)
        self.assertIsNotNone(held)
        self.assertIsNone(budget.try_case(True, False, urgent))
        free = budget.try_case(False, False, other)
        self.assertIsNotNone(free)
        gate.release(free)
        gate.release(held)
        self.assertIsNone(budget.try_case(True, False, plain))
        held = budget.try_case(True, False, urgent)
        self.assertIsNotNone(held)
        gate.release(held)
        held = budget.try_case(True, False, plain)
        self.assertIsNotNone(held)
        gate.release(held)

    def test_mark_comes_from_the_ledger(self):
        os.environ.pop('TOWER_TEST_URGENT', None)
        task = {'pane': 'w1:p1', 'state': 'running', 'hub': 'personal', 'quadrant': 'q1'}
        for change, want in (({}, True), ({'quadrant': 'q2'}, False), ({'pane': 'w1:p2'}, False), ({'state': 'closed'}, False)):
            with self.subTest(change), mock.patch.dict(os.environ, HERDR_PANE_ID='w1:p1'):
                (self.root / 'tasks.json').write_text(json.dumps({'tasks': [{**task, **change}]}))
                self.assertIs(priority.Wait().urgent, want)
        self.assertIs(priority.Wait().urgent, False)  # 没有窗格

    def test_tickets_from_older_plugin_still_work(self):
        running = self.full()
        old = turns.Ticket(self.root)
        self.addCleanup(old.drop)
        old.write(hub='work', start=self.now - 60, session=None, why='lane')
        urgent, late = self.wait(1, urgent=True), self.wait(1, 'work')
        self.assertIsNone(self.ask(urgent))
        for done in running:
            done()
        self.assertIsNone(self.ask(late))
        self.assertIsNotNone(self.ask(urgent))

    def test_urgent_command_is_not_sent_to_the_background(self):
        self.assertIn('taskpolicy', gate._command(['make'], False, False))
        self.assertNotIn('taskpolicy', gate._command(['make'], False, False, urgent=True))


if __name__ == '__main__':
    unittest.main()
