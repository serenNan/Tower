"""三宿主配置审批计划；只读现配置，绝不安装。"""
import difflib
import hashlib
import json
import subprocess
import re
import sys
from pathlib import Path

HOSTS = {'claude': '.claude.json', 'codex': '.codex/config.toml',
         'opencode': '.config/opencode/opencode.json'}
ALIAS = 'tower-remote-test-v2'
SKILLS = {'claude': '.claude', 'codex': '.codex', 'opencode': '.config/opencode'}


def probe_python(python):
    python = Path(python).resolve()
    if not python.is_absolute() or not python.is_file():
        raise ValueError('解释器不存在')
    code = ('import json,sys;from mcp.server.fastmcp import FastMCP;'
            'from importlib.metadata import version;'
            'print(json.dumps({"python":sys.executable,"mcp":version("mcp")}))')
    result = subprocess.run([str(python), '-I', '-P', '-c', code], capture_output=True, text=True, timeout=5)
    if result.returncode:
        raise ValueError('解释器未证明支持 MCP: ' + result.stderr[-1000:])
    return json.loads(result.stdout)


def _config(host, before, command):
    if host == 'codex':
        from .install_toml import update
        return update(before, command)
    parsed = json.loads(before) if before else {}
    if not isinstance(parsed, dict):
        raise ValueError('宿主配置能力不支持：顶层必须是对象')
    key = 'mcpServers' if host == 'claude' else 'mcp'
    if key in parsed and not isinstance(parsed[key], dict):
        raise ValueError('宿主配置能力不支持：MCP配置必须是对象')
    parsed.setdefault(key, {})[ALIAS] = (
        {'command': command[0], 'args': command[1:]} if host == 'claude'
        else {'type': 'local', 'command': command, 'enabled': True})
    return json.dumps(parsed, ensure_ascii=False, indent=2) + '\n'


def _entry(host, path, after):
    if path.is_symlink():
        raise ValueError('不覆盖链接配置')
    before = path.read_bytes() if path.exists() else b''
    return {'host': host, 'path': str(path), 'backup': str(path) + '.remote-test.bak',
            'before_exists': path.exists(), 'before_sha256': hashlib.sha256(before).hexdigest(),
            'after_sha256': hashlib.sha256(after.encode()).hexdigest(), 'after': after,
            'diff': ''.join(difflib.unified_diff(before.decode().splitlines(True), after.splitlines(True),
                                               fromfile=str(path), tofile=str(path))),
            'reload': '重载 MCP 或新会话后实际验收；配置存在不代表已加载'}


def plan(home=None, version='2.0.0', python=None):
    home = Path(home or Path.home()).resolve()
    python = Path(python or sys.executable).resolve()
    support = probe_python(python)
    if not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', version):
        raise ValueError('非法工具版本')
    install = home / 'Library/Application Support/remote-test/versions' / version
    command = ['/bin/bash', str(install / 'launch.sh')]
    files = []
    for host, relative in HOSTS.items():
        path = home / relative
        before = path.read_text() if path.exists() else ''
        files.append(_entry(host, path, _config(host, before, command)))
    repo = next((p for p in Path(__file__).resolve().parents if (p / 'skills/remote-test/SKILL.md').is_file()), Path(__file__).resolve().parents[3])
    skill = repo / 'skills/remote-test/SKILL.md'
    for host, parent in SKILLS.items():
        files.append(_entry(host, home / parent / 'skills/remote-test/SKILL.md', skill.read_text()))
    from .install_legacy import inspect
    legacy = inspect(repo)
    return {'dry_run': True, 'python': str(python), 'server_alias': ALIAS, 'legacy_project_servers': legacy, 'tool_version': version, 'tool_copy': str(install),
            'python_support': support, 'files': files,
            'copy_scope': ['tower_app/__init__.py', 'tower_app/mcp_stdio.py', 'tower_app/remote_test/*.py', 'skills/remote-test/SKILL.md'],
            'rollback': 'CAS核当前内容仍为本次安装后哈希，才恢复封存原内容；并发变更拒绝回退',
            'coverage': '候选格式须三宿主实际重载验收，不承诺全局 hook 拦截'}
