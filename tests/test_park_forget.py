from tests.test_park_release import ParkReleaseTest, PARK_ID, GEN


class ForgetTest(ParkReleaseTest):
    def test_forget_exact_generation_and_reused_number(self):
        tid = self.add()
        self.prepared(tid)
        self.assertEqual(self.release(tid)[0], 0)
        new = self.add('新任务', 'w3J:p9')
        self.assertEqual(new, tid)
        self.assertEqual(self.run_cli('park-forget', '--park-id', PARK_ID, '--generation', 'old')[0], 1)
        self.assertEqual(len(self.ledger()['released']), 1)
        self.assertEqual(self.run_cli('park-forget', '--park-id', PARK_ID, '--generation', GEN)[0], 0)
        self.assertFalse(self.ledger()['released'])
        self.assertEqual(self.ledger()['tasks'][0]['title'], '新任务')
        self.assertEqual(self.run_cli('park-forget', '--park-id', PARK_ID, '--generation', GEN)[0], 0)

    def test_undo_only_original_prepare(self):
        tid = self.add()
        before = self.ledger()['tasks'][0]['state']
        self.prepared(tid)
        args = ['park-unprepare', '--park-id', PARK_ID, '--generation', GEN, '--expect-pane', 'w3J:p1']
        self.assertEqual(self.run_cli(*args[:-1], 'w3J:p9')[0], 1)
        self.assertEqual(self.run_cli(*args)[0], 0)
        task = self.ledger()['tasks'][0]
        self.assertEqual(task['pane'], 'w3J:p1')
        self.assertEqual(task['state'], before)
        self.assertNotIn('parked', task)
