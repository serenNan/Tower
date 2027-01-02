"""Git 集成仅操作临时仓库，不访问真实 worktree。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.hub.closeout.close_line_git as evidence


class GitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo, self.wt = self.root / 'repo', self.root / 'line'
        self.repo.mkdir()
        self.git('init', '-b', 'main')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')
        (self.repo / 'a').write_text('base\n')
        self.git('add', 'a')
        self.git('commit', '-m', 'base')
        base = self.git('rev-parse', 'HEAD')
        self.git('worktree', 'add', '-b', 'line', str(self.wt))
        (self.wt / 'a').write_text('changed\n')
        self.git('add', 'a', cwd=self.wt)
        self.git('commit', '-m', 'change', cwd=self.wt)
        self.data = dict(version=1, identity=dict(id=24, pane='p1', created='today'),
                         repo=str(self.repo), worktree=str(self.wt), branch='line', base=base)
        self.snapshot = evidence.snapshot(self.data)
        self.data['snapshot'] = str(self.root / 'snapshot.json')
        Path(self.data['snapshot']).write_text(json.dumps(self.snapshot))
        source = self.root / 'review.md'
        source.write_text('人工复核删除前状态、ignored 去向和删除操作；签收交接。')
        self.data['review'] = dict(by='测试审核人', source=str(source), ignored={})

    def git(self, *args, cwd=None):
        result = subprocess.run(['git', '-C', str(cwd or self.repo), *args],
                                capture_output=True, text=True, check=True)
        return result.stdout.strip()

    def cleanup_line(self, merged=True):
        if merged:
            self.git('merge', '--ff-only', 'line')
        self.git('worktree', 'remove', str(self.wt))
        self.git('branch', '-D', 'line')

    def test_link_to_private_plans_needs_no_account(self):
        plans = self.repo/'.local/private/openspec'
        plans.mkdir(parents=True)
        (self.repo/'.git/info/exclude').write_text('/openspec\n/notes\n')
        (self.wt/'openspec').symlink_to(plans)
        (self.wt/'notes').write_text('要交代')
        self.assertEqual(evidence.snapshot(self.data)['ignored'], ['notes'])

    def test_merged_deleted_with_review(self):
        self.cleanup_line()
        self.assertIn('人工', evidence.verify(self.data))

    def test_detached_snapshot_requires_actual_detached_head(self):
        self.data.update(branch='', detached=True)
        with self.assertRaisesRegex(ValueError, '分支不符'):
            evidence.snapshot(self.data)
        self.git('switch', '--detach', cwd=self.wt)
        snap = evidence.snapshot(self.data)
        Path(self.data['snapshot']).write_text(json.dumps(snap))
        with self.assertRaisesRegex(ValueError, '仍注册'):
            evidence.verify(self.data)
        self.cleanup_line()
        self.assertIn('无分支', evidence.verify(self.data))

    def test_detached_legacy_requires_explicit_mode_and_review(self):
        self.legacy()
        self.data.update(branch='', detached=True)
        self.assertIn('未机器核', evidence.verify(self.data))
        for invalid in (dict(detached=False), dict(detached=1), dict(branch='main'),
                        dict(branch='line'), dict(branch=None), dict(review={})):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evidence.verify({**self.data, **invalid})
        self.data.pop('detached')
        with self.assertRaises(ValueError):
            evidence.verify(self.data)

    def test_detached_legacy_blocks_unmerged_tip(self):
        self.legacy(merged=False)
        self.data.update(branch='', detached=True)
        with self.assertRaisesRegex(ValueError, '未在 main'):
            evidence.verify(self.data)

    def test_detached_blocks_remaining_task_branch(self):
        self.legacy()
        self.data.update(branch='', detached=True)
        for key in ('branch', 'repo', 'worktree', 'base'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, '台账冲突'):
                evidence.verify(self.data, task={key: 'other'})
        self.git('branch', self.wt.name)
        with self.assertRaisesRegex(ValueError, '分支仍存在'):
            evidence.verify(self.data)
        self.git('branch', '-d', self.wt.name)
        self.git('branch', 'task24-leftover')
        with self.assertRaisesRegex(ValueError, '分支仍存在'):
            evidence.verify(self.data)

    def test_deleted_without_snapshot_or_review_blocks(self):
        self.cleanup_line()
        for key in ('snapshot', 'review'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                evidence.verify({k: v for k, v in self.data.items() if k != key})

    def test_existing_branch_or_worktree_blocks_even_if_merged(self):
        self.git('merge', '--ff-only', 'line')
        with self.assertRaises(ValueError):
            evidence.verify(self.data)
        self.git('worktree', 'remove', str(self.wt))
        with self.assertRaises(ValueError):
            evidence.verify(self.data)

    def test_unmerged_deleted_branch_blocks(self):
        self.cleanup_line(merged=False)
        with self.assertRaises(ValueError):
            evidence.verify(self.data)

    def test_cherry_pick_patch_equivalence(self):
        (self.repo / 'b').write_text('unrelated\n')
        self.git('add', 'b')
        self.git('commit', '-m', 'main ahead')
        self.git('cherry-pick', self.snapshot['tip'])
        self.cleanup_line(merged=False)
        self.assertIn('补丁', evidence.verify(self.data))

    def synced_line(self, tweak=None):
        """本线照规矩把主线并进来再接着改，最后把自己的改动 cherry-pick 回 main；tweak 在合并提交里再动手脚。"""
        (self.repo / 'b').write_text('main\n')
        self.git('add', 'b')
        self.git('commit', '-m', 'main moves')
        self.git('merge', '--no-edit', 'main', cwd=self.wt)
        if tweak:
            tweak()
            self.git('commit', '-a', '--amend', '--no-edit', cwd=self.wt)
        (self.wt / 'c').write_text('more\n')
        self.git('add', 'c', cwd=self.wt)
        self.git('commit', '-m', 'more', cwd=self.wt)
        tip = self.git('rev-parse', 'HEAD', cwd=self.wt)
        self.snapshot['tip'] = tip
        Path(self.data['snapshot']).write_text(json.dumps(self.snapshot))
        return [c for c in self.git('rev-list', '--reverse', '--no-merges', f'main..{tip}').splitlines()]

    def test_syncing_main_into_the_line_is_not_unmerged_work(self):
        for commit in self.synced_line():
            self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        self.assertIn('4 个提交', evidence.verify(self.data))  # 自己两个、主线一个、合并一个

    def test_work_picked_before_the_sync_is_still_recognized(self):
        """改完先合回 main，再把 main 并进来接着改：先合的那个两边历史里都有了，也得认得出。"""
        self.git('cherry-pick', '-x', 'line')  # -x：同一秒内挑过去编号也不会撞
        for commit in self.synced_line()[1:]:
            self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        self.assertIn('提交已核', evidence.verify(self.data))

    def test_work_reverted_on_main_before_the_sync_blocks(self):
        """合回 main 又被撤销，本线随后同步：自动合并会留下本线的改动，main 上却没有，不能凭历史补丁放行。"""
        self.git('cherry-pick', '-x', 'line')
        self.git('revert', '--no-edit', 'HEAD')
        change = self.git('rev-parse', 'line')
        for commit in self.synced_line():
            if commit != change:
                self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        with self.assertRaisesRegex(ValueError, f'无相同补丁：{change}'):
            evidence.verify(self.data)

    def test_unmerged_work_carried_into_a_file_renamed_on_main_blocks(self):
        """main 把文件改了名，同步时 Git 会把本线没合的改动带到新文件名下：按旧文件名找不到差别，也得拦。"""
        self.git('mv', 'a', 'z')
        self.git('commit', '-m', 'rename')
        change = self.git('rev-parse', 'line')
        for commit in self.synced_line():
            if commit != change:
                self.git('cherry-pick', commit)
        self.assertEqual((self.wt / 'z').read_text(), 'changed\n')
        self.cleanup_line(merged=False)
        with self.assertRaisesRegex(ValueError, f'无相同补丁：{change}'):
            evidence.verify(self.data)

    def test_work_still_missing_next_to_a_sync_merge_blocks(self):
        first, last = self.synced_line()
        self.git('cherry-pick', first)
        self.cleanup_line(merged=False)
        with self.assertRaisesRegex(ValueError, f'无相同补丁：{last}'):
            evidence.verify(self.data)

    def test_merge_commit_with_its_own_edits_blocks(self):
        """合并提交里顺手改、顺手删的内容不会跟着 cherry-pick 走，必须拦。"""
        def edit():
            (self.wt / 'b').write_text('只在合并提交里改的\n')

        def drop():
            (self.wt / 'b').unlink()

        for tweak in (edit, drop):
            with self.subTest(tweak=tweak.__name__):
                if tweak is drop:
                    self.temp.cleanup()
                    self.setUp()
                for commit in self.synced_line(tweak):
                    self.git('cherry-pick', commit)
                self.cleanup_line(merged=False)
                with self.assertRaisesRegex(ValueError, '合并提交里另有改动'):
                    evidence.verify(self.data)

    def test_checking_a_sync_merge_never_writes_into_the_repo(self):
        """核对时要重算一遍合并：中途被掐断也不能在仓库里留东西，所以临时对象一开始就放别处。"""
        for commit in self.synced_line():
            self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        objects = self.repo / '.git/objects'
        before = objects.stat().st_mtime_ns
        self.assertIn('提交已核', evidence.verify(self.data))
        self.assertEqual(objects.stat().st_mtime_ns, before)

    def test_merge_that_cannot_be_recomputed_blocks(self):
        """重算失败时 Git 照样退 0、什么都不输出，不能当成「没有另外改动」。"""
        for commit in self.synced_line():
            self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        with mock.patch.object(evidence.tempfile, 'TemporaryDirectory') as temp:
            full = self.root / '写不进去'
            full.mkdir(mode=0o555)
            temp.return_value.__enter__.return_value = str(full)
            with self.assertRaisesRegex(ValueError, '重算合并失败'):
                evidence.verify(self.data)

    def test_submodule_pointer_changed_in_the_merge_blocks_even_if_diff_ignores_it(self):
        self.git('config', 'diff.ignoreSubmodules', 'all')

        def point():
            (self.wt / 'sub').mkdir()
            self.git('update-index', '--add', '--cacheinfo', f'160000,{self.data["base"]},sub', cwd=self.wt)

        for commit in self.synced_line(point):
            self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        with self.assertRaisesRegex(ValueError, '合并提交里另有改动'):
            evidence.verify(self.data)

    def test_only_merges_that_bring_main_in_are_recognized(self):
        """本线里再分叉又合起来的：合并可能悄悄丢掉一边的改动，提交都合过了也不认，留给人核。"""
        for all_picked in (False, True):
            with self.subTest(all_picked=all_picked):
                if all_picked:
                    self.temp.cleanup()
                    self.setUp()
                self.git('branch', 'other')
                self.git('worktree', 'add', str(self.root / 'side'), 'other')
                (self.root / 'side/d').write_text('other\n')
                self.git('add', 'd', cwd=self.root / 'side')
                self.git('commit', '-m', 'other work', cwd=self.root / 'side')
                other = self.git('rev-parse', 'other')
                self.git('merge', '--no-edit', 'other', cwd=self.wt)
                for commit in self.synced_line():
                    if commit != other or all_picked:
                        self.git('cherry-pick', '-x', commit)
                self.cleanup_line(merged=False)
                with self.assertRaisesRegex(ValueError, '并进来的不是 main'):
                    evidence.verify(self.data)

    def test_side_branch_already_merged_into_main_is_still_not_main(self):
        """旁支先被 main 正常合入，本线再并的是旁支、不是 main：它在 main 历史里，但那不是同步主线。"""
        self.git('branch', 'other')
        self.git('worktree', 'add', str(self.root / 'side'), 'other')
        (self.root / 'side/d').write_text('other\n')
        self.git('add', 'd', cwd=self.root / 'side')
        self.git('commit', '-m', 'other work', cwd=self.root / 'side')
        self.git('merge', '--no-ff', '--no-edit', 'other')
        self.git('merge', '--no-edit', 'other', cwd=self.wt)
        for commit in self.synced_line():
            self.git('cherry-pick', '-x', commit)
        self.cleanup_line(merged=False)
        with self.assertRaisesRegex(ValueError, '并进来的不是 main'):
            evidence.verify(self.data)

    def main_moves_onto_another_line(self):
        """别的会话在自己分支上并入 main，再把 main 快进到那个合并提交：原来的 main 顶端从此落到旁支。"""
        old, side = self.git('rev-parse', 'main'), self.root / 'side'
        self.git('worktree', 'add', '-b', 'other', str(side), self.data['base'])
        (side / 'd').write_text('other\n')
        self.git('add', 'd', cwd=side)
        self.git('commit', '-m', 'other work', cwd=side)
        self.git('merge', '--no-edit', 'main', cwd=side)
        self.git('merge', '--ff-only', 'other')
        self.assertNotIn(old, self.git('rev-list', '--first-parent', 'main').splitlines())
        self.git('merge-base', '--is-ancestor', old, 'main')

    def test_synced_main_tip_later_pushed_onto_a_side_line_is_still_main(self):
        """并进来时就是 main 顶端，之后 main 被别的会话快进走了：照样算同步主线。"""
        commits = self.synced_line()
        self.main_moves_onto_another_line()
        for commit in commits:
            self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        self.assertIn('提交已核', evidence.verify(self.data))

    def test_missing_work_blocks_even_after_main_was_pushed_onto_a_side_line(self):
        """缺的是同步之前那个：同步合并本身认得出，也不能顺带放过它。"""
        first, last = self.synced_line()
        self.main_moves_onto_another_line()
        self.git('cherry-pick', last)
        self.cleanup_line(merged=False)
        with self.assertRaisesRegex(ValueError, f'无相同补丁：{first}'):
            evidence.verify(self.data)

    def test_side_lined_main_tip_without_move_records_blocks(self):
        """移动记录过期或没了就认不出当过 main：退回去拦，不能猜。"""
        commits = self.synced_line()
        self.main_moves_onto_another_line()
        for commit in commits:
            self.git('cherry-pick', commit)
        self.cleanup_line(merged=False)
        (self.repo / '.git/logs/refs/heads/main').unlink()
        with self.assertRaisesRegex(ValueError, '并进来的不是 main'):
            evidence.verify(self.data)

    def test_former_main_tip_that_main_dropped_blocks(self):
        """main 指到过、后来又退掉的提交：移动记录里有，但不在现在的 main 里，不能凭记录放行。"""
        commits = self.synced_line()
        self.git('reset', '--hard', self.data['base'])
        for commit in commits:
            self.git('cherry-pick', '-x', commit)
        self.cleanup_line(merged=False)
        with self.assertRaisesRegex(ValueError, '并进来的不是 main'):
            evidence.verify(self.data)

    def test_dirty_and_ignored_need_explicit_disposition(self):
        (self.wt / 'untracked').write_text('retain me')
        with self.assertRaises(ValueError):
            evidence.snapshot(self.data)
        (self.wt / 'untracked').unlink()
        (self.wt / '.gitignore').write_text('cache\n')
        self.git('add', '.gitignore', cwd=self.wt)
        self.git('commit', '-m', 'ignore', cwd=self.wt)
        (self.wt / 'cache').write_text('local artifact')
        snap = evidence.snapshot(self.data)
        self.assertTrue(snap['ignored'])
        Path(self.data['snapshot']).write_text(json.dumps(snap))
        self.git('merge', '--ff-only', 'line')
        (self.wt / 'cache').unlink()
        self.cleanup_line(merged=False)
        with self.assertRaises(ValueError):
            evidence.verify(self.data)
        self.data['review']['ignored'] = {p: '人工确认已备份后删除' for p in snap['ignored']}
        self.assertIn('人工', evidence.verify(self.data))

    def test_git_errors_are_not_empty(self):
        failed = subprocess.CompletedProcess([], 128, '', 'bad repository')
        with mock.patch.object(evidence.subprocess, 'run', return_value=failed):
            with self.assertRaises(ValueError):
                evidence.snapshot(self.data)

    def test_unrelated_shared_main_dirt_is_noted_not_blocked(self):
        self.cleanup_line()
        (self.repo / 'other-session').write_text('unrelated')
        self.assertIn('原样保留', evidence.verify(self.data))

    def test_same_file_dirt_alone_is_only_noted(self):
        self.cleanup_line()
        (self.repo / 'a').write_text('someone else editing\n')
        self.assertIn('原样保留', evidence.verify(self.data))

    def test_declared_line_uncommitted_dirt_blocks_even_when_new_file(self):
        self.cleanup_line()
        (self.repo / 'new-own-file').write_text('mine')
        for entry in (dict(owner='本线', disposition='未提交'), dict(owner='本线', disposition='未交接')):
            self.data['review']['shared_main'] = {'new-own-file': entry | dict(source=self.data['review']['source'])}
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                evidence.verify(self.data)
        ok = dict(owner='本线', disposition='已交接', source=self.data['review']['source'])
        self.data['review']['shared_main'] = {'new-own-file': ok}
        self.assertIn('已交接', evidence.verify(self.data))
        (self.repo / 'new-own-file').unlink()
        self.data['review']['shared_main'] = {'new-own-file': dict(owner='本线', disposition='未提交')}
        evidence.verify(self.data)  # 声明的路径已不脏则不阻

    def test_shared_main_status_failure_blocks(self):
        self.cleanup_line()
        real = evidence.git

        def flaky(repo, *args, **kw):
            if args[:1] == ('status',) and str(repo) == str(self.repo):
                raise ValueError('Git 失败 (128) status')
            return real(repo, *args, **kw)
        with mock.patch.object(evidence, 'git', side_effect=flaky), self.assertRaises(ValueError):
            evidence.verify(self.data)

    def legacy(self, merged=True):
        """旧线：无删除前快照；机械核 Git，历史干净/清理由人工声明。"""
        self.cleanup_line(merged)
        del self.data['snapshot']
        Path(self.data['review']['source']).write_text('部署台合并清理成功报告：当时无未提交，ignored 已核')
        self.data['legacy'] = dict(tip=self.snapshot['tip'], attest='已核当时合并/清理成功，无未提交、ignored 已处理')

    def test_legacy_marks_manual_attestation_not_machine_proof(self):
        self.legacy()
        out = evidence.verify(self.data)
        self.assertIn('旧线兼容', out)
        self.assertIn('人工声明', out)
        self.assertIn('未机器核', out)

    def test_legacy_blocks_without_attestation_tip_reviewer_or_merge(self):
        self.legacy()
        for mutate in (lambda d: d.pop('legacy'), lambda d: d['legacy'].pop('attest'),
                       lambda d: d['legacy'].pop('tip'), lambda d: d['review'].pop('by')):
            data = json.loads(json.dumps(self.data))
            mutate(data)
            with self.subTest(), self.assertRaises(ValueError):
                evidence.verify(data)
        self.git('checkout', '-q', '-B', 'main', self.snapshot['base'])
        with self.assertRaises(ValueError):
            evidence.verify(self.data)

    def test_legacy_rejects_source_that_denies_cleanup(self):
        self.legacy()
        Path(self.data['review']['source']).write_text(
            f"tip {self.snapshot['tip'][:7]}：仍有未提交，尚未运行 merge_small")
        with self.assertRaises(ValueError):
            evidence.verify(self.data)

    def test_empty_discard_does_not_fall_back_to_clean_legacy(self):
        self.legacy()
        self.data['legacy']['discard'] = {}
        with self.assertRaises(ValueError):
            evidence.verify(self.data)

    def discarded_legacy(self):
        (self.wt / 'a').write_text('discarded edit\n')
        (self.wt / 'untracked').write_text('discarded file\n')
        before = self.git('status', '--porcelain=v1', '-uall', cwd=self.wt).splitlines()
        self.git('merge', '--ff-only', 'line')
        self.git('worktree', 'remove', '--force', str(self.wt))
        self.git('branch', '-D', 'line')
        del self.data['snapshot']
        words = '作废；不需要了，删掉吧'
        Path(self.data['review']['source']).write_text(f'用户原话：{words}；改动随 worktree 删除。')
        self.data['legacy'] = dict(
            tip=self.snapshot['tip'], attest='用户明确授权作废并删除未提交改动。',
            discard=dict(authorization=words, source=self.data['review']['source'],
                         resources=[dict(worktree=str(self.wt), branch='line', base=self.data['base'],
                                         tip=self.snapshot['tip'], status_before=dict(
                                             tracked=[p[3:] for p in before if p.startswith(' M')],
                                             untracked=[p[3:] for p in before if p.startswith('??')],
                                             ignored=[]))]))
        result = evidence.verify(self.data)
        self.assertIn('用户授权作废', result)
        self.assertNotIn('当时无未提交', result)
        return self.data

    def test_legacy_accepts_explicit_user_authorized_discard_without_claiming_clean(self):
        self.discarded_legacy()

    def test_discard_rejects_missing_authorization_and_unsafe_status_paths(self):
        data = self.discarded_legacy()
        bad = json.loads(json.dumps(self.data))
        bad['legacy']['discard']['authorization'] = '清理'
        with self.assertRaises(ValueError):
            evidence.verify(bad)
        bad = json.loads(json.dumps(self.data))
        bad['legacy']['discard'] = {}
        with self.assertRaises(ValueError):
            evidence.verify(bad)
        bad = json.loads(json.dumps(self.data))
        bad['legacy']['discard']['resources'][0]['status_before']['untracked'] = ['../outside']
        with self.assertRaises(ValueError):
            evidence.verify(bad)
        self.assertTrue(data['legacy']['discard']['resources'])

    def test_discard_rejects_resources_not_yet_removed(self):
        (self.wt / 'untracked').write_text('discard me')
        before = self.git('status', '--porcelain=v1', '-uall', cwd=self.wt).splitlines()
        words = '作废；不需要了，删掉吧'
        source = Path(self.data['review']['source'])
        source.write_text(f'用户原话：{words}')
        self.data['legacy'] = dict(tip=self.snapshot['tip'], attest='用户授权作废。', discard=dict(
            authorization=words, source=str(source), resources=[dict(
                worktree=str(self.wt), branch='line', base=self.data['base'], tip=self.snapshot['tip'],
                status_before=dict(tracked=[p[3:] for p in before if p.startswith(' M')],
                                   untracked=[p[3:] for p in before if p.startswith('??')], ignored=[]))]))
        with self.assertRaisesRegex(ValueError, '仍注册/存在'):
            evidence.verify(self.data)

    def test_legacy_does_not_replace_present_bad_snapshot(self):
        self.legacy()
        bad = self.root / 'bad.json'
        bad.write_text(json.dumps(self.snapshot | dict(status=' M a')))
        self.data['snapshot'] = str(bad)
        with self.assertRaises(ValueError):
            evidence.verify(self.data)

    def test_snapshot_bound_to_identity(self):
        self.cleanup_line()
        self.data['identity']['created'] = 'reused'
        with self.assertRaises(ValueError):
            evidence.verify(self.data)


if __name__ == '__main__':
    unittest.main()


def call_owned(branch, line_id):
    return evidence.owned_branches([branch], str(line_id))


class OwnedBranchTests(unittest.TestCase):
    """no-code 关线时，单位数 id 子串匹配会命中无关分支（#9 实测 7 个）。"""

    def test_single_digit_id_does_not_hit_unrelated_branches(self):
        unrelated = ['worktree-10-oney789400', 'worktree-task9-dump3', '9abc',
                     'backup-before-rebase-20260922', 'worktree-agent-a018',
                     'worktree-gh-270000010', 'wt-#L-resident-restart', 'main',
                     'fix-9-login', 'backup-9-20260922']
        for branch in unrelated:
            with self.subTest(branch=branch):
                self.assertEqual(call_owned(branch, '9'), [])

    def test_own_line_branch_still_matches(self):
        for branch in ('9', '9-xxx', 'worktree-9-abc', 'task9-dump', 'wt-#9-dump', 'wt-9-x',
                       '#9-x', 'task-9-x'):
            with self.subTest(branch=branch):
                self.assertEqual(call_owned(branch, '9'), [branch])

    def test_id_20_not_hit_by_trailing_or_embedded_number(self):
        """#20 被 17-deploy-a62cef20（尾号）和 backup-…20260922（含 20260922）误命中。"""
        for branch in ('17-deploy-a62cef20', 'backup-before-rebase-20260922', 'worktree-10-oney789400'):
            with self.subTest(branch=branch):
                self.assertEqual(call_owned(branch, '20'), [])
        for branch in ('20-xxx', 'worktree-20-xxx', '20', 'wt-#20-x'):
            with self.subTest(branch=branch):
                self.assertEqual(call_owned(branch, '20'), [branch])

    def test_multi_digit_id_not_confused_with_longer_number(self):
        self.assertEqual(call_owned('14-xxx', '14'), ['14-xxx'])
        self.assertEqual(call_owned('114-xxx', '14'), [])
        self.assertEqual(call_owned('114-xxx', '114'), ['114-xxx'])
        self.assertEqual(call_owned('14-xxx', '114'), [])

    def test_letter_id(self):
        self.assertEqual(call_owned('E-xxx', 'E'), ['E-xxx'])
        self.assertEqual(call_owned('EE-xxx', 'E'), [])


