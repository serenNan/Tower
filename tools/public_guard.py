#!/usr/bin/env python3
"""提交前拦真实信息：仓库随时可能公开，这次新增的内容、新文件名和提交说明里不得有客户名、账号、手机号、密钥。

用法：public_guard.py install          装进本仓库的 git 钩子（所有 worktree 共用），推送那道在 push_guard.py
      public_guard.py staged           查暂存区（pre-commit 调）
      public_guard.py message <文件>   查提交说明（commit-msg 调）
      public_guard.py link             把不公开的方案文档接进当前工作树（post-checkout、post-merge 调），没有就什么都不做
真实名单只在本机 .local/：opensource/replacements.txt（清理历史用的替换表）、companies/ 的目录名；
opensource/ignore.txt 一行一个，写碰巧撞上名单的普通词或整句说法。没有名单时只查通用格式。命中只报位置和类别，不打印值。
"""
import collections
import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

GENERIC = {
    '手机号': re.compile(r'(?:(?<![\d.*])|(?<=\+86)|(?<=\b86))1[3-9]\d(?!0000|00138000)\d{8}(?!\d|\.\d)'),
    'QQ 邮箱': re.compile(r'\b[1-9]\d{5,10}@qq\.com'),
    '私钥': re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    '机器人令牌': re.compile(r'\b\d{8,10}:AA[\w-]{32,}'),
    'GitHub 令牌': re.compile(r'\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_\w{40,}'),
    'API 密钥': re.compile(r'\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}|\bAKIA[0-9A-Z]{16}\b'),
}
# 钩子 -> (程序, 参数, 程序不在时放不放行)。推送收不回来，没法查就不放
HOOKS = {'pre-commit': ('public_guard.py', 'staged', True), 'commit-msg': ('public_guard.py', 'message "$1"', True),
         'post-checkout': ('public_guard.py', 'link', True), 'post-merge': ('public_guard.py', 'link', True),
         'pre-push': ('push_guard.py', '"$1" "$2"', False)}
MARK = '# tower public_guard'


def git(*args):
    return subprocess.run(['git', '-c', 'core.quotePath=false', *args], capture_output=True, check=True).stdout.decode('utf-8', 'replace')


def main_repo():
    return Path(git('rev-parse', '--path-format=absolute', '--git-common-dir').strip()).parent


def _lines(path):
    try:
        return [line for line in path.read_text(encoding='utf-8').splitlines() if line.strip() and not line.startswith('#')]
    except FileNotFoundError:
        return []


def _word(word, ignore):
    """名字恰好夹在 ignore.txt 某个更长的普通说法里时不算。"""
    around = [phrase.partition(word) for phrase in sorted(ignore) if word in phrase]
    return ''.join(f'(?!(?<={re.escape(before)}){re.escape(word+after)})' for before, _, after in around) + re.escape(word)


def names(local, strict=False):
    """-> (真实名字, 正则, 忽略的说法)。strict：推送前用，四位尾号也查，名单有一行看不懂就报错，不悄悄跳过。"""
    words, regexes = set(), []
    for line in _lines(local/'opensource/replacements.txt'):
        kind, _, value = line.split('==>')[0].partition(':')
        if kind not in ('literal', 'regex') or not value.strip():
            if strict:
                raise ValueError('replacements.txt 里有看不懂的行')
        elif kind == 'literal':
            words.add(value)
        elif strict or not re.fullmatch(r'\(\?<!\[0-9A-Za-z\]\)\d{4}\(\?!\[0-9A-Za-z\]\)', value):  # 单独四位尾号太容易撞上普通数字，公开时再清
            regexes.append(value)
    ignore = set(_lines(local/'opensource/ignore.txt'))
    words -= ignore
    if (local/'companies').is_dir():
        for entry in os.listdir(local/'companies'):
            name = re.sub(r'\.(md|html|json)$', '', entry)
            if not name.startswith(('.', '_')):
                words |= {part for part in {name, *re.split(r'[-_ ·()（）]', name)} if len(part.encode()) >= 6 and part not in ignore}
    return words, regexes, ignore


def patterns(local, strict=False):
    """-> {类别: 正则}。名单类合成一条，几百个词也只扫一遍。"""
    words, regexes, ignore = names(local, strict)
    found = dict(GENERIC)
    if words:
        found['名单里的真实名字或账号'] = re.compile('|'.join(_word(word, ignore) for word in sorted(words, key=len, reverse=True)))
    for number, value in enumerate(regexes, 1):
        try:
            rule = re.compile(value)
        except re.error:
            rule = None
        if rule is not None and not rule.search(''):
            found[f'名单里的地址或标识 {number}'] = rule
        elif strict:
            raise ValueError(f'replacements.txt 第 {number} 条正则写坏了')
        else:  # 名单里一条写坏了，不能让所有会话都提交不了
            print(f'提示：真实名单里第 {number} 条正则写坏了，这条没查', file=sys.stderr)
    return found


