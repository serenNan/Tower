#!/usr/bin/env python3
"""只读合并分档：SMALL退出0，BIG退出2，出错输出BIG并退出1；不测试、不合并。"""
import argparse
import fnmatch
import json
import os
from pathlib import Path
import subprocess
import sys

DEPENDENCIES = ('requirements*.txt', 'pyproject.toml', 'package.json', '*lock*',
                'Pipfile*', 'go.mod', 'Cargo.toml')
CONTRACTS = ('migration', 'schema', 'alembic', '.sql', 'openapi', 'proto')
# --light-ok 下的轻量路径：原生壳与文档，不算源文件也不要求同名测试。
LIGHT_PREFIXES = ('ios/towermirror/', 'docs/', 'openspec/')
LIGHT_NAMES = ('README', 'AGENTS.md')
SOURCE_MAX = 8
LIGHT_MAX = 15


class GateError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise GateError(message)


def git(repo, *args):
    try:
        return subprocess.run(['git', '--no-optional-locks', '-C', str(repo), *args],
                              check=True, capture_output=True, timeout=30).stdout
    except subprocess.CalledProcessError as ex:
        raise GateError('git失败：' + ex.stderr.decode('utf-8', 'replace').strip()) from ex
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise GateError(f'git失败：{ex}') from ex


def load_config(repo):
    try:
        config = json.loads((repo / '.merge-gate.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as ex:
        raise GateError(f'配置读取失败：{ex}') from ex
    if (not isinstance(config, dict) or not isinstance(config.get('core', []), list)
            or any(not isinstance(p, str) or not p for p in config.get('core', []))
            or not isinstance(config.get('big_always', False), bool)):
        raise GateError('配置无效：core须为非空字符串列表，big_always须为布尔值')
    return config


def changes(repo, base, branch):
    # 先解析成提交，避免引用名被当成diff参数；三点比较仍使用共同祖先。
    refs = [git(repo, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()
            for ref in (base, branch)]
    raw = git(repo, 'diff', '--name-status', '-z', '--no-ext-diff', '--no-textconv',
              refs[0] + '...' + refs[1], '--')
    if not raw:
        return []
    parts, result = raw.split(b'\0'), []
    if parts.pop() != b'':
        raise GateError('git diff输出不完整')
    tokens = iter(parts)
    for token in tokens:
        status = token.decode('ascii')
        size = 2 if status.startswith(('R', 'C')) else 1
        if not status or status[0] not in 'ACDMRTUXB':
            raise GateError('git diff状态无效')
        try:
            names = [os.fsdecode(next(tokens)) for _ in range(size)]
        except StopIteration as ex:
            raise GateError('git diff路径不完整') from ex
        result.append((status, names))
    return result


def is_test(path):
    name = Path(path).name
    return 'tests' in Path(path).parts or name.startswith('test_') or fnmatch.fnmatchcase(name, '*_test.*')


def is_light(path):
    name = Path(path).name
    return not path.lower().endswith('.py') and (
        path.lower().endswith('.md') or name in LIGHT_NAMES
        or path.lower().startswith(LIGHT_PREFIXES))


def is_source(path, light_ok=False):
    # 与非测试文件计数口径一致，其他类型按源文件保守处理。
    if is_test(path) or path.lower().endswith('.md'):
        return False
    return not (light_ok and is_light(path))


def listed(paths):
    return '、'.join(json.dumps(p, ensure_ascii=False) for p in sorted(paths))


def is_plans_link(tree, repo):
    """方案文档放在主仓库私有目录，工作树根上的 openspec 只是指过去的链接，删了不丢东西。"""
    link = Path(tree)/'openspec'
    return link.is_symlink() and link.resolve() == (Path(repo)/'.local/private/openspec').resolve()


def classify(entries, config, light_ok=False):
    paths = {p for _, names in entries for p in names}
    sources = [(status, names) for status, names in entries
               if any(is_source(p, light_ok) for p in names)]
    reasons = []
    if len(sources) >= SOURCE_MAX:
        reasons.append(f'非测试、非.md文件{len(sources)}个（≥{SOURCE_MAX}）')
    light = {p for p in paths if is_light(p)} if light_ok else set()
    if len(light) >= LIGHT_MAX:
        reasons.append(f'文档/原生壳文件{len(light)}个（≥{LIGHT_MAX}）')
    deps = {p for p in paths if any(fnmatch.fnmatchcase(Path(p).name, rule) for rule in DEPENDENCIES)}
    if deps:
        reasons.append('依赖文件：' + listed(deps))
    contracts = {p for p in paths if any(part in p.lower() for part in CONTRACTS)}
    if contracts:
        reasons.append('契约/数据：' + listed(contracts))
    core = {p for p in paths if any(p.startswith(prefix) for prefix in config.get('core', []))}
    if core:
        reasons.append('核心路径：' + listed(core))
    if config.get('big_always', False):
        reasons.append('仓库配置 big_always=true')
    if sources and not any(is_test(p) for p in paths):
        reasons.append('无测试改动')
    return reasons


def main(argv=None):
    parser = Parser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--branch', required=True)
    parser.add_argument('--base', default='main')
    try:
        args = parser.parse_args(argv)
        root = Path(os.fsdecode(git(args.repo, 'rev-parse', '--show-toplevel')).removesuffix('\n'))
        config = load_config(root)
        entries = changes(root, args.base, args.branch)
        reasons = classify(entries, config)
    except Exception as ex:
        print('BIG 出错：' + ' '.join(str(ex).split()))
        return 1
    print('BIG ' + '；'.join(reasons) if reasons else 'SMALL 未触发大改动条件')
    return 2 if reasons else 0


if __name__ == '__main__':
    sys.exit(main())
