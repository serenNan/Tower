"""claude_models.py — Claude 模型的名称、菜单、窗口代数和单价，全部现取，不维护版本表。

版本来源两处，每个家族取最高版本：
1) ~/.claude/settings.json 的 env.ANTHROPIC_DEFAULT_<家族>_MODEL、env.ANTHROPIC_MODEL 与顶层 model；
2) ~/.claude.json 的 additionalModelCostsCache：Claude Code 自己维护的价目缓存，新模型上架后键会自动多出来。
两处都读不到就退回不带版本号的别名（opus / sonnet …），由 Claude Code 自己决定用哪一版。
路径调用时读环境变量：TOWER_CLAUDE_DIR、TOWER_CLAUDE_JSON。按文件 mtime 缓存；读坏了（正被改写）沿用上一份。"""
import json
import os
import re
from pathlib import Path

FAMILIES = ("opus", "fable", "sonnet", "haiku")  # 只定菜单顺序和兜底别名；新家族自动排在后面
MODEL_ID = re.compile(r"claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?(?:-\d{8})?(?:\[[a-z0-9]+\])?")  # 编号会拼进终端命令，后缀也只收字母数字
COSTS = "additionalModelCostsCache"
_CACHE = {}


def parse(model):
    """claude-opus-5-6[1m] -> ("opus", (5, 6))；不是这种写法返回 None。"""
    m = MODEL_ID.fullmatch(str(model or ""))
    return (m[1], (int(m[2]), int(m[3] or 0))) if m else None


def name(model):
    """claude-opus-5-6 -> Opus 5.6，claude-opus-5 -> Opus 5；认不出返回空串。"""
    got = parse(model)
    if not got:
        return ""
    family, (major, minor) = got
    return f"{family.capitalize()} {major}" + (f".{minor}" if minor else "")


def latest(model):
    """起会话用：带版本号的编号换成家族别名（claude-opus-5-5 -> opus），由 Claude Code 自己选最新版；其余原样返回。"""
    got = parse(model)
    if not got or got[0] not in FAMILIES:
        return model
    return got[0] + "".join(re.findall(r"\[[a-z0-9]+\]$", model))


def _settings_path():
    return Path(os.environ.get("TOWER_CLAUDE_DIR") or os.path.expanduser("~/.claude")) / "settings.json"


def _state_path():
    if p := os.environ.get("TOWER_CLAUDE_JSON"):
        return Path(p)
    d = os.environ.get("TOWER_CLAUDE_DIR")
    return Path(d) / ".claude.json" if d else Path(os.path.expanduser("~/.claude.json"))


def _read(path, pick):
    """-> pick(文件里的 JSON 对象)；文件没了返回 {}，读坏了沿用上一份。"""
    key = str(path)
    old = _CACHE.get(key)
    try:
        st = os.stat(path)
        sig = st.st_mtime_ns, st.st_size
        if old and old[0] == sig:
            return old[1]
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        val = pick(d) if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return old[1] if old else {}
    _CACHE[key] = sig, val
    return val


def _costs():
    def pick(d):
        c = d.get(COSTS)
        return c if isinstance(c, dict) else {}
    return _read(_state_path(), pick)


def _configured():
    def pick(d):
        env = d.get("env") if isinstance(d.get("env"), dict) else {}
        vals = [v for k, v in env.items() if k == "ANTHROPIC_MODEL" or re.fullmatch(r"ANTHROPIC_DEFAULT_[A-Z]+_MODEL", k)]
        return {str(v): True for v in [*vals, d.get("model")] if v}
    return _read(_settings_path(), pick)


def menu():
    """-> 菜单候选 ({"id": 家族, "label": 底栏显示名, "arg": 发给 /model 的完整编号}, …)，每个家族只留最高版本。"""
    best = {}
    for model in [*_configured(), *_costs()]:  # 配置在前：同版本时保留用户自己的写法（可能带 [1m]）
        got = parse(model)
        if got and (got[0] not in best or got[1] > best[got[0]][0]):
            best[got[0]] = got[1], model
    order = [*FAMILIES, *sorted(set(best) - set(FAMILIES))]
    return tuple({"id": f, "label": name(best[f][1]), "arg": best[f][1]} if f in best
                 else {"id": f, "label": f.capitalize(), "arg": f} for f in order)


def _rates(d):
    """缓存里的一档价 -> (输入, 输出, 重读缓存, 写缓存 5 分钟)；缺一项就不算。"""
    vals = [d.get(k) for k in ("inputTokens", "outputTokens", "promptCacheReadTokens", "promptCacheWriteTokens")]
    return tuple(vals) if all(type(v) in (int, float) for v in vals) else None


def price(model):
    """-> (常规价, 长上下文阈值或 None, 长上下文价或 None)，美元 / 百万 token；缓存里没有这个模型返回 None。"""
    costs = _costs()
    d = costs.get(re.sub(r"\[[^\]]*\]$", "", str(model or "")))
    base = _rates(d) if isinstance(d, dict) else None
    if not base:
        return None
    long_d = d.get("longPrompt")
    above = long_d.get("abovePromptTokens") if isinstance(long_d, dict) else None
    long_p = _rates(long_d) if type(above) in (int, float) else None
    return (base, above, long_p) if long_p else (base, None, None)