def scan_diff(diff, rules):
    """只报这次多出来的：改一行原本就带着的不算，同一文件里挪位置也不算。-> ['文件:行号 类别']"""
    added, removed, path, number, inside = [], collections.Counter(), '', 0, False
    for line in diff.split('\n'):  # 不用 splitlines：正文里的 \r 等会被当成换行，后半截漏查
        if line.startswith('diff --git '):
            path, inside = '', False
        elif not inside and line.startswith('+++ '):
            path = line[4:].rstrip('\t').removeprefix('b/')
        elif line.startswith('@@ '):
            number, inside = int(re.search(r'\+(\d+)', line)[1]), True
        elif inside and line[:1] in ('+', '-'):
            hits = [(kind, hit.group()) for kind, rule in rules.items() for hit in rule.finditer(line[1:])]
            if line[0] == '-':
                removed.update((path, value) for _, value in hits)
            else:
                added += [(path, number, kind, value) for kind, value in hits]
                number += 1
    found = []
    for path, number, kind, value in added:
        if removed[path, value]:
            removed[path, value] -= 1
        else:
            found.append(f'{hide(path, rules)}:{number} {kind}')
    return list(dict.fromkeys(found))


def hide(text, rules):
    for rule in rules.values():
        text = rule.sub('〇〇', text)
    return text


def scan_names(names, rules):
    return [f'文件名 {hide(name, rules)} {kind}' for name in names for kind, rule in rules.items() if rule.search(name)]


def scan_message(text, rules):
    text = re.split(r'(?m)^# -+ >8 -+$', text)[0]
    return [f'提交说明第 {number} 行 {kind}' for number, line in enumerate(text.splitlines(), 1) if not line.startswith('#')
            for kind, rule in rules.items() if rule.search(line)]


def note(local, found, rules):
    """拦下的记一笔（只有位置和类别），超过 200KB 只留后一半。"""
    path = local/'public-guard.log'
    old = path.read_text(encoding='utf-8') if path.exists() else ''
    if len(old) > 200_000:
        old = old[-100_000:].partition('\n')[2]
    now, where = datetime.datetime.now().isoformat(timespec='seconds'), hide(os.getcwd(), rules)
    path.write_text(old + ''.join(f'{now} {where} 拦下 {item}\n' for item in found), encoding='utf-8')


def install():
    folder = Path(git('rev-parse', '--path-format=absolute', '--git-path', 'hooks').strip())
    folder.mkdir(parents=True, exist_ok=True)
    taken = [name for name in HOOKS if (folder/name).exists() and MARK not in (folder/name).read_text(encoding='utf-8', errors='replace')]
    links = [name for name in taken if HOOKS[name][1] == 'link']  # 只是图方便的，别人占了就不装，不耽误检查
    if len(taken) > len(links):
        print(f'没装：{folder} 里已有别的 {"、".join(taken)}，先看看怎么合到一起')
        return 1
    for name, (script, call, skip) in HOOKS.items():
        if name in links:
            continue
        path, missing = folder/name, 'exit 0' if skip else '{ echo "推送被拦：检查程序不在了，没法查真实信息" >&2; exit 1; }'
        path.write_text(f'#!/bin/sh\n{MARK}\nS={str(main_repo()/"tools"/script)!r}\n[ -f "$S" ] || {missing}\nexec python3 "$S" {call}\n', encoding='utf-8')
        path.chmod(0o755)
    print(f'已装 {"、".join(name for name in HOOKS if name not in links)}：{folder}')
    if links:
        print(f'{"、".join(links)} 已有别的，没动；新工作树里要用方案文档时手动跑 public_guard.py link')
    return link()


def link():
    """方案文档在主仓库 .local/private/openspec；各工作树里放个指过去的链接，openspec 命令照常用。分支里还带着旧方案的不动。"""
    plans, here = main_repo()/'.local/private/openspec', Path(git('rev-parse', '--show-toplevel').strip())/'openspec'
    if plans.is_dir() and here.is_dir() and not here.is_symlink() and not git('ls-files', '--', str(here)):
        print(f'提示：方案文档已移到 {plans}，这里还有个没提交的 {here}，有草稿就挪过去，再删掉它，跑 public_guard.py link 接上', file=sys.stderr)
    elif plans.is_dir() and not os.path.lexists(here):
        try:
            here.symlink_to(plans)
        except OSError as why:  # 接不上不能让切分支、合并也算失败
            print(f'提示：方案文档没接上（{why.strerror}），要用时手动建链接：{here} -> {plans}', file=sys.stderr)
    return 0


def main(args):
    if args == ['install']:
        return install()
    if args == ['link']:
        return link()
    if args != ['staged'] and (len(args) != 2 or args[0] != 'message'):
        print(__doc__)
        return 2
    local = main_repo()/'.local'
    rules = patterns(local)
    if not (local/'opensource/replacements.txt').exists():
        print('提示：本机没有真实名单，只查了手机号、密钥这些通用格式', file=sys.stderr)
    if args[0] == 'message':
        found = scan_message(Path(args[1]).read_text(encoding='utf-8', errors='replace'), rules)
    else:
        diff = git('diff', '--cached', '-U0', '-M', '--no-color', '--no-ext-diff', '--src-prefix=a/', '--dst-prefix=b/')
        names = git('diff', '--cached', '-M', '--name-only', '--diff-filter=AR', '-z').split('\0')
        found = scan_names(names, rules) + scan_diff(diff, rules)
    if not found:
        return 0
    if local.is_dir():
        note(local, found, rules)
    print('提交被拦：仓库随时可能公开，这些地方像是真实信息，换成编的再提交：', *found[:30], sep='\n  ', file=sys.stderr)
    if len(found) > 30:
        print(f'  ……共 {len(found)} 处', file=sys.stderr)
    print('确认是普通词，就把它加进主仓库 .local/opensource/ignore.txt；不要用 --no-verify 跳过。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
