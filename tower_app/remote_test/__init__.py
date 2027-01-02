"""旧路径转接：tower_app.remote_test -> tower_plugins.remote_test.remote_test。
保持外部 CLI / MCP / 安装清单兼容；插件文件夹不在时退回空包，不拖累核心。"""
from pathlib import Path

_REAL = Path(__file__).resolve().parents[2] / "tower_plugins" / "remote_test" / "remote_test"
if (_REAL / "__init__.py").is_file():
    __path__ = [str(_REAL)]
else:
    __path__ = [str(Path(__file__).parent)]  # 留着 __main__，命令行能说清楚没装
