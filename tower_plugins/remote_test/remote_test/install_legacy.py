"""只读本工具仓库三个已知项目配置，列旧入口和同名遮蔽风险。"""
import json
import tomllib
from pathlib import Path

ALIAS = 'tower-remote-test-v2'


def inspect(project):
    project = Path(project)
    layouts = [('.codex/config.toml', 'mcp_servers'), ('.mcp.json', 'mcpServers'),
               ('opencode.json', 'mcp')]
    found = []
    for relative, key in layouts:
        path = project / relative
        if not path.is_file():
            continue
        raw = path.read_text()
        data = tomllib.loads(raw) if relative.endswith('.toml') else json.loads(raw)
        entries = data.get(key, {})
        if 'remote-test' in entries:
            found.append({'path': str(path), 'server': 'remote-test', 'state': 'legacy_pending_retirement',
                          'action': '本次保留，不批量修改项目；新版只调用独立alias ' + ALIAS})
        if ALIAS in entries:
            raise ValueError(f'项目配置已存在新版同名入口，须先审批精确迁移避免遮蔽: {path}')
    return found
