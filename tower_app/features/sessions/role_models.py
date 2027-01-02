"""role_models.py — 额度页「派活分工」下拉的模型候选，全部现取，不手写版本。

Claude 取 claude_models（Claude Code 自己维护的价目缓存）；Codex / agy 取 mirror_model_catalog（看板后台每 6 小时问一次它们的命令行）；
pi 取它自己的 ~/.pi/agent/models.json（TOWER_PI_MODELS 可改）。取不到返回空，由调用方用内置清单兜底。"""
import json
import os
import re

from tower_app.features.sessions import claude_models
from tower_app.features.web.chat import mirror_model_catalog

PI_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@/+-]{0,149}")  # 会拼进终端命令，只收这种字符


def claude():
    """每个家族一项，显示最新版本号；值用别名（opus / fable …），起线时由 Claude Code 选最新版。认不出别名的新家族用完整编号。"""
    return [[m["id"] if m["id"] in claude_models.FAMILIES else m["arg"], m["label"]] for m in claude_models.menu()]


def codex():
    return [(m["arg"], m["label"]) for m in mirror_model_catalog.models("codex", ())]


def codex_efforts():
    """-> {模型编号: [档位]}：每个模型支持的档位不一样（有的没有 ultra）。"""
    return mirror_model_catalog.efforts("codex")


def agy():
    """-> ((家族, 显示名, 档位元组, 默认档位), …)"""
    return mirror_model_catalog.levels("agy")


def pi():
    """-> [["provider/模型编号", 显示名], …]"""
    try:
        with open(os.environ.get("TOWER_PI_MODELS") or os.path.expanduser("~/.pi/agent/models.json"), encoding="utf-8") as f:
            providers = json.load(f)["providers"].items()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    out = []
    for name, conf in providers:
        items = conf.get("models") if isinstance(conf, dict) else None
        for m in items if isinstance(items, list) else []:
            mid = m.get("id") if isinstance(m, dict) else None
            if isinstance(mid, str) and PI_MODEL.fullmatch(value := f"{name}/{mid}"):
                out.append([value, m["name"] if isinstance(m.get("name"), str) and m["name"] else mid])
    return out
