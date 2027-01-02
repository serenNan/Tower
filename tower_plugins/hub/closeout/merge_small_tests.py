"""merge_small 的相关测试选择、命令及结果统计。"""
from pathlib import Path
import os
import re
import subprocess
import sys

import tower_plugins.hub.closeout.merge_gate as gate


def selected(repo, entries, light_ok=False):
    paths = {p for _, names in entries for p in names}
    files = {p for p in paths if 'tests' in Path(p).parts and p.endswith('.py') and (repo / p).is_file()}
    stems = {Path(p).stem for p in paths if gate.is_source(p, light_ok)}
    for test in (repo / 'tests').rglob('test_*.py'):
        if any(test.name.startswith('test_' + stem) for stem in stems):
            files.add(test.relative_to(repo).as_posix())
    return sorted(files)


def pytest_style(path):
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return False
    return bool(re.search(r'(?m)^\s*(?:import|from)\s+pytest\b', text)
                or (re.search(r'(?m)^def test_', text) and 'unittest' not in text))


def python_of(repo):
    """项目自带 .venv 就用它：依赖和 pytest 都装在那里，系统里没有。"""
    own = repo / '.venv/bin/python'
    return str(own) if os.access(own, os.X_OK) else sys.executable


def installed(python, repo, *names):
    ask = f'import importlib.util as u; print(*[n for n in {names!r} if u.find_spec(n)])'
    return set(subprocess.run([python, '-c', ask], cwd=repo, capture_output=True, text=True, timeout=60).stdout.split())


def command(repo, files):
    pytest = (repo / 'pytest.ini').exists() or (repo / '.pytest.ini').exists()
    for name, section in (('pyproject.toml', '[tool.pytest.ini_options]'),
                          ('setup.cfg', '[tool:pytest]'), ('tox.ini', '[pytest]')):
        path = repo / name
        if path.is_file() and section in path.read_text(encoding='utf-8'):
            pytest = True
    pytest = pytest or any(pytest_style(repo / f) for f in files)
    python = python_of(repo)
    if not pytest:
        return [python, '-m', 'unittest', *files]
    has = installed(python, repo, 'pytest', 'xdist')
    if 'pytest' not in has:
        raise RuntimeError(f'测试要用 pytest，但 {python} 里没装；请先在项目的 .venv 里装好')
    return [python, '-m', 'pytest', *(['-n', '2'] if 'xdist' in has else []), '-q', *files]


def results(text, pytest=False):
    text = re.sub(r'\x1b\[[0-9;]*m', '', text)
    if pytest:
        passed = re.findall(r'\b(\d+) passed\b', text)
        count = int(passed[-1]) if passed else 0
        failed = re.findall(r'(?m)^(?:FAILED|ERROR)\s+(\S+)', text)
        ran = bool(passed or re.search(r'\b\d+ (?:failed|skipped|error)', text))
    else:
        total = re.findall(r'Ran (\d+) tests?', text)
        skips = re.findall(r'(?:skipped|expected failures)=(\d+)', text)
        failed = re.findall(r'(?m)^(?:FAIL|ERROR):\s*(.+)$', text)
        count = max(0, int(total[-1]) - sum(map(int, skips))) if total else 0
        ran = bool(total and int(total[-1]))
    return count, failed, ran


def run(repo, entries, light_ok=False):
    files = selected(repo, entries, light_ok)
    if not files:
        if any(gate.is_source(p, light_ok) for _, names in entries for p in names):
            raise RuntimeError('源文件有改动，但没有找到可运行的相关测试')
        return 0
    cmd = command(repo, files)
    try:
        p = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=600,
                           env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1',
                                'PATH': os.path.dirname(cmd[0]) + os.pathsep + os.environ.get('PATH', os.defpath)})
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise RuntimeError(f'测试命令失败：{ex}') from ex
    count, failures, ran = results(p.stdout + '\n' + p.stderr, 'pytest' in cmd)
    source_changed = any(gate.is_source(p, light_ok) for _, names in entries for p in names)
    if p.returncode or failures or not ran or (source_changed and count == 0):
        raise RuntimeError('；'.join(failures or [f'{name}（命令退出{p.returncode}，未通过验证）' for name in files]))
    return count
