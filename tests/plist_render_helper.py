"""测试用：把仓库里带占位符的 plist 模板渲染成假 HOME/REPO 的字典（不依赖真实用户目录）。"""
import importlib.util
import plistlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE_HOME = "/home/fake"
FAKE_REPO = "/home/fake/Projects/Tower"
_spec = importlib.util.spec_from_file_location("render_plist", ROOT / "skills/central-hub/scripts/render_plist.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def load_rendered(path):
    text = Path(path).read_text(encoding="utf-8")
    return plistlib.loads(_mod.render(text, FAKE_HOME, FAKE_REPO).encode("utf-8"))