class NoCodeOwnedBranchTests(unittest.TestCase):
    """no-code 关线：单位数 id 撞无关分支曾被误判为冲突，纯运行数据线关不掉（#9）。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.source = self.root / 'review.md'
        self.source.write_text('纯运行数据线，未创建分支、worktree 或代码改动。')

        def git(*args):
            return subprocess.run(['git', '-C', str(self.repo), *args], capture_output=True,
                                  text=True, check=True).stdout.strip()
        git('init', '-b', 'main')
        git('config', 'user.email', 't@example.invalid')
        git('config', 'user.name', 'Test')
        (self.repo / 'a').write_text('base')
        git('add', 'a')
        git('commit', '-m', 'base')
        self.git = git

    def manifest(self, line_id):
        task = dict(id=line_id, pane='w2M:pGF', created='2026-10-20T10:00', repo=str(self.repo))
        data = dict(version=1, mode='no-code',
                    identity={k: task[k] for k in ('id', 'pane', 'created')},
                    review=dict(by='核查人', source=str(self.source),
                                no_code='纯运行数据线，无本线 Git 产物', shared_main={}))
        return task, data

    def test_conflicting_branches_are_cleared_by_stale_unrelated_names(self):
        for branch in ('10-case', 'worktree-10-oney789400', 'worktree-task9-dump3',
                       'backup-before-rebase-20260922', 'wt-#L-resident-restart',
                       'fix-99-login', 'backup-9-20260922'):
            self.git('branch', branch)
        task, data = self.manifest('9')
        with mock.patch.object(evidence, 'git', wraps=evidence.git):
            self.assertIn('no-code', evidence.verify(data, task=task))

    def test_no_code_blocks_any_git_field_instead_of_switching_mode(self):
        """no-code 下出现 Git 字段是阻断，不是改走 Git 检查；空值也算伪造。"""
        for key in ('repo', 'worktree', 'branch', 'base', 'snapshot', 'legacy'):
            for value in ('x', '', None):
                with self.subTest(key=key, value=value):
                    task, data = self.manifest('9')
                    data[key] = value
                    with self.assertRaisesRegex(ValueError, 'no-code 不得提供 Git 字段'):
                        evidence.verify(data, task=task)

    def test_real_own_branch_still_blocks(self):
        self.git('branch', 'worktree-9-dump')
        task, data = self.manifest('9')
        with self.assertRaisesRegex(ValueError, 'worktree-9-dump'):
            evidence.verify(data, task=task)

    def test_mixed_case_unrelated_branches_pass_on_real_repo(self):
        for branch in ('9abc', 'fix-9-login', 'backup-9-20260922', 'task9x'):
            self.git('branch', branch)
        task, data = self.manifest('9')
        self.assertIn('no-code', evidence.verify(data, task=task))

    def test_branch_with_double_digit_and_own_form_blocks(self):
        self.git('branch', 'worktree-9-dump')
        task, data = self.manifest('9')
        with self.assertRaisesRegex(ValueError, 'worktree-9-dump'):
            evidence.verify(data, task=task)

    def test_id_20_line_closes_past_other_lines_branches(self):
        for branch in ('17-deploy-a62cef20', 'backup-before-rebase-20260922'):
            self.git('branch', branch)
        task, data = self.manifest('20')
        self.assertIn('no-code', evidence.verify(data, task=task))

    def test_id_20_own_branch_still_blocks(self):
        self.git('branch', '20-xxx')
        self.git('branch', 'worktree-20-xxx')
        task, data = self.manifest('20')
        with self.assertRaisesRegex(ValueError, '20-xxx/worktree-20-xxx'):
            evidence.verify(data, task=task)

    def test_multi_digit_id_does_not_hit_longer_number_branch(self):
        self.git('branch', '114-xxx')
        task, data = self.manifest('14')
        self.assertIn('no-code', evidence.verify(data, task=task))
        task, data = self.manifest('114')
        with self.assertRaisesRegex(ValueError, '114-xxx'):
            evidence.verify(data, task=task)
