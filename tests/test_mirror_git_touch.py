"""命令文本判断：提交了哪个标题、写到哪个文件、是不是只看不改。"""
import time
import unittest

import tower_plugins.git_changes.mirror_git_touch as touch


class TouchTest(unittest.TestCase):
    def test_aims(self):
        full = '/r/lib/a.py'
        for text, want in (('sed -i s/a/b/ a.py', True), ('x > lib/a.py', True), ('x > ./lib/a.py;', True), ('x "/r/lib/a.py"', True),
                           ('x $D/lib/a.py', True), ('open("lib/a.py")', True), ('*** Update File: lib/a.py\n', True), ('git -C /r x --f=lib/a.py', True),
                           ('x "../lib/a.py"', True), ('x ${D}/a.py', True), ('x ~/lib/a.py', True), ('x "$R"/lib/a.py', True), ('x "${R}"/a.py', True), ('x "$(git rev-parse --show-toplevel)/lib/a.py"', True), ('x $(pwd)/q/a.py', False), ('x /q/r/lib/a.py', False), ('x xlib/a.py', False), ('x $D/other/a.py', False), ('x /q/lib/a.py', False), ('x other/a.py', False), ('x data.py xa.py a.pyc a.py.bak a-a.py', False), ('', False)):
            with self.subTest(text=text):
                self.assertEqual(touch.aims(text, full), want)

    def test_aims_at_folders_with_odd_characters(self):
        full = '/r/app/(main)/my dir/页 面.tsx'
        for text in ('x "app/(main)/my dir/页 面.tsx"', r'x app/\(main\)/my\ dir/页\ 面.tsx', "x '/r/app/(main)/my dir/页 面.tsx'", 'cd "$D/my dir" && x "页 面.tsx"'):
            with self.subTest(text=text):
                self.assertTrue(touch.aims(text, full))
        self.assertFalse(touch.aims('x "app/(other)/my dir/页 面.tsx"', full))

    def test_huge_command_stays_fast(self):
        """命令里带大段无空格的编码内容时，不能把整个网页服务卡住。"""
        for blob in ('A' * 400_000, 'a/' * 200_000, 'a.py' * 100_000, '/' * 400_000, 'git ' * 100_000, '\n' * 400_000):
            for text in (f'echo {blob} | base64 -d > a.py', f"git commit -m '{blob}' a.py", f"python3 -W {blob} '{blob}"):
                begun = time.process_time()
                touch.aims(text, '/r/lib/a.py'), touch.only_reads(text), touch.written(text, '修复'), touch.commits(text), touch.FROM_FILE.search(text)
                self.assertLess(time.process_time() - begun, 1.0, text[:30])

    def test_commits(self):
        for text, want in (('git add -A && git commit -qm x', True), ('git -C /r commit -m x', True), ('git log; echo commit', False),
                           ("herdr pane run w1 'git commit -m x' && wait", False), ('git commit -m x; herdr pane run w1 ls', True),
                           ("herdr pane get w1 | jq -r .a; git -C \"$wt\" commit -m 'x'", True), ('herdr agent send w1 "先看\n改完 git commit -m \\"x\\"" --now\nls', False),
                           ('bash -c "git commit -m x"', True), ("herdr pane run w1 'ls' && git commit -m x", True)):
            with self.subTest(text=text):
                self.assertEqual(touch.commits(text), want)

    def test_only_reads(self):
        for text, want in (('cat a.py', True), ('cd /r && git diff a.py | head -5', True), ("sed -n '1,5p' a.py 2>&1", True), ('X=1 python3 -W ignore -m unittest tests.a', True),
                           ('grep "a > b; rm" a.py 2>/dev/null', True), ('# 看一眼\ncat a.py', True), ('git --no-pager diff a.py', True), ('git -c a=b log a.py', True), ('python3 -B -m pytest a.py', True), ('sort a.py', True),
                           ('sort -o a.py a.py', False), ('git add a.py && git commit -qm "x"', True), ('git -C /r log -- a.py', True),
                           ('sed -i "" s/a/b/ a.py', False), ('cat x > a.py', False), ('echo x >> a.py', False), ('git checkout -- a.py', False),
                           ('python3 fix.py a.py', False), ("python3 - <<'E'\nopen('a.py')\nE", False), ('cat a.py; mv b a.py', False), ('cat x | tee a.py', False),
                           ('find . -name a.py -delete', False), ('cat <<E > a.py\nx\nE', False), ('cat a.py &\nnpm run fmt', False)):
            with self.subTest(text=text):
                self.assertEqual(touch.only_reads(text), want)

    def test_written(self):
        for text, want in (('git commit -m "修复"', True), ("git commit -m '修复\n\n正文'", True), ('git commit -m 修复 && x', True), ('git commit -m "修复了别的"', False),
                           ('git commit -m "先修复"', False), ("git commit -m 'it'\\''s'", False)):
            with self.subTest(text=text):
                self.assertEqual(touch.written(text, '修复'), want)
        self.assertTrue(touch.written("git commit -m 'it'\\''s ok'", "it's ok"))


if __name__ == '__main__':
    unittest.main()
