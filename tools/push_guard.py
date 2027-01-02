#!/usr/bin/env python3
"""推送前拦真实信息：推到公开仓收不回来，所以直接查每个将要上传的文件、提交和标签的原始内容，中途加了又删的也算；查不成就不许推。

用法：push_guard.py <远端名> <地址>     git 的 pre-push 钩子调，标准输入是 git 给的分支清单（public_guard.py install 一起装）
      push_guard.py tree [提交]        查某个提交的整份文件，列出还不能公开的，默认 HEAD
名单在主仓库 .local/opensource/（别处的克隆用环境变量 TOWER_GUARD_LOCAL 指到那个 .local）：
  replacements.txt  真实名字和标识      personal_paths.txt  只归自己的目录，一行一条正则
  authors.txt       能露出去的作者邮箱  private_remotes.txt 不用查的私有仓，写「用户/仓库」或完整地址
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import public_guard as guard  # noqa: E402

NONE = '0' * 40
NEED = ('replacements.txt', 'personal_paths.txt', 'authors.txt')
KEYFILE = re.compile(r'(?i)\.(?:p12|pfx|pem|key|keystore|jks|p8|mobileprovision|keychain(?:-db)?)$|(?:^|/)(?:\.env|id_(?:rsa|dsa|ecdsa|ed25519))$')
CANARY = 'ghp_' + 'x7Kq2Vb9Tz4Lm6Wd8Rf3' + 'Yc5Nh1Pj0Sg2Ue4A'  # 编的：混进去看密钥检查是不是真在干活


class Refuse(Exception):
    pass


def plain_env():
    return {**os.environ, 'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_GRAFT_FILE': os.devnull}


def git(*args, data=None):
    """原样取字节；不认「替身提交」，推上去的是原件。"""
    with tempfile.TemporaryFile() as ask:  # 要问的先写进文件：用管道喂几千行时，两边会互相等，永远停住
        ask.write(data or b'')
        ask.seek(0)
        return subprocess.run(['git', '-c', 'core.quotePath=false', *args], stdin=ask, capture_output=True, check=True, env=plain_env()).stdout


def has(*args):
    return subprocess.run(['git', *args], capture_output=True, env=plain_env()).returncode == 0


def is_private(url, listed):
    named = re.fullmatch(r'(?:https://(?:[^@/]+@)?github\.com/|(?:ssh://)?git@github\.com[:/])([^/]+/[^/]+?)(?:\.git)?/?', url)
    return url in listed or bool(named and named[1].lower() in {one.lower() for one in listed})


class Rules:
    """缺一样名单、有一条看不懂，都不许推。"""

    def __init__(self, local):
        lists = local/'opensource'
        for name in NEED:
            if not guard._lines(lists/name):
                raise Refuse(f'名单 {name} 没有或是空的，查不了')
        try:
            self.text = {kind: re.compile(rule.pattern, rule.flags | re.M) for kind, rule in guard.patterns(local, strict=True).items()}
            words = guard.names(local, strict=True)[0]
        except ValueError as why:
            raise Refuse(f'名单 {why}，查不了') from None
        try:
            self.paths = re.compile('|'.join(f'(?:{one})' for one in guard._lines(lists/'personal_paths.txt')))
        except re.error:
            raise Refuse('名单 personal_paths.txt 有一条写坏了，查不了') from None
        self.mails = {one.strip().lower() for one in guard._lines(lists/'authors.txt')}
        codes = {re.escape(word.encode(code)) for word in words for code in ('gb18030', 'utf-16-le', 'utf-16-be')}
        self.raw = re.compile(b'|'.join(sorted(codes, key=len, reverse=True)) or b'(?!)')  # 夹在乱码中间、解码会错位的，按字节找

    def hits(self, data):
        """-> [(行号, 类别, 命中的值)]，值只用来和公开版比，不往外打。不是 UTF-8 的，按中文 Windows 和 UTF-16 的写法各读一遍，再按字节找一遍名字。"""
        try:
            texts, odd = [data.decode('utf-8')], b'\0' in data
        except UnicodeDecodeError:
            texts, odd = [data.decode('utf-8', 'replace'), data.decode('gb18030', 'replace')], True
        if odd:
            texts += [data[skip:].decode(code, 'replace') for code in ('utf-16-le', 'utf-16-be') for skip in (0, 1)]
        found = [(text.count('\n', 0, hit.start()) + 1, kind, hit.group()) for text in texts for kind, rule in self.text.items() for hit in rule.finditer(text)]
        if odd:
            found += [(data.count(b'\n', 0, hit.start()) + 1, '其他编码写的真实名字', hit.group()) for hit in self.raw.finditer(data)]
        return list(dict.fromkeys(found))

    def hide(self, text):
        return guard.hide(text, self.text)


def contents(shas):
    """-> {编号: (类型, 内容)}"""
    out, at, found = git('cat-file', '--batch', data='\n'.join(shas).encode() + b'\n') if shas else b'', 0, {}
    for sha in shas:
        end = out.index(b'\n', at)
        _, kind, size = out[at:end].split()
        at = end + 1 + int(size)
        found[sha], at = (kind.decode(), out[end + 1:at]), at + 1
    return found


def in_tips(tips, path):
    """公开版各分支上同一个文件现在的内容：里面已有的值早就公开了，不重复拦。"""
    return [git('cat-file', 'blob', f'{tip}:{path}') for tip in tips if has('cat-file', '-e', f'{tip}:{path}')]


def check_secrets(files, tips):
    """files: [(说法, 路径, 内容)]。写进临时目录用默认规则查：仓库自带的配置、忽略标记、文件属性都不管用。"""
    def run(folder, items):
        for number, data in enumerate(items):
            (folder/f'{number}.txt').write_bytes(b'\n' + data)  # 垫一行：开头像 PDF、压缩包的文件会被它整个跳过
            if b'\0' in data:  # UTF-16 里的密钥，字母之间夹着空字节
                (folder/f'{number}.txt.wide.txt').write_bytes(b'\n' + data.replace(b'\0', b''))
        (folder/'canary.txt').write_text(f'token = "{CANARY}"\n')
        conf, report = folder.parent/'conf.toml', folder.parent/'report.json'
        conf.write_text('[extend]\nuseDefault = true\n')
        env = {key: value for key, value in os.environ.items() if not key.startswith(('GITLEAKS_', 'GIT_'))}
        subprocess.run(['gitleaks', 'dir', str(folder), '--no-banner', '-c', str(conf), '-i', str(folder.parent), '--ignore-gitleaks-allow',
                        '--exit-code', '0', '-f', 'json', '-r', str(report)], capture_output=True, check=True, cwd=folder.parent, env=env)
        rows = json.loads(report.read_text(encoding='utf-8'))
        if not any(CANARY in row['Secret'] for row in rows):
            raise Refuse('gitleaks 没查出故意放的假密钥，检查没起作用')
        return [(int(Path(row['File']).name.split('.')[0]), row['StartLine'] - 1, row['RuleID'], row['Secret']) for row in rows if Path(row['File']).name != 'canary.txt']

    with tempfile.TemporaryDirectory() as top:
        top = Path(top)
        (top/'new').mkdir(), (top/'old').mkdir()
        rows = run(top/'new', [data for _, _, data in files])
        olds = {path: b'\n'.join(old + b'\n' + old.replace(b'\0', b'') for old in in_tips(tips, path)) for path in {files[row[0]][1] for row in rows}}
        return [f'{files[number][0]}:{line} 疑似密钥 {rule}' for number, line, rule, secret in rows if secret.encode() not in olds[files[number][1]]]


def where(blob, todo, exclude):
    """最早带进这份内容的提交（后面删掉它的提交也会被列出来，所以取最早）。"""
    sha = git('log', '-m', '--reverse', '--topo-order', '--format=%h', '--abbrev=8', '--no-color', f'--find-object={blob}', *todo, *exclude).decode().split()
    return sha[0] if sha else '某个提交'


def check_commit(sha, raw, rules):
    """提交原件整个查：作者、说明、合并时带进来的标签；说明里 # 开头的行也会上传。"""
    top, gap, body = raw.partition(b'\n\n')
    mails = {one.lower() for one in re.findall(r'(?m)^ ?(?:author|committer|tagger) .*<([^<>\n]*)> \S+ \S+$', top.decode('utf-8', 'replace'))}
    kept = re.sub(rb'(?m)^(?:(?:mergetag )?object|tree|parent) [0-9a-f]+\n|^gpgsig(?:-sha256)? .*\n(?: .*\n)*', b'', top + b'\n') + gap + body  # 只去掉头里的；编号和签名是乱码，会碰巧撞上尾号
    return ([] if mails and mails <= rules.mails else [f'{sha[:8]} 作者邮箱不在 authors.txt 里']) + \
        [f'{sha[:8]} 提交信息里有 {kind}' for _, kind, _ in rules.hits(kept)]


