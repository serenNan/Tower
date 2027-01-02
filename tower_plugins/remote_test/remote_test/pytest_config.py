"""仅选择有效且完整封存的pytest配置；歧义必须在批准profile中消除。"""
import configparser
import tomllib
from pathlib import Path

from .manifest_paths import CONFIGS, ManifestError, approved, name, regular

UNSUPPORTED = ('.pytest.ini', 'pytest.toml', '.pytest.toml')
SUPPORT = '当前profile/控制器版本仅支持pytest.ini、pyproject[tool.pytest.ini_options]、tox.ini[pytest]、setup.cfg[tool:pytest]'


def _error(message):
    return ManifestError(message, 'unsupported_environment')


def _effective(root, relative):
    path = regular(root, relative)
    try:
        text = path.read_text(encoding='utf-8')
        if path.name == 'pyproject.toml':
            document = tomllib.loads(text)
            tool = document.get('tool', {})
            pytest = tool.get('pytest', {}) if isinstance(tool, dict) else {}
            if (isinstance(tool, dict) and 'pytest' in tool
                    and (not isinstance(pytest, dict) or set(pytest) != {'ini_options'})):
                raise _error('不支持pyproject原生[tool.pytest]配置；' + SUPPORT)
            options = pytest.get('ini_options') if isinstance(pytest, dict) else None
            if options is not None and not isinstance(options, dict):
                raise ValueError('tool.pytest.ini_options 必须是表')
            return options is not None
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(text)
        section = 'tool:pytest' if path.name == 'setup.cfg' else 'pytest'
        return path.name == 'pytest.ini' or parser.has_section(section)
    except (OSError, ValueError, configparser.Error) as exc:
        raise _error(f'pytest配置格式无效，不猜测替代配置: {relative}: {exc}') from exc


def select(root, profile=None, *, files=None):
    """返回仓库内相对配置路径或None；files为已封存config_set，绝不搜索仓库外。"""
    root, profile = Path(root).resolve(), profile or {}
    for filename in UNSUPPORTED:
        if (root / filename).exists() or (root / filename).is_symlink():
            raise _error(f'不支持已发现的pytest配置{filename}；' + SUPPORT)
    explicit = profile.get('pytest_config')
    if explicit is not None:
        if not isinstance(explicit, str) or not explicit:
            raise _error('profile.pytest_config 必须是非空相对配置路径')
        relative = str(name(explicit))
        if Path(relative).name not in CONFIGS or not (root / relative).exists():
            raise _error('profile.pytest_config 不存在或不是批准的pytest配置名')
        candidates = [relative] if _effective(root, relative) else []
        if not candidates:
            raise _error('profile.pytest_config 没有有效pytest配置段')
    else:
        candidates = [relative for relative in sorted(CONFIGS)
                      if (root / relative).exists() and _effective(root, relative)]
        if len(candidates) > 1:
            raise _error('多个有效pytest配置；须在批准profile.pytest_config中显式指定')
    if not candidates:
        return None
    selected = candidates[0]
    if files is not None and selected not in files:
        raise _error(f'实际生效配置缺少于已批准manifest: {selected}')
    if 'allowlists' in profile:
        approved(selected, 'config', profile['allowlists'])
    return selected
