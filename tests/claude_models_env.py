"""测试共用：把 Claude 的配置和价目缓存指到临时目录，不读本机真实文件。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RATE = {"inputTokens": 4, "outputTokens": 20, "promptCacheReadTokens": 0.2, "promptCacheWriteTokens": 5}
NOW = ("claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5-2", "claude-haiku-5-5")


def use(case, models=NOW, env=None, model=None, costs=None):
    """case.addCleanup 自动还原；返回临时目录。models 是价目缓存里有的模型。"""
    t = tempfile.TemporaryDirectory()
    case.addCleanup(t.cleanup)
    write(t.name, models, env, model, costs)
    p = mock.patch.dict(os.environ, {"TOWER_CLAUDE_DIR": t.name, "TOWER_MODEL_CATALOG": str(Path(t.name) / "catalog.json")})
    p.start()
    case.addCleanup(p.stop)
    os.environ.pop("TOWER_CLAUDE_JSON", None)
    return Path(t.name)


def write(d, models=NOW, env=None, model=None, costs=None):
    d = Path(d)
    (d / ".claude.json").write_text(json.dumps({"additionalModelCostsCache": costs or {m: RATE for m in models}}))
    (d / "settings.json").write_text(json.dumps({"env": env or {}, **({"model": model} if model else {})}))


OLD = ("claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5")


def module(models=OLD):
    """给老测试文件用：setUpModule = cenv.module()，整个文件都用固定的一组模型。"""
    def setup():
        class Case:
            addCleanup = staticmethod(unittest.addModuleCleanup)
        use(Case, models)
    return setup
