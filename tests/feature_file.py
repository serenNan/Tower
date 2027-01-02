"""测试共用：每条用例一份临时的 features.json。"""
import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tower_app.features.web.core.mirror_features as features
import tower_plugins
from tower_app.features.web.core import session_meta

PLUGINS = Path(__file__).resolve().parents[1] / "tower_plugins"
MINE = tower_plugins.folders()[0]   # 自己装的那些（.local/plugins）


def has(name):
    """插件在不在，自带的和自己装的都算；自用的那几个公开版没有，用到它们的测试整组跳过。"""
    return any((folder / name / "plugin.json").is_file() for folder in (PLUGINS, MINE))


def plugin(name, module):
    """没装为 None；装了代码坏了照常抛错。"""
    return importlib.import_module(f"tower_plugins.{name}.{module}") if has(name) else None


def needs(*names):
    """用到这些自带插件的用例：少一个就跳过。"""
    gone = [name for name in names if not has(name)]
    return unittest.skipIf(gone, "没装 " + "、".join(gone))


ENTRY = {"c": "company", "task": "task_center", "ledger": "hub", "": "hub"}   # 入口名和文件夹名不一样的


def here(keys):
    """按完整版写的一串入口，去掉没装的；给空格隔开的字串就还字串。"""
    if isinstance(keys, str):
        return " ".join(here(keys.split()))
    core = {"s"}
    return tuple(k for k in keys if k in core or has(ENTRY.get(k, k)))


class FeatureFile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.tmp / "features.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_FEATURES_FILE": str(self.file),
                                                       "TOWER_ISSUES_DIR": str(self.tmp / "issues"),
                                                       "TOWER_SESSION_META_FILE": str(self.tmp / "session-meta.json")}))
        features.reset()
        session_meta.reset()
        self.addCleanup(features.reset)
        self.addCleanup(session_meta.reset)

    def set(self, text):
        if text is None:
            self.file.unlink(missing_ok=True)
        else:
            self.file.write_text(text, encoding="utf-8")
        features.reset()