def peel(sha, rules):
    """标签一层层剥到提交，每层都查；最后不是提交的不让推。"""
    found = []
    while (kind := git('cat-file', '-t', sha).decode().strip()) == 'tag':
        raw = git('cat-file', 'tag', sha)
        found += [one.replace(sha[:8], f'标签 {sha[:8]}', 1).replace('提交信息', '标签信息') for one in check_commit(sha, raw, rules)]
        sha = re.match(rb'object ([0-9a-f]+)', raw)[1].decode()
    if kind != 'commit':
        raise Refuse('要推的不是提交（标签直接指着文件或目录），查不了')
    return sha, found


def check(url, lines, local):
    rules = Rules(local)
    if not shutil.which('gitleaks'):
        raise Refuse('没装 gitleaks，查不了密钥（brew install gitleaks）')
    remote = {line.split('\t')[0] for line in git('ls-remote', '--heads', '--tags', url).decode().splitlines()}
    tips = sorted(tip for tip in remote if has('cat-file', '-e', tip + '^{commit}'))  # 远端已有的早就公开了，不用再查
    exclude, found, todo = ['--not', *tips] if tips else [], [], []
    for line in lines:
        _, sha, ref, old = line.rsplit(' ', 3)
        if sha == NONE:  # 删分支
            continue
        commit, more = peel(sha, rules)
        found += more + [f'分支或标签名 {rules.hide(ref)} {kind}' for _, kind, _ in rules.hits(ref.encode())]
        if old not in (NONE, sha) and not has('merge-base', '--is-ancestor', old, commit):
            raise Refuse(f'{rules.hide(ref)} 不是接在公开版后面的，会盖掉公开历史；先取回远端最新的再来')
        todo.append(commit)
    if not todo:
        return found, 0
    files, names, count = {}, set(), 0
    for line in git('rev-list', '--objects', *todo, *exclude).decode('utf-8', 'surrogateescape').splitlines():
        sha, _, path = line.partition(' ')
        files.setdefault(sha, path)
    everything = contents(list(files))
    blobs = []
    for sha, (kind, data) in everything.items():
        if kind == 'commit':
            count += 1
            found += check_commit(sha, data, rules)
            changed = git('diff-tree', '-r', '-m', '--root', '--no-commit-id', '--name-only', '--no-renames', '--diff-filter=d', '-z', sha)
            names |= {(sha[:8], name) for name in changed.decode('utf-8', 'surrogateescape').split('\0') if name}
        elif kind == 'blob':
            blobs.append((sha, files[sha], data))
    for sha, name in sorted(names):
        shown = rules.hide(name)
        found += [f'{sha} {shown} 自用目录'] if rules.paths.search(name) else []
        found += [f'{sha} {shown} 证书或密钥文件'] if KEYFILE.search(name) else []
        found += [f'{sha} 文件名 {shown} {kind}' for _, kind, _ in rules.hits(name.encode('utf-8', 'surrogateescape'))]
    for sha, path, data in blobs:
        hits = rules.hits(data)
        if hits:
            public = {hit[2] for old in in_tips(tips, path) for hit in rules.hits(old)}
            found += [f'{where(sha, todo, exclude)} {rules.hide(path)}:{number} {kind}' for number, kind, value in hits if value not in public]
    found += check_secrets([(rules.hide(path) or sha[:8], path, data) for sha, path, data in blobs], tips) if blobs else []
    unseen = sorted({rules.hide(path) for _, path, data in blobs if b'\0' in data[:8000]})
    if unseen:
        print(f'提示：{len(unseen)} 个图片、压缩包之类的文件，画的字和压缩的内容查不出来，推之前自己看过：', *map(show, unseen[:10]), sep='\n  ', file=sys.stderr)
    return list(dict.fromkeys(found)), count


