"""只读 Git 证据；人工记录可核对，但不视为防篡改证明。"""
import datetime
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from tower_plugins.hub.closeout.close_line_identity import bound, denies_cleanup, read_source
from tower_plugins.hub.closeout.merge_gate import is_plans_link


def git(repo, *args, codes=(0,), **extra):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0', **extra)
    result = subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                             '-C', str(repo), *args], env=env,
                            capture_output=True, text=True, timeout=20)
    if result.returncode not in codes:
        raise ValueError(f'Git 失败 ({result.returncode}) {args[0]}：{result.stderr.strip()}')
    return result


def metadata(data):
    if data.get('version') != 1:
        raise ValueError('manifest 需要 version=1')
    for key in ('repo', 'worktree'):
        if not isinstance(data.get(key), str) or not Path(data[key]).is_absolute():
            raise ValueError(f'缺显式绝对 {key}')
        if str(Path(data[key]).resolve()) != data[key]:
            raise ValueError(f'{key} 必须是规范绝对路径')
    repo, wt, branch = data['repo'], data['worktree'], data.get('branch')
    if data.get('detached') is True:
        if branch != '':
            raise ValueError('无分支工作树须显式给空 branch')
    elif not isinstance(branch, str) or not branch or branch == 'main':
        raise ValueError('须显式给非 main 的本线 branch')
    else:
        git(repo, 'check-ref-format', '--branch', branch)
    if git(repo, 'rev-parse', '--show-toplevel').stdout.strip() != repo:
        raise ValueError('repo 不是明确的主树根目录')
    if git(repo, 'symbolic-ref', '--short', 'HEAD').stdout.strip() != 'main':
        raise ValueError('repo 当前不在 main，不能猜主树')
    if repo == wt:
        raise ValueError('worktree 不能是共享主树')
    base = data.get('base', '')
    if not re.fullmatch('[0-9a-f]{40,64}', base):
        raise ValueError('须显式给完整 base commit')
    if git(repo, 'rev-parse', '--verify', f'{base}^{{commit}}').stdout.strip() != base:
        raise ValueError('base 对象不符')
    bound(data.get('identity', {}))
    return repo, wt, branch


def worktrees(repo):
    raw = git(repo, 'worktree', 'list', '--porcelain', '-z').stdout
    return [field[len('worktree '):] for field in raw.split('\0') if field.startswith('worktree ')]


def snapshot(data):
    repo, wt, branch = metadata(data)
    if wt not in worktrees(repo):
        raise ValueError('删除前快照要求 worktree 仍已注册')
    if git(wt, 'rev-parse', '--show-toplevel').stdout.strip() != wt:
        raise ValueError('worktree 根不符')
    common = lambda p: str(Path(git(p, 'rev-parse', '--path-format=absolute',
                                   '--git-common-dir').stdout.strip()).resolve())
    if common(repo) != common(wt):
        raise ValueError('worktree 不属于给定 repo')
    head = git(wt, 'symbolic-ref', '--quiet', '--short', 'HEAD', codes=(0, 1))
    if head.returncode != (0 if branch else 1) or head.stdout.strip() != branch:
        raise ValueError('worktree 分支不符')
    status = git(wt, 'status', '--porcelain=v1', '-z', '--untracked-files=all').stdout
    if status:
        raise ValueError('本线有未提交/未跟踪文件，不能采集干净快照')
    ignored = git(wt, 'ls-files', '--others', '--ignored', '--exclude-standard', '-z').stdout
    return dict(version=1, identity=bound(data['identity']), repo=repo, worktree=wt,
                branch=branch, base=data['base'], tip=git(wt, 'rev-parse', 'HEAD').stdout.strip(),
                status=status, ignored=[p for p in ignored.split('\0') if p and not (p == 'openspec' and is_plans_link(wt, repo))],
                captured_at=datetime.datetime.now(datetime.timezone.utc).isoformat())


def verify_snapshot(data, snap):
    if not isinstance(snap, dict):
        raise ValueError('快照须为 JSON object')
    for key in ('repo', 'worktree', 'branch', 'base'):
        if snap.get(key) != data[key]:
            raise ValueError(f'删除前快照 {key} 不匹配')
    if snap.get('version') != 1 or bound(snap.get('identity', {})) != bound(data['identity']):
        raise ValueError('快照版本/稳定身份不匹配')
    if snap.get('status') != '' or not snap.get('captured_at'):
        raise ValueError('无可核的删除前干净状态，不能推断无未提交')
    review = data.get('review', {})
    if not review.get('by'):
        raise ValueError('缺人工收尾复核人；JSON 不是机械证明')
    read_source(review.get('source'))
    ignored = snap.get('ignored')
    if not isinstance(ignored, list) or not all(isinstance(p, str) for p in ignored):
        raise ValueError('缺 ignored 遗留清单')
    if any(not review.get('ignored', {}).get(p) for p in ignored):
        raise ValueError('ignored 文件未逐项说明去向及复核来源')


