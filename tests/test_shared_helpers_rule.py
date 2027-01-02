"""拦住各写各的：整份保存用 safe_save.write，额度采集循环用 background.every。"""
import ast
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAKES_TEMP = re.compile(r"mkstemp|NamedTemporaryFile|\.(tmp|new|part)\b|\b(tmp|temp|draft|temporary)\b")
# 装到别处单独跑、引用不到主程序的，或安全要求更严、有自己一套测试的
APART = ("tower_plugins/remote_test/remote_test/", "tower_app/features/coordination/machine_tests/", "tools/",
         "tower_plugins/share/guard/", "tower_app/features/web/share/guard/", "ios/", "tests/")
ALLOWED = {
    "tower_app/features/web/core/safe_save.py:write": "公共件本身",
    "tower_plugins/hub/closeout/close_line_identity.py:move_personal": "替换前一刻还要再核对别人有没有改过",
    "tower_app/features/sessions/launch/mirror_open_apps.py:_png": "图是外部程序写出来的，不是我们手里的内容",
    "tower_plugins/voice/talk/mac/vision.py:_ensure_bin": "程序是编译器写出来的，不是我们手里的内容",
    "tower_plugins/live_progress/todo_nudge.py:save": "每次用工具都会跑的钩子，不为存一次多加载东西",
}


def own_saves(source):
    """自己写临时文件再换名的函数名。单纯改名（日志轮转、隔离坏文件）不算。"""
    found = []
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        swaps = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and (
            n.func.attr in ("replace", "rename") and (ast.unparse(n.func.value) == "os" or len(n.args) == 1))]
        if swaps and MAKES_TEMP.search(ast.unparse(fn)):
            found.append(fn.name)
    return found


def own_loops(source):
    """自己写的常驻循环：while True 里头睡觉、又没有出口。等到了就走的轮询有 return / break / raise，不算。"""
    def leaves(n, inner=False):  # 里层循环的 break 只出里层，不算出口
        if isinstance(n, (ast.Return, ast.Raise)) or isinstance(n, ast.Break) and not inner:
            return True
        inner = inner or isinstance(n, (ast.For, ast.While))
        return not isinstance(n, (ast.FunctionDef, ast.Lambda)) and any(leaves(x, inner) for x in ast.iter_child_nodes(n))

    def endless(n):
        return (isinstance(n, ast.While) and ast.unparse(n.test) in ("True", "1") and "sleep(" in ast.unparse(n)
                and not any(leaves(x) for x in n.body))
    return [fn.name for fn in ast.walk(ast.parse(source)) if isinstance(fn, ast.FunctionDef) and any(endless(n) for n in ast.walk(fn))]


class SharedHelpersRule(unittest.TestCase):
    def sources(self):
        names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
        for name in names:
            if name and not name.startswith(APART) and (ROOT / name).is_file():
                yield name, (ROOT / name).read_text(encoding="utf-8")

    def test_whole_file_saves_go_through_safe_save(self):
        seen = {f"{name}:{fn}" for name, source in self.sources() if "replace(" in source or "rename(" in source for fn in own_saves(source)}
        self.assertEqual(sorted(seen - set(ALLOWED)), [], "整份保存请用 safe_save.write；确有理由自己写的，加进 ALLOWED 并写明原因")
        self.assertEqual(sorted(set(ALLOWED) - seen), [], "豁免名单里有已经不用的，删掉")

    def test_quota_collectors_use_the_shared_loop(self):
        bad = [f"{name}:{fn}" for name, source in self.sources() if name.startswith("tower_plugins/quota/") for fn in own_loops(source)]
        self.assertEqual(bad, [], "定时采集请用 background.every，出错才不会悄悄停掉")

    def test_real_old_code_would_be_caught(self):
        self.assertEqual(own_saves('def _save(cur):\n    tmp = p.with_suffix(".tmp")\n    tmp.write_text(json.dumps(cur))\n    os.replace(tmp, p)\n'), ["_save"])
        self.assertEqual(own_saves('def _save(self):\n    temp = path.with_suffix(".tmp")\n    temp.write_text(x)\n    temp.replace(path)\n'), ["_save"])
        self.assertEqual(own_saves('def _w(d):\n    fd, name = tempfile.mkstemp(dir=d)\n    os.replace(name, p)\n'), ["_w"])
        self.assertEqual(own_saves('def rotate(p):\n    os.replace(p, p.with_suffix(".log.1"))\n'), [])
        self.assertEqual(own_saves('def fix(tmp):\n    return tmp.replace("a", "b")\n'), [])
        self.assertEqual(own_saves('def hear(d):\n    draft = d / "heard"\n    draft.write_text(x)\n    draft.rename(d / ".heard")\n'), ["hear"])
        self.assertEqual(own_loops("def _loop():\n    while True:\n        refresh()\n        time.sleep(EVERY)\n"), ["_loop"])
        self.assertEqual(own_loops("def _loop():\n    while True:\n        refresh()\n        time.sleep(60)\n"), ["_loop"])
        self.assertEqual(own_loops("def _loop():\n    while True:\n        for x in rows:\n            break\n        time.sleep(EVERY)\n"), ["_loop"])
        self.assertEqual(own_loops("def wait():\n    while True:\n        if done():\n            return\n        time.sleep(1)\n"), [])


if __name__ == "__main__":
    unittest.main()
