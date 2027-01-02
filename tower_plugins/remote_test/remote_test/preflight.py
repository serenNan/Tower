"""只读批准静态声明及完整历史；绝不 import/collect 目标。"""
import fnmatch
import time

from . import client, registry

HEAVY_DEPENDENCIES = {'bcrypt', 'playwright', 'soffice', 'x2t', 'libreoffice'}


def choose(project, test, history=None):
    for rule in project.get('heavy_rules', []):
        patterns = rule.get('nodeids', []) + ([rule['pattern']] if 'pattern' in rule else [])
        if not any(fnmatch.fnmatchcase(test, pattern) for pattern in patterns):
            continue
        if rule.get('platform') == 'darwin' or rule.get('classification') == 'unsupported':
            return {'classification': 'unsupported', 'evidence': [rule.get('reason', '平台不兼容')]}
        dependencies = set(rule.get('dependencies', [])) | set(rule.get('tools', []))
        if dependencies & HEAVY_DEPENDENCIES or rule.get('markers'):
            return {'classification': 'heavy', 'evidence': [rule.get('reason', '批准的重依赖/marker声明')]}
        return {'classification': rule.get('classification', 'heavy'),
                'evidence': [rule.get('reason', str(patterns))]}
    for sample in history or []:
        if (sample.get('project_id') == project['project_id']
                and sample.get('profile_revision') == project['profile_revision']
                and sample.get('test') == test and sample.get('code') == 'passed'
                and sample.get('verified_complete') is True and sample.get('elapsed_s', 0) > 120):
            return {'classification': 'heavy', 'evidence': ['完整远端终态耗时超过120秒']}
    return {'classification': 'unknown', 'evidence': ['没有已批准静态规则或完整历史'],
            'next': '可显式保守 remote；light 规则须用户批准注册，不先在 Mac 试跑。'}


def history():
    import json
    from .local_state import state_root
    samples = []
    for path in sorted(state_root().glob('*.json'), key=lambda p: p.name, reverse=True)[:1000]:
        try:
            if time.time() - int(path.stem[:13]) / 1000 <= 7 * 86400:
                samples.append(json.loads(path.read_text()))
        except (ValueError, OSError):
            continue
    return samples


def inspect(repo, test, samples=None):
    try:
        project = registry.resolve(repo)
        result = {'ok': True, 'repo': repo, 'test': test,
                  **choose(project, test, history() if samples is None else samples),
                  **client.local_identity(),
                  'integration': '只用新版alias；旧会话须重载/新建并核status版本及controller_file'}
        if result['classification'] == 'heavy':
            try:
                result['remote_status'], result['remote'] = client.ready()
            except Exception as error:
                result['remote'] = {'code': getattr(error, 'code', 'offline'), 'reason': str(error), 'ran': False}
        return result
    except ValueError as error:
        return {'ok': False, 'code': getattr(error, 'code', 'invalid_request'),
                'classification': 'unknown', 'reason': str(error),
                'next': '先重载/新建会话确认 tower-remote-test-v2，再提交项目注册审批；旧remote-test不是新版入口。'}
