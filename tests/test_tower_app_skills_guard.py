"""依赖方向守卫：tower_app 不得 import 或按路径载入 skills/central-hub/scripts 下的模块，清单内的过渡例外除外。

白名单 = openspec `restructure-scripts-by-feature` design「过渡期反向引用清单」的 31 个目标模块
         + `task_close_protocol` 按路径 importlib 载入的 2 个入口脚本。
清单外多一条就失败；某个目标搬进 features 后从白名单删掉即可（不必也不许留着）。
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/central-hub/scripts"
IMPORTED = {  # design 过渡期清单的目标（搬走后同步删）
    "agent_message_bridge", "board_status", "tg_bark",
}
PATH_LOADED = {"close_line_adapter", "close_line"}  # task_close_protocol 的 importlib 白名单
LOAD_CALLS = {"spec_from_file_location", "run_path", "SourceFileLoader", "load_source"}


def stems():
    return {p.stem for p in SCRIPTS.glob("*.py")}


def violations(source, names):
    """-> [(行号, 说明)]：import 了 scripts 下的模块，或按路径载入时字符串里点名了它。"""
    found = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        mods = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            mods = [node.module]
        for mod in mods:
            top = mod.split(".")[0]
            if top in names and top not in IMPORTED:
                found.append((node.lineno, f"import {mod}"))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in LOAD_CALLS:
            hit = {Path(c.value).stem if c.value.endswith(".py") else c.value
                   for c in ast.walk(tree) if isinstance(c, ast.Constant) and isinstance(c.value, str)} & names
            bad = hit - PATH_LOADED - IMPORTED
            if bad:
                found.append((node.lineno, f"按路径载入 {sorted(bad)}"))
    return found


class TowerAppSkillsGuard(unittest.TestCase):
    def test_tower_app_only_reaches_whitelisted_script_modules(self):
        names = stems()
        bad = []
        for path in sorted((ROOT / "tower_app").rglob("*.py")):
            if {"vendor", "__pycache__"} & set(path.parts):
                continue
            for line, what in violations(path.read_text(encoding="utf-8"), names):
                bad.append(f"{path.relative_to(ROOT)}:{line} {what}")
        self.assertEqual(bad, [], "tower_app 不许依赖 skills 下的模块（白名单外）")

    def test_whitelist_entries_are_real_script_modules(self):
        self.assertEqual((IMPORTED | PATH_LOADED) - stems(), set())  # 目标搬走后要同步删白名单

    def test_detector_flags_new_import_and_path_load(self):
        names = stems()
        self.assertEqual(violations("import board_status\n", names), [])  # 白名单内
        self.assertEqual(violations("import park_receipt_cli\n", names), [(1, "import park_receipt_cli")])
        self.assertEqual(violations("from oc import x\n", names), [(1, "import oc")])
        src = "import importlib.util\nimportlib.util.spec_from_file_location('m', 'skills/central-hub/scripts/oc.py')\n"
        self.assertEqual(violations(src, names), [(2, "按路径载入 ['oc']")])
        self.assertEqual(violations("for n in ('close_line_adapter','close_line'):\n    importlib.util.spec_from_file_location(n, p)\n", names), [])

    def test_web_modules_are_imported_by_package_path(self):
        """网页代码都在 tower_app 里了：别的分支合回来还写平铺的 `import mirror_x`，这里先拦下。"""
        names, bad = stems(), []
        web = {p.stem for p in (ROOT / "tower_app/features/web").rglob("*.py")} - {"__init__"}
        self.assertEqual(names & web, set(), "搬走的文件又出现在旧脚本目录（多半是合并冲突解错了）")
        for base in ("tower_app", "tower_plugins", "skills", "tests", "bin", "tools"):
            for path in (ROOT / base).rglob("*.py"):
                if {"vendor", "__pycache__"} & set(path.parts):
                    continue
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                        [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
                    bad += [f"{path.relative_to(ROOT)}:{node.lineno} {m}" for m in mods
                            if m.startswith(("mirror_", "stage_bar")) and m not in names]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
