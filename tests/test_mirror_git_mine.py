"""共用主树里哪些未提交文件是本会话改的：要有本会话当时正在动它的证据，认不出就不算。"""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts')
sys.path.insert(0, SCRIPTS)
import tower_plugins.git_changes.mirror_git_mine as mine
from tests.followkit import commit
from tests.test_mirror_git_follow import FollowFixture


class MineTest(FollowFixture):
    def setUp(self):
        super().setUp()
        mine.forget()

    def dirty(self, name, at, text='x\n'):
        full = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(text)
        os.utime(full, (at, at))

    def of(self, *names):
        rows = [{'path': n, 'isNew': n != 'a.py'} for n in names]
        return mine.of(self.t.path, self.repo, rows)

    def test_edit_tool(self):
        self.t.tool(self.now - 100, 'Write', {'file_path': self.repo + '/new.py', 'content': 'x'})
        self.dirty('new.py', self.now - 99.5)
        self.dirty('theirs.py', self.now - 99.5)
        self.assertEqual(self.of('new.py', 'theirs.py'), ['new.py'])

    def test_failed_edit_does_not_count(self):
        self.t.tool(self.now - 100, 'Edit', {'file_path': self.repo + '/a.py'}, error=True)
        self.dirty('a.py', self.now - 50)
        self.assertEqual(self.of('a.py'), [])

    def test_shell_rewrite_while_the_file_changed(self):
        self.t.bash(self.now - 100, "cd repo && sed -i '' s/a/b/ a.py", took=3)
        self.dirty('a.py', self.now - 98)
        self.assertEqual(self.of('a.py'), ['a.py'])

    def test_reading_a_file_someone_else_changed_later(self):
        self.t.bash(self.now - 500, 'cat a.py')
        self.dirty('a.py', self.now - 100)
        self.assertEqual(self.of('a.py'), [])

    def test_old_edit_already_committed_is_not_mine_again(self):
        self.t.tool(self.now - 5000, 'Edit', {'file_path': self.repo + '/a.py'})
        commit(self.repo, {'a.py': 'mine\n'}, '交了', self.now - 4000)
        self.dirty('a.py', self.now - 100, 'someone else\n')
        self.assertEqual(self.of('a.py'), [])

    def test_my_uncommitted_edit_survives_a_later_touch(self):
        self.t.tool(self.now - 5000, 'Edit', {'file_path': self.repo + '/a.py'})
        self.dirty('a.py', self.now - 100, 'both\n')
        self.assertEqual(self.of('a.py'), ['a.py'])

    def test_same_name_in_another_folder_is_not_mine(self):
        self.t.tool(self.now - 100, 'Write', {'file_path': self.repo + '/one/x.py', 'content': 'x'})
        self.dirty('one/x.py', self.now - 99.5)
        self.dirty('two/x.py', self.now - 3000)
        self.assertEqual(self.of('one/x.py', 'two/x.py'), ['one/x.py'])

    def test_new_evidence_after_a_first_look(self):
        self.dirty('late.py', self.now - 2000)
        self.assertEqual(self.of('late.py'), [])
        self.t.bash(self.now - 50, 'echo x >> late.py', took=2)
        self.dirty('late.py', self.now - 49)
        self.assertEqual(self.of('late.py'), ['late.py'])

    def test_name_inside_a_longer_name_is_not_mine(self):
        self.t.bash(self.now - 100, 'python3 build.py data.py lib/xa.py a.pyc', took=60)
        self.dirty('a.py', self.now - 70)
        self.assertEqual(self.of('a.py'), [])

    def test_command_naming_the_same_file_elsewhere_is_not_mine(self):
        self.t.bash(self.now - 100, "sed -i '' s/a/b/ /other/place/a.py", took=60)
        self.dirty('a.py', self.now - 70)
        self.assertEqual(self.of('a.py'), [])

    def test_only_reading_it_is_never_evidence(self):
        self.t.tool(self.now - 100, 'Read', {'file_path': self.repo + '/a.py'})
        self.t.bash(self.now - 100, 'cd x && python3 -m pytest -q a.py 2>&1 | tail -5; git diff a.py > /dev/null', took=60)
        self.dirty('a.py', self.now - 99.5)
        self.assertEqual(self.of('a.py'), [])

    def test_failed_edit_while_someone_else_writes(self):
        self.t.tool(self.now - 100, 'Edit', {'file_path': self.repo + '/a.py'}, error=True)
        self.dirty('a.py', self.now - 99.5)
        self.assertEqual(self.of('a.py'), [])

    def test_edit_counts_only_after_it_succeeded(self):
        for error, want in ((True, []), (False, ['a.py'])):
            with self.subTest(error=error):
                self.dirty('a.py', self.now - 900)
                tid = self.t.ask(self.now - 100, 'Edit', {'file_path': self.repo + '/a.py'})
                self.assertEqual(self.of('a.py'), [])
                self.t.answer(self.now - 50, tid, error)
                self.assertEqual(self.of('a.py'), want)

    def test_other_lines_carrying_the_same_call_id_are_not_the_result(self):
        """调用和结果之间会夹着别的记录，也带这个编号，但不是结果。"""
        tid = self.t.ask(self.now - 100, 'Bash', {'command': 'python3 build.py > a.py'})
        self.t.raw({'type': 'api-request-blob', 'wireToolInputs': {tid: {}}})
        self.t.raw({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': tid, 'name': 'Bash', 'input': {}}]}})
        self.dirty('a.py', self.now - 60)
        self.assertEqual(self.of('a.py'), [])
        self.t.answer(self.now - 50, tid)
        self.assertEqual(self.of('a.py'), ['a.py'])

    def test_many_edited_files_cost_one_git_call(self):
        names = [f'f{i} 文.py' for i in range(12)]
        commit(self.repo, {n: '1\n' for n in names}, '早就有', self.now - 6000)
        for n in names:
            self.t.tool(self.now - 5000, 'Edit', {'file_path': f'{self.repo}/{n}'})
        commit(self.repo, {names[0]: '2\n'}, '交了第一个', self.now - 4000)
        for n in names:
            self.dirty(n, self.now - 100, '3\n')
        rows, asked, real = [{'path': n, 'isNew': False} for n in names], [], mine._out
        with mock.patch.object(mine, '_out', side_effect=lambda *a, **k: (asked.append(a), real(*a, **k))[1]):
            self.assertEqual(mine.of(self.t.path, self.repo, rows), names[1:])
        self.assertEqual(len(asked), 1)

    def test_untracked_folder_does_not_hang(self):
        """嵌套的仓库在未跟踪里是一整个目录，没有文件名可找。"""
        self.t.bash(self.now - 100, 'git worktree add nested', took=3)
        os.makedirs(os.path.join(self.repo, 'nested'))
        self.dirty('late.py', self.now - 5000)
        got = subprocess.run([sys.executable, '-c', 'import sys; sys.path[:0] = [%r, "."]; import tower_plugins.git_changes.mirror_git_mine as m; '
                              'print(m.of(%r, %r, [{"path": "nested/", "isNew": True}, {"path": "late.py", "isNew": True}]))' % (SCRIPTS, self.t.path, self.repo)],
                             capture_output=True, text=True, timeout=20, cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(got.stdout.strip(), '[]', got.stderr[-300:])

    def test_deleted_file_is_not_guessed(self):
        self.assertEqual(self.of('gone.py'), [])


if __name__ == '__main__':
    unittest.main()
