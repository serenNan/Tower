"""生成封存安装副本专用启动脚本，禁止回落开发 checkout。"""


def source(expected_root):
    return f'''# Generated sealed remote-test launcher
import hashlib
import importlib
import json
import pathlib
import sys
sys.dont_write_bytecode = True
root = pathlib.Path(__file__).resolve().parent
if root != pathlib.Path({str(expected_root)!r}).resolve():
    raise SystemExit('独立安装路径不符，拒绝开发副本')
index = root / 'inventory.json'
if not index.is_file():
    raise SystemExit('缺封存清单')
inventory = json.loads(index.read_text())
paths = list(root.rglob('*'))
if any(path.is_symlink() for path in paths):
    raise SystemExit('稳定副本不可含链接')
if {{p.relative_to(root).as_posix() for p in paths if p.is_file()}} != set(inventory) | {{'inventory.json'}}:
    raise SystemExit('稳定副本文件清单缺失或不符')
for name, digest in inventory.items():
    path = root / name
    if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise SystemExit('独立工具副本缺失或哈希不符: ' + name)
sys.path.insert(0, str(root))
for name in ('tower_app', 'tower_app.remote_test', 'tower_app.remote_test.mcp'):
    module = importlib.import_module(name)
    if not pathlib.Path(module.__file__).resolve().is_relative_to(root):
        raise SystemExit('禁止从开发 checkout 回落导入: ' + name)
from tower_app.remote_test.mcp import main
raise SystemExit(main())
'''
