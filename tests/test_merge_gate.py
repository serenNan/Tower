"""合并分档集成测试：临时Git仓库，脚本只读、无外部服务。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'tower_plugins/hub/closeout/merge_gate.py'
sys.path.insert(0, str(SCRIPT.parents[3]))
import tower_plugins.hub.closeout.merge_gate as gate_mod


class MergeGateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.new_repo('repo')

    def git(self, repo, *args):
        return subprocess.check_output(['git', '-c', 'user.name=Gate Test', '-c',
            'user.email=gate@example.invalid', '-c', 'commit.gpgsign=false', '-c',
            'core.hooksPath=/dev/null', '-C', str(repo), *args], stderr=subprocess.PIPE, text=True).strip()

    def write(self, repo, files):
        for name, text in files.items():
            p = repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def new_repo(self, name):
        repo = self.root / name
        repo.mkdir()
        self.git(repo, 'init', '-q', '-b', 'topic')
        self.git(repo, 'config', 'diff.renames', 'true')
        self.write(repo, {'README.md': 'readme', 'src/keep.py': 'print(1)\n',
                          'src/remove.py': 'print(2)\n', 'tests/test_keep.py': 'old test'})
        self.commit(repo)
        self.git(repo, 'branch', 'main')
        return repo

    def commit(self, repo):
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-qm', 'fixture')

    def changed(self, files=None, deleted=(), repo=None):
        repo = repo or self.repo
        self.write(repo, files or {})
        for name in deleted:
            (repo / name).unlink()
        self.commit(repo)
        return repo

    def gate(self, repo=None, branch='topic', base=None):
        repo = repo or self.repo
        before = (self.git(repo, 'status', '--porcelain'), self.git(repo, 'rev-parse', 'HEAD')) if (repo / '.git').exists() else None
        cmd = [sys.executable, str(SCRIPT), '--repo', str(repo), '--branch', branch]
        if base is not None:
            cmd += ['--base', base]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        self.assertEqual(len(p.stdout.splitlines()), 1, p.stderr)
        self.assertTrue(p.stdout.startswith('SMALL ' if p.returncode == 0 else 'BIG '), p.stdout)
        if before is not None:
            self.assertEqual(before, (self.git(repo, 'status', '--porcelain'), self.git(repo, 'rev-parse', 'HEAD')))
        return p.returncode, p.stdout.strip()

    def test_small_one_source_with_test(self):
        self.changed({'src/keep.py': 'new', 'tests/test_keep.py': 'new test'})
        self.assertEqual(self.gate()[0], 0)

    def test_two_sources_and_markdown_do_not_hit_three_file_limit(self):
        self.changed({'src/keep.py': 'new', 'src/other.py': 'new', 'notes.md': 'docs', 'tests/test_keep.py': 'test'})
        self.assertEqual(self.gate()[0], 0)

    def test_empty_diff_and_document_only_are_small(self):
        self.assertEqual(self.gate()[0], 0)
        self.changed({'notes.md': 'docs'})
        self.assertEqual(self.gate()[0], 0)

    def test_eight_non_test_files_are_big(self):
        seven = {f'src/f{i}.py': str(i) for i in range(gate_mod.SOURCE_MAX - 1)}
        self.changed({**seven, 'tests/test_keep.py': 'test'})
        self.assertEqual(self.gate()[0], 0)
        self.changed({f'src/f{gate_mod.SOURCE_MAX - 1}.py': 'last', 'tests/test_keep.py': 'test'})
        code, reason = self.gate()
        self.assertEqual(code, 2)
        self.assertIn(str(gate_mod.SOURCE_MAX), reason)
        self.assertIn('非测试', reason)

    def test_all_test_name_patterns_are_excluded(self):
        for i, name in enumerate(('nested/tests/check.py', 'src/test_widget.py', 'src/widget_test.go')):
            with self.subTest(name=name):
                repo = self.new_repo(f'testnames{i}')
                self.changed({'src/a.py': 'a', 'src/b.py': 'b', name: 'test'}, repo=repo)
                self.assertEqual(self.gate(repo)[0], 0)

    def test_tests_only_and_deleted_markdown_are_small(self):
        self.changed({'tests/new.py': 'test'}, deleted=('README.md',))
        self.assertEqual(self.gate()[0], 0)

    def test_dependency_patterns_are_big(self):
        names = ('requirements.txt', 'requirements-dev.txt', 'pyproject.toml', 'package.json',
                 'package-lock.json', 'poetry.lock', 'Pipfile', 'Pipfile.lock', 'go.mod', 'Cargo.toml')
        for i, name in enumerate(names):
            with self.subTest(name=name):
                repo = self.new_repo(f'dep{i}')
                self.changed({name: 'dependency', 'tests/test_keep.py': 'test'}, repo=repo)
                code, reason = self.gate(repo)
                self.assertEqual(code, 2)
                self.assertIn('依赖', reason)

    def test_contract_and_data_patterns_are_big(self):
        for i, name in enumerate(('migrations/change.py', 'src/schema.py', 'alembic/env.py',
                                  'query.sql', 'api/openapi.yaml', 'wire/api.proto')):
            with self.subTest(name=name):
                repo = self.new_repo(f'contract{i}')
                self.changed({name: 'contract', 'tests/test_keep.py': 'test'}, repo=repo)
                code, reason = self.gate(repo)
                self.assertEqual(code, 2)
                self.assertIn('契约/数据', reason)

    def test_deleting_source_with_test_is_small(self):
        self.changed({'tests/test_keep.py': 'test'}, deleted=('src/remove.py',))
        self.assertEqual(self.gate()[0], 0)

    def test_no_test_change_with_source_is_big(self):
        self.changed({'src/keep.py': 'new'})
        self.assertEqual(self.gate(), (2, 'BIG 无测试改动'))

    def test_configured_core_prefix_is_big(self):
        self.changed({'src/keep.py': 'new', 'tests/test_keep.py': 'test'})
        self.write(self.repo, {'.merge-gate.json': json.dumps({'core': ['src/'], 'big_always': False})})
        code, reason = self.gate()
        self.assertEqual(code, 2)
        self.assertIn('核心路径', reason)

    def test_big_always_blocks_even_empty_diff(self):
        self.write(self.repo, {'.merge-gate.json': '{"core": [], "big_always": true}'})
        self.assertEqual(self.gate(), (2, 'BIG 仓库配置 big_always=true'))

    def test_false_big_always_does_not_block_small(self):
        self.changed({'src/keep.py': 'new', 'tests/test_keep.py': 'test'})
        self.write(self.repo, {'.merge-gate.json': '{"core": [], "big_always": false}'})
        self.assertEqual(self.gate()[0], 0)

    def test_reasons_are_accumulated(self):
        many = {f'src/f{i}.py': str(i) for i in range(gate_mod.SOURCE_MAX - 1)}
        self.changed({**many, 'requirements.txt': 'dep'})
        code, reason = self.gate()
        self.assertEqual(code, 2)
        for expected in ('非测试', '依赖', '无测试改动', '；'):
            self.assertIn(expected, reason)

    def test_rename_counts_once_and_checks_old_core_path(self):
        (self.repo / 'src/keep.py').rename(self.repo / 'src/renamed.py')
        self.changed({'src/remove.py': 'new', 'tests/test_keep.py': 'test'})
        self.assertEqual(self.gate()[0], 0)
        self.write(self.repo, {'.merge-gate.json': '{"core": ["src/keep.py"]}'})
        code, reason = self.gate()
        self.assertEqual(code, 2)
        self.assertIn('核心路径', reason)

    def test_paths_with_newlines_keep_one_line_output(self):
        self.changed({'requirements\nextra.txt': 'dep', 'tests/test_keep.py': 'test'})
        code, reason = self.gate()
        self.assertEqual(code, 2)
        self.assertIn('依赖', reason)
        self.assertIn('\\n', reason)

    def test_missing_branch_and_base_are_errors(self):
        for options in ({'branch': 'missing'}, {'base': 'missing'}):
            with self.subTest(options=options):
                code, reason = self.gate(**options)
                self.assertEqual(code, 1)
                self.assertIn('出错', reason)

    def test_non_repository_is_error(self):
        directory = self.root / 'not-a-repo'
        directory.mkdir()
        self.assertEqual(self.gate(directory)[0], 1)

    def test_invalid_config_is_error(self):
        for config in ('not json', '[]', '{"core": "src/"}', '{"core": [1]}', '{"big_always": "false"}'):
            with self.subTest(config=config):
                self.write(self.repo, {'.merge-gate.json': config})
                code, reason = self.gate()
                self.assertEqual(code, 1)
                self.assertIn('配置', reason)

    def test_explicit_base_uses_three_dot_merge_base(self):
        self.git(self.repo, 'branch', 'release')
        self.changed({'src/keep.py': 'new', 'tests/test_keep.py': 'test'})
        self.assertEqual(self.gate(base='release')[0], 0)

    def test_three_dot_excludes_base_only_dependency_change(self):
        self.changed({'src/keep.py': 'new', 'tests/test_keep.py': 'test'})
        base_tree = self.root / 'base-worktree'
        self.git(self.repo, 'worktree', 'add', '-q', str(base_tree), 'main')
        self.changed({'package.json': 'base-only dependency'}, repo=base_tree)
        self.assertEqual(self.gate()[0], 0)

    def test_bad_arguments_are_one_line_errors(self):
        p = subprocess.run([sys.executable, str(SCRIPT), '--branch', 'topic'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(len(p.stdout.splitlines()), 1)
        self.assertTrue(p.stdout.startswith('BIG 出错：'))


class LightOkTest(unittest.TestCase):
    """--light-ok：原生壳/文档不计源文件；默认行为不变。"""
    SHELL = [('M', ['ios/TowerMirror/X.swift']), ('M', ['ios/TowerMirror/project.yml']),
             ('A', ['docs/a.html'])]

    def classify(self, entries, light_ok=False, config=None):
        return gate_mod.classify(entries, config or {}, light_ok)

    def test_light_paths_are_small_with_switch_on(self):
        self.assertEqual(self.classify(self.SHELL, light_ok=True), [])

    def test_python_under_light_prefix_is_still_source(self):
        reasons = self.classify([('M', ['docs/x.py'])], light_ok=True)
        self.assertIn('无测试改动', reasons)

    def test_same_change_is_big_with_switch_off(self):
        reasons = self.classify(self.SHELL)
        self.assertIn('无测试改动', reasons)

    def test_too_many_light_files_are_big(self):
        entries = [('M', [f'docs/p{i}.html']) for i in range(gate_mod.LIGHT_MAX)]
        reasons = self.classify(entries, light_ok=True)
        self.assertIn(f'文档/原生壳文件{gate_mod.LIGHT_MAX}个（≥{gate_mod.LIGHT_MAX}）', reasons)
        self.assertNotIn('无测试改动', reasons)

    def test_light_with_source_still_needs_test(self):
        reasons = self.classify([*self.SHELL, ('M', ['src/a.py'])], light_ok=True)
        self.assertEqual(reasons, ['无测试改动'])

    def test_dependency_and_contract_still_apply_to_light_paths(self):
        for name, expected in (('ios/TowerMirror/x.lock', '依赖文件'),
                               ('ios/TowerMirror/api.proto', '契约/数据'),
                               ('docs/schema.md', '契约/数据')):
            with self.subTest(name=name):
                reasons = self.classify([('M', [name])], light_ok=True)
                self.assertTrue(any(expected in r for r in reasons), reasons)

    def test_is_light_matches_lowercase_prefixes_and_names(self):
        for path in ('IOS/TowerMirror/X.swift', 'docs/a.html', 'openspec/x/y.md', 'README', 'NOTES.md'):
            self.assertTrue(gate_mod.is_light(path), path)
        for path in ('src/a.py', 'ios/other/x.swift', 'app.py'):
            self.assertFalse(gate_mod.is_light(path), path)


if __name__ == '__main__':
    unittest.main()
