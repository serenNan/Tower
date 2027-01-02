"""启动/接收/未知重试合同；herdr 全部 mock。"""
import importlib, json, re, unittest
from pathlib import Path
from unittest import mock

from tests.opencode_launch_fixture import LaunchFixture, launch, new


class LaunchTest(LaunchFixture, unittest.TestCase):
    def test_native_prompt_preserves_long_literal_and_never_sends_enter(self):
        prompt = '--literal\n'+'\n'.join('测试行 %s " $HOME `x`'%i for i in range(121))+'\n'
        status, body = self.response(dict(self.data(), prompt=prompt))
        self.assertEqual(status, 201, body)
        self.assertEqual(body['session'], 'ses_new')
        self.assertEqual(body['url'], '/s/w1%3Ap2')
        start = next(a for a in self.calls if a[1:3]==['agent','start'])
        self.assertIn('--prompt='+prompt, start)
        self.assertRegex(start[3], r'^[a-z][a-z0-9_-]{0,31}$')
        create = next(a for a in self.calls if a[1:3]==['tab','create'])
        self.assertIn('--no-focus', create)
        self.assertEqual(self.count('agent','prompt'),0)
        self.assertEqual(self.count('pane','send-keys'),0)
        records = list((self.state/'attempts').glob('*.json'))
        self.assertEqual(len(records),1)
        self.assertNotIn(prompt,records[0].read_text())

    def test_ready_without_database_message_is_not_success(self):
        self.write_message = False
        status, body = self.response()
        self.assertEqual(status, 502)
        self.assertEqual(body['pane'], 'w1:p2')
        self.assertNotIn('url',body)
        self.assertIn('未确认', body['error'])

    def test_missing_sid_is_not_success_but_later_retry_accepts_same_pane(self):
        self.sid = None
        first = self.response()
        self.assertEqual(first[0],502)
        new._RECENT.clear()
        self.sid = 'ses_new'
        code, body = self.response()
        self.assertEqual(code,201,body)
        self.assertEqual(body['session'],'ses_new')
        self.assertEqual(self.count('tab','create'),1)
        self.assertEqual(self.count('agent','start'),1)

    def test_delayed_sid_is_polled_without_resending(self):
        original = self.cli
        gets = []
        def delayed(args, **kwargs):
            if args[1:3]==['agent','get']:
                gets.append(1)
                self.sid = None if len(gets)==1 else 'ses_new'
            return original(args,**kwargs)
        self.cli_mock.side_effect = delayed
        self.assertEqual(self.response()[0],201)
        self.assertGreaterEqual(len(gets),2)
        self.assertEqual(self.count('agent','start'),1)

    def test_start_response_lost_still_checks_application_receipt(self):
        self.failure = 'start'
        code, body = self.response()
        self.assertEqual(code,201,body)
        self.assertEqual(body['session'],'ses_new')
        self.assertEqual(self.count('agent','start'),1)

    def test_unknown_survives_cache_expiry_and_module_reload(self):
        self.write_message = False
        self.assertEqual(self.response()[0],502)
        new._RECENT.clear()
        importlib.reload(launch)
        with mock.patch.object(launch, 'WAIT_SECONDS', .01), mock.patch.object(launch, 'POLL_SECONDS', .001):
            self.assertEqual(self.response()[0],502)
        self.assertEqual(self.count('tab','create'),1)
        self.assertEqual(self.count('agent','start'),1)

    def test_tab_response_lost_is_reserved_and_not_guessed(self):
        self.failure = 'tab'
        for _ in range(2):
            status, body = self.response()
            self.assertEqual(status,502)
            self.assertIsNone(body['pane'])
        self.assertEqual(self.count('tab','create'),1)
        self.assertEqual(self.count('agent','start'),0)

    def test_different_prompt_does_not_reuse_previous_success(self):
        self.assertEqual(self.response()[0],201)
        self.write_message = False
        status, body = self.response(dict(self.data(),prompt='different'))
        self.assertEqual(status,502,body)
        self.assertEqual(self.count('tab','create'),2)
        self.assertEqual(self.count('agent','start'),2)

    def test_unknown_record_is_written_before_tab_mutation(self):
        original = self.cli
        def check(args, **kwargs):
            if args[1:3]==['tab','create']:
                records=list((self.state/'attempts').glob('*.json'))
                self.assertEqual(len(records),1)
                value=json.loads(records[0].read_text())
                self.assertEqual(value['state'],'unknown')
                self.assertIsNone(value['pane'])
            return original(args,**kwargs)
        self.cli_mock.side_effect=check
        self.assertEqual(self.response()[0],201)

    def test_corrupt_reservation_cannot_trigger_new_mutation(self):
        self.write_message=False
        self.response()
        next((self.state/'attempts').glob('*.json')).write_text('broken')
        before=len(self.calls)
        status,body=self.response()
        self.assertEqual(status,502)
        self.assertEqual(self.count('tab','create'),1)
        self.assertEqual(self.count('agent','start'),1)

    def test_success_window_starts_at_acceptance_not_slow_startup(self):
        with mock.patch.object(launch.time, 'time', side_effect=[100.0, 150.0, 151.0]):
            self.assertEqual(self.response()[0],201)
            record=json.loads(next((self.state/'attempts').glob('*.json')).read_text())
            self.assertEqual(record['accepted_at'],150.0)
            self.assertEqual(self.response()[0],201)
        self.assertEqual(self.count('tab','create'),1)

    def test_one_deadline_bounds_startup_and_polling_together(self):
        self.write_message=False
        elapsed=[0.0]
        original=self.cli
        def slow(args, **kwargs):
            result=original(args, **kwargs)
            if args[1:3]==['tab','create']:
                elapsed[0]+=14
            elif args[1:3]==['agent','start']:
                elapsed[0]+=44
            elif args[1:3]==['agent','get']:
                elapsed[0]+=kwargs['timeout']
            return result
        self.cli_mock.side_effect=slow
        with mock.patch.object(launch,'WAIT_SECONDS',120), \
             mock.patch.object(launch.time,'monotonic',side_effect=lambda:elapsed[0]), \
             mock.patch.object(launch.time,'sleep',side_effect=lambda seconds:elapsed.__setitem__(0,elapsed[0]+seconds)):
            self.assertEqual(self.response()[0],502)
        self.assertLessEqual(elapsed[0],120)
        self.assertEqual(self.count('tab','create'),1)
        self.assertEqual(self.count('agent','start'),1)

    def test_source_model_and_variant_are_not_changed_by_delivery_fix(self):
        self.assertEqual(self.response()[0],201)
        start=next(a for a in self.calls if a[1:3]==['agent','start'])
        self.assertEqual(start[start.index('--model')+1],'deepseek/deepseek-flash')
        self.assertNotIn('--variant',start)