def shared_main_review(repo, review):
    """只硬阻本线明确声明的未提交/未交接主树脏路径；其他脏文件（含同名文件）只提示、原样保留。"""
    raw = git(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all').stdout
    records = iter(raw.split('\0'))
    paths = []
    for record in records:
        if not record:
            continue
        paths.append(record[3:])
        if 'R' in record[:2] or 'C' in record[:2]:
            paths.append(next(records))
    declared = review.get('shared_main', {})
    own = 0
    for path in paths:
        item = declared.get(path)
        if not item:
            continue
        if item.get('disposition') in ('未提交', '未交接') or (
                item.get('owner') == '本线' and item.get('disposition') != '已交接'):
            raise ValueError(f'本线声明的主树脏路径未提交/未交接：{path}')
        read_source(item.get('source'))
        own += 1
    other = len(paths) - own
    return (f'；本线声明的 {own} 个主树路径已交接' if own else '') + (
        f'；共享主树另有 {other} 个脏路径（含可能同名文件），非本线声明，原样保留、未核归属' if other else '')


def own_edits(repo, commit):
    """合并提交和 Git 自动合并的结果差在哪；空串＝没有另外改动。重算出的临时对象放系统临时目录，不写仓库。"""
    objects = git(repo, 'rev-parse', '--path-format=absolute', '--git-path', 'objects').stdout.strip()
    with tempfile.TemporaryDirectory() as temp:
        got = git(repo, 'show', '--remerge-diff', '--format=', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none', commit,
                  GIT_OBJECT_DIRECTORY=temp, GIT_ALTERNATE_OBJECT_DIRECTORIES=objects)
    if got.stderr.strip():  # 重算失败它照样退 0、没有输出，不能当成没改动
        raise ValueError(f'重算合并失败，未核到 main：{commit}：{got.stderr.strip()[:200]}')
    return got.stdout.strip()


def settled_at_sync(repo, commit, tip):
    """先合回 main、再把 main 并进来的改动，上面整段比补丁时两边历史里都有、比不出来。
    改看内容：并进来那一刻整个分支和 main 完全一样，才算之前的都合过；合了又撤销的、只合了一部分的都不算。
    只对一条直线成立，分支里再分叉的由 verify_commits 拦。"""
    for merge in git(repo, 'rev-list', '--merges', '--ancestry-path', f'{commit}..{tip}').stdout.split():
        line, main = (git(repo, 'rev-parse', '--verify', f'{side}^{{tree}}').stdout for side in (merge, f'{merge}^2'))
        if line == main:
            return True
    return False


def was_main(repo, commit):
    """这个提交当过 main 顶端、现在也还在 main 里；合入过 main 的旁支不算。
    main 被快进到别人的合并提交后，原来的顶端会离开 first-parent 直线，所以再查 main 的移动记录。"""
    if git(repo, 'merge-base', '--is-ancestor', commit, 'main', codes=(0, 1)).returncode:
        return False  # 移动记录里也有后来被退掉的
    return any(commit in git(repo, *args).stdout.split() for args in (
        ('rev-list', '--first-parent', 'main'), ('reflog', 'show', '--format=%H', 'refs/heads/main')))


def verify_commits(repo, data, snap):
    tip = snap.get('tip', '')
    if not re.fullmatch('[0-9a-f]{40,64}', tip):
        raise ValueError('缺旧 tip 对象')
    git(repo, 'rev-parse', '--verify', f'{tip}^{{commit}}')
    base = data['base']
    for old, new in ((base, tip), (base, 'main')):
        if git(repo, 'merge-base', '--is-ancestor', old, new, codes=(0, 1)).returncode:
            raise ValueError('base 不是旧 tip/main 的祖先')
    commits = git(repo, 'rev-list', f'{base}..{tip}').stdout.splitlines()
    cherry = git(repo, 'cherry', 'main', tip, base).stdout.splitlines()
    equivalent = {line[2:] for line in cherry if line.startswith('- ')}
    for commit in commits:
        ancestor = git(repo, 'merge-base', '--is-ancestor', commit, 'main', codes=(0, 1))
        if not ancestor.returncode or commit in equivalent:
            continue
        parents = git(repo, 'rev-list', '--parents', '-n1', commit).stdout.split()[1:]
        if len(parents) == 1:
            if settled_at_sync(repo, commit, tip):
                continue
        elif len(parents) == 2:  # 合并提交没有补丁可比：只认把 main 并进来的，且和自动合并的结果一样才算没有自己的活
            if not was_main(repo, parents[1]):
                raise ValueError(f'并进来的不是 main，核不了：{commit}')
            if own_edits(repo, commit):
                raise ValueError(f'合并提交里另有改动，未核到 main：{commit}')
            continue
        raise ValueError(f'旧提交未在 main 或无相同补丁：{commit}')
    return f'{len(commits)} 个提交已核祖先/补丁等价'


def legacy_evidence(repo, data):
    """旧线无删除前快照：机械只核提交已合 main；当时干净/清理由人工声明，不造快照、不称机器证明。"""
    legacy = data.get('legacy')
    tip = legacy.get('tip', '') if isinstance(legacy, dict) else ''
    if not re.fullmatch('[0-9a-f]{40,64}', tip):
        raise ValueError('无删除前快照：须 legacy.tip（旧分支完整 tip）及人工声明，否则阻断，不补造快照')
    review = data.get('review', {})
    if not review.get('by') or not str(legacy.get('attest', '')).strip():
        raise ValueError('旧线须 review.by 与 legacy.attest：人工对可信历史合并/清理记录的明确声明')
    text = Path(read_source(review.get('source'))).read_text(encoding='utf-8')
    if 'discard' in legacy:
        extra = verify_discard(repo, legacy['discard'])
        result = verify_commits(repo, data, dict(tip=tip))
        return f'旧线兼容：{result}；{extra}；未机器核实删除前内容'
    if denies_cleanup(text) or denies_cleanup(legacy['attest']):
        raise ValueError('历史记录/声明明说未清理或未接受，不能按旧线兼容')
    result = verify_commits(repo, data, dict(tip=tip))
    return f'旧线兼容：{result}；当时无未提交/ignored 与清理成功为人工声明（{review["by"]}），未机器核'


def verify_discard(repo, record):
    """用户授权丢弃脏工作树时，核提交/资源现状；删除前脏清单只作人工证据。"""
    words = record.get('authorization', '')
    source = Path(read_source(record.get('source'))).read_text(encoding='utf-8')
    if not isinstance(words, str) or not any(w in words for w in ('作废', '删掉', '丢弃')) or words not in source:
        raise ValueError('作废清理须在来源中保留用户授权原话')
    resources = record.get('resources')
    if not isinstance(resources, list) or not resources:
        raise ValueError('作废清理须列出每个已删除 worktree')
    registered = set(worktrees(repo))
    branches = set(git(repo, 'for-each-ref', '--format=%(refname)', 'refs/heads/').stdout.splitlines())
    commits = 0
    seen_paths = set()
    for item in resources:
        if not isinstance(item, dict):
            raise ValueError('作废清理资源记录须为 object')
        path = item.get('worktree', '')
        if not isinstance(path, str) or not Path(path).is_absolute() or str(Path(path).resolve()) != path:
            raise ValueError('作废清理 worktree 必须是规范绝对路径')
        if path in seen_paths:
            raise ValueError('作废清理 worktree 不得重复')
        seen_paths.add(path)
        if path in registered or os.path.lexists(path):
            raise ValueError(f'作废清理 worktree 仍存在：{path}')
        branch = item.get('branch', '')
        if branch:
            git(repo, 'check-ref-format', '--branch', branch)
            if f'refs/heads/{branch}' in branches:
                raise ValueError(f'作废清理分支仍存在：{branch}')
        dirty = item.get('status_before')
        if not isinstance(dirty, dict) or any(not isinstance(dirty.get(k), list)
                                               for k in ('tracked', 'untracked', 'ignored')):
            raise ValueError('作废清理须人工记录删除前 tracked/untracked/ignored 清单')
        paths = [p for key in ('tracked', 'untracked', 'ignored') for p in dirty[key]]
        if any(not isinstance(p, str) or not p or Path(p).is_absolute() or
               '..' in Path(p).parts or '\x00' in p for p in paths):
            raise ValueError('作废清理清单须使用安全的仓库相对路径')
        if not dirty['tracked'] and not dirty['untracked']:
            raise ValueError('作废清理清单没有列出未提交改动')
        base, tip = item.get('base', ''), item.get('tip', '')
        if not re.fullmatch('[0-9a-f]{40,64}', base) or not re.fullmatch('[0-9a-f]{40,64}', tip):
            raise ValueError('作废清理须记录每个 worktree 的完整 base/tip')
        commits += int(verify_commits(repo, {'base': base}, {'tip': tip}).split()[0])
    return f'用户授权作废 {len(resources)} 个 worktree（{commits} 个提交）'


# 带 {id} 的分支命名；整段按分支名或连字符段比对，不做子串。
OWNED_BRANCH_FORMS = (
    '{id}',          # 协议写的裸编号：9 / 14 / K
    'wt-#{id}',      # 现网线 worktree 命名：wt-#L-resident-restart
    'wt-{id}',
    'worktree-{id}',
    'task-{id}',
    'task{id}',      # task9-dump
    '#{id}',
)


def owned_branches(branches, line_id):
    """本线非 main 分支：分支名整段等于某个命名式，或前若干段正好拼出该命名式。
    子串匹配会把单位数 id 撞到无关分支（#9 实测命中 worktree-10-…、task9-dump3、
    9-case、backup-…20260922 等 7 个）；段匹配下 `9-xxx` 形态算本线、`fix-9-login` 不算。"""
    if not line_id:
        return []
    lid = str(line_id)
    forms = {form.format(id=lid) for form in OWNED_BRANCH_FORMS}
    out = []
    for name in branches:
        if name == 'main':
            continue
        parts = name.split('-')
        heads = {'-'.join(parts[:i]) for i in range(1, len(parts) + 1)}
        if name in forms or heads & forms:
            out.append(name)
    return sorted(out)


def verify_no_code(data, task):
    """纯运行数据线的关线证据：只能人工声明，机械核台账 repo 在 main 且无本线分支/本线声明的脏路径。"""
    if data.get('version') != 1:
        raise ValueError('manifest 需要 version=1')
    forbidden = ('repo', 'worktree', 'branch', 'base', 'snapshot', 'legacy', 'detached')
    if any(key in data for key in forbidden):
        raise ValueError('no-code 不得提供 Git 字段，不能以空值伪造资源证据')
    bound(data.get('identity', {}))
    review = data.get('review')
    if not isinstance(review, dict) or any(not isinstance(review.get(k), str) or
            not review[k].strip() for k in ('by', 'source', 'no_code')):
        raise ValueError('no-code 须 review.by/source/no_code 明确人工核查声明')
    read_source(review['source'])
    repo = task.get('repo') if isinstance(task, dict) else None
    if not isinstance(repo, str) or not Path(repo).is_absolute() or str(Path(repo).resolve()) != repo:
        raise ValueError('no-code 须台账明确规范 repo；不能由当前目录猜测')
    if git(repo, 'rev-parse', '--show-toplevel').stdout.strip() != repo:
        raise ValueError('台账 repo 不是真实 Git 根目录')
    if git(repo, 'symbolic-ref', '--short', 'HEAD').stdout.strip() != 'main':
        raise ValueError('no-code 的台账 repo 不在 main；须先核实本线代码资源')
    shared = shared_main_review(repo, review)
    names = [b[len('refs/heads/'):] for b in
             git(repo, 'for-each-ref', '--format=%(refname)', 'refs/heads/').stdout.splitlines()
             if b.startswith('refs/heads/')]
    owned = owned_branches(names, task.get('id'))
    if owned:
        raise ValueError(f'no-code 声明与本线非 main 分支冲突：{"/".join(owned)}；须先核实本线代码资源')
    return (f'no-code：已核台账 repo/main 与实际脏路径、本线非 main 分支；'
            f'无本线 Git 产物仍为人工声明（{review["by"]}），未机器核；原始成果保留{shared}')


def verify(data, *, task=None):
    mode = data.get('mode', 'code')
    if mode == 'no-code':
        return verify_no_code(data, task)
    if mode != 'code':
        raise ValueError('未知收尾 mode')
    repo, wt, branch = metadata(data)
    if wt in worktrees(repo) or os.path.lexists(wt):
        raise ValueError('worktree 仍注册/存在，未完成删除')
    # show-ref --verify 的非 0 不能直接作不存在；枚举成功后才判断。
    branches = git(repo, 'for-each-ref', '--format=%(refname)', 'refs/heads/').stdout.splitlines()
    if not branch:
        if task and any(task.get(key) and task[key] != data[key]
                        for key in ('repo', 'branch', 'worktree', 'base')):
            raise ValueError('无分支声明与台账冲突')
        names = [ref.removeprefix('refs/heads/') for ref in branches]
        if Path(wt).name in names or owned_branches(names, data['identity']['id']):
            raise ValueError('本线分支仍存在，不能按无分支工作树关线')
    elif f'refs/heads/{branch}' in branches:
        raise ValueError('分支仍存在，即使无未合提交也阻断')
    if data.get('snapshot'):
        snap = json.loads(Path(read_source(data['snapshot'])).read_text(encoding='utf-8'))
        verify_snapshot(data, snap)
        result = verify_commits(repo, data, snap)
    else:
        result = legacy_evidence(repo, data)
    note = shared_main_review(repo, data['review'])
    if not branch:
        result = '无分支工作树；' + result
    return f'{result}；资源已删；人工复核：{data["review"]["by"]}（快照/声明不是防篡改证明）{note}'