def check_tree(rev, local):
    """-> (自用文件, 带真实信息的位置)：把主线清到能公开还差多少。"""
    rules, own, real, shas = Rules(local), [], [], {}
    for line in git('ls-tree', '-r', '-z', rev).decode('utf-8', 'surrogateescape').split('\0'):
        if line:
            (_, kind, sha), name = line.split('\t', 1)[0].split(), line.split('\t', 1)[1]
            if rules.paths.search(name):
                own.append(name)
            elif kind == 'blob':
                shas.setdefault(sha, []).append(name)
    for sha, (_, data) in contents(list(shas)).items():
        for name in shas[sha]:
            real += [f'文件名 {rules.hide(name)} {kind}' for _, kind, _ in rules.hits(name.encode('utf-8', 'surrogateescape'))]
            real += [f'{rules.hide(name)}:{number} {kind}' for number, kind, _ in rules.hits(data)]
    return own, sorted(set(real))


def show(text):
    """文件名可能不是 UTF-8，直接打印或记日志会崩。"""
    return text.encode('utf-8', 'backslashreplace').decode()


def main(args):
    local = Path(os.environ.get('TOWER_GUARD_LOCAL') or guard.main_repo()/'.local')
    if args[:1] == ['tree'] and len(args) < 3:
        try:
            own, real = check_tree((args[1:] or ['HEAD'])[0], local)
        except Refuse as why:
            print(why, file=sys.stderr)
            return 1
        print(f'自用文件 {len(own)} 个', *map(show, own), f'带真实信息 {len(real)} 处', *real, sep='\n')
        return int(bool(own or real))
    if len(args) != 2:
        print(__doc__)
        return 2
    lines = [line for line in sys.stdin.read().splitlines() if line.strip()]
    if is_private(args[1], guard._lines(local/'opensource/private_remotes.txt')):
        return 0
    try:
        found, count = check(args[1], lines, local)
    except Refuse as why:
        found, count = [str(why)], 0
    except Exception as error:  # 任何意外都不放行；只说类型，免得把内容带出来
        found, count = [f'检查没跑完（{type(error).__name__}），当没过处理'], 0
    found = [show(one) for one in found]
    if not found:
        print(f'推送检查：{count} 个提交，没发现真实信息', file=sys.stderr)
        return 0
    if local.is_dir():
        guard.note(local, found, {})
    print('推送被拦：推上去就收不回来了。', *found[:30], sep='\n  ', file=sys.stderr)
    if len(found) > 30:
        print(f'  ……共 {len(found)} 处', file=sys.stderr)
    print('要把带真实信息的那个提交改掉，光在后面补一个改正的提交没用；不要用 --no-verify 跳过。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
