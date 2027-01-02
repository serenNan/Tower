"""网页切 Antigravity CLI（agy）终端会话的模型 / 思考档位：mirror_model_switch 的 agy 适配。

实测（agy 终端）：`/model <模型 id>`、`/effort <档>` 都是一步到位、不弹选择器；屏幕新增
`  ⎿  Model set to Gemini 3.8 Flash (Medium)` / `  ⎿  Effort set to high`（在跑时也一样），底栏
`<左半：? for shortcuts 或 esc to cancel> · <模型> · <档>` 立刻跟着变。
agy 跟 Claude 一样，把切换结果写进全局 ~/.gemini/antigravity-cli/settings.json 的 model 键（用户以后新会话的默认），
所以网页切之前 snapshot、切完 finally restore：只把 model 这一个键还原，别的键一个字不碰。
输入框是两条 ─── 横线之间以 `>` 开头的一行，空闲时带灰色（dim）占位字（如 Auto mode 提示）。
模型候选由 mirror_model_catalog 问 agy 自己要；MODELS 只在从没采到过时兜底（不可用时 agy 会报错、页面原样显示）。"""
import json
import os
import re
from pathlib import Path

from tower_app.features.web.core import safe_save
from tower_app.features.web.chat.mirror_model_catalog import SLUG
from tower_app.features.web.core.step_rows import split_model
from tower_plugins.ai_agy import bar

MODELS = (
    {"id": "gemini-4-neon", "label": "Gemini 4 Neon", "arg": "gemini-4-neon-medium"},
    {"id": "gemini-4-argon", "label": "Gemini 4 Argon", "arg": "gemini-4-argon-medium"},
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen", "arg": "gemini-4-hydrogen-medium"},
    {"id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash", "arg": "gemini-3.8-flash-medium"},
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5", "arg": "claude-opus-5-5-medium"},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "arg": "claude-sonnet-5-5-medium"},
    {"id": "gpt-oss-120b", "label": "GPT-OSS 120B", "arg": "gpt-oss-120b-medium"},
)
LIST_COMMAND = ("agy", "models")
LEVEL = re.compile(r"\s*\([^()]*\)\s*$")
WHO = "agy"
EFFORTS = ("low", "medium", "high", "xhigh")
KEYS = ("model",)  # agy 只把模型写进全局默认（档位并在这个键里）
RULE = re.compile(r"^\s*─{6,}\s*$")
PROMPT = re.compile(r"^\s*>\s?(.*)$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TOKEN = re.compile(r"\x1b\[([0-9;?]*)m")
MODEL_SET = re.compile(r"Model set to ([^\\\r\n]+)")
EFFORT_SET = re.compile(r"Effort set to (\w+)")
ERR = re.compile(r"^\s*(?:⎿\s*)?(?:✗|✖|⨯|×|!)\s*(.+?)\s*$")
BAD = re.compile(r"error|invalid|unknown|unavailable|not available|not found|not supported|failed|could not|can'?t|cannot|unsupported", re.I)
PAREN = re.compile(r"\s*\(.*?\)\s*$")
ECHO = re.compile(r">\s*/(?:model|effort)\b")


def parse_list(text):
    """同一模型的几个档位并成一项（levels），默认发 medium（没有就用列出的第一个）；不分档位的调度类模型 levels 为空。"""
    seen = {}
    for line in text.splitlines():
        slug, tab, label = line.strip().partition("\t")
        base, level = split_model(slug)
        if not tab or not SLUG.fullmatch(slug):
            continue
        name = (LEVEL.sub("", label) if level else label).strip() or base
        item = seen.setdefault(base, {"id": base, "label": name, "arg": slug, "levels": []})
        if level:
            item["levels"].append(level)
        if level == "medium":
            item["arg"] = slug
    return list(seen.values())


def _squash(s):
    return re.sub(r"[^0-9a-z]", "", str(s or "").lower())


def command(kind, value, by_id):
    return f"/model {by_id[value]['arg']}" if kind == "model" else f"/effort {value}"


def _plain(raw):
    """一行原始读屏 -> 用户真打的字：去掉 ANSI，也去掉灰色占位字（dim 2，或 90 / 38;5;8 亮灰）。

    herdr --ansi 读屏会把原始 \x1b[90m 重写成 \x1b[38;5;8m，且常与 0 等组合成 \x1b[0;38;5;8m；
    这里按顺序解析 SGR 参数跟踪 dim 与 gray 两种状态，只有都不是时才保留文本。
    """
    out, dim, gray, pos = [], False, False, 0
    for m in TOKEN.finditer(raw):
        if not dim and not gray:
            out.append(raw[pos:m.start()])
        params = m.group(1)
        codes = [int(c) if c.isdigit() else 0 for c in params.split(";")] if params else [0]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                dim = gray = False
            elif c == 2:
                dim = True
            elif c == 22:
                dim = False
            elif c == 90:
                gray = True
            elif c == 38 and i + 1 < len(codes):
                n = codes[i + 1]
                if n == 5 and i + 2 < len(codes):
                    gray = codes[i + 2] == 8
                    i += 2
                elif n == 2 and i + 4 < len(codes):
                    gray = False
                    i += 4
                else:
                    gray = False
            elif 30 <= c <= 37 or c == 39 or 91 <= c <= 97:
                gray = False
            i += 1
        pos = m.end()
    if not dim and not gray:
        out.append(raw[pos:])
    return ANSI.sub("", "".join(out))


def input_text(screen):
    """读屏（带 ANSI）-> 输入框里的字；空串=确认是空（灰色占位字不算），None=认不出输入框。"""
    lines = (screen or "").splitlines()
    plain = [ANSI.sub("", ln) for ln in lines]
    rules = [i for i, ln in enumerate(plain) if RULE.match(ln)]
    if len(rules) < 2:
        return None
    start, end = rules[-2], rules[-1]
    prompts = [i for i in range(start + 1, end) if PROMPT.match(plain[i])]
    if not prompts:
        return None
    i = prompts[-1]
    text = _plain(lines[i])  # 灰色占位字整行都是 dim，去完就是空
    m = PROMPT.match(text)  # 提示符 `>` 本身可能是 dim 的：去 dim 后不再有 `>`，只剩用户打的字
    tail = [_plain(ln).strip() for ln in lines[i + 1:end]]
    return "\n".join(x for x in [(m.group(1) if m else text).strip(), *tail] if x)


def busy(screen):
    """agy 会话正在跑：最后一条横线后的底栏含 esc to cancel 或排队提示，且不是选择确认界面。"""
    lines = [ANSI.sub("", ln) for ln in (screen or "").splitlines()]
    if any(re.search(r"Enter to select\b.*Esc to cancel", ln, re.I) for ln in lines):
        return False
    rules = [i for i, ln in enumerate(lines) if RULE.match(ln)]
    if not rules:
        return False
    tail = "\n".join(lines[rules[-1] + 1:]).lower()
    return "esc to cancel" in tail or "press up to edit queued messages" in tail


def footer(screen):
    """底栏 -> (模型名, 档位)；读不出 (None, None)。"""
    st = bar.status((screen or "").splitlines())
    return (st["model"], st["effort"]) if st else (None, None)


def fresh(old, seen):
    """seen 里相对 old 新增的条目：屏幕滚动时 old 头部会掉出去，找「old 的后缀 = seen 的前缀」的最长重叠，剩下的才是新的。"""
    for m in range(min(len(old), len(seen)), -1, -1):
        if old[len(old) - m:] == seen[:m]:
            return seen[m:]
    return seen


def _log_lines(screen):
    """屏幕上方那段输出区（确认行 / 报错行都在这里）：掐掉底部输入框和底栏，免得草稿里的字被当成报错。"""
    lines = (screen or "").splitlines()
    plain = [ANSI.sub("", ln) for ln in lines]
    rules = [i for i, ln in enumerate(plain) if RULE.match(ln)]
    cut = rules[-2] if len(rules) >= 2 else max(0, len(lines) - 1)
    return [ln.strip() for ln in plain[:cut] if ln.strip()]


def _new_lines(before, now):
    return fresh(_log_lines(before), _log_lines(now))


def _same(text, model):
    """确认行 / 底栏里的模型名是不是这个候选：去掉尾部 (Medium) 后忽略空格连字符差异，也认模型 id 本身。"""
    base = PAREN.sub("", str(text or "")).strip().lower()
    if not base:
        return False
    return _squash(base) in (_squash(model["label"]), _squash(PAREN.sub("", model["arg"])))


def applied(kind, value, by_id, now, before, live=False):
    """屏幕上新增了对应的「Model set to …」/「Effort set to …」确认行（或底栏已经切到目标）；在跑时只认命令回显下面那一行。"""
    now, before = ANSI.sub("", now or ""), ANSI.sub("", before or "")  # 确认行可能整段带颜色
    old, seen = ("\n".join(_replies(x)) for x in (before, now)) if live else (before, now)
    if kind == "model":
        if any(_same(x, by_id[value]) for x in fresh(MODEL_SET.findall(old), MODEL_SET.findall(seen))):
            return True
    else:
        new = fresh(EFFORT_SET.findall(old), EFFORT_SET.findall(seen))
        if new and new[-1].lower() == value:
            return True
    model, effort = footer(now)
    fm, fe = footer(before)
    if kind == "model":
        return bool(model) and model != fm and _same(model, by_id[value])
    return effort == value and fe != value


def _replies(screen):
    """命令回显（`> /model`、`> /effort`）下面紧跟着的那一行。"""
    lines = _log_lines(screen)
    return [b for a, b in zip(lines, lines[1:]) if ECHO.match(a)]


def rejected(now, before, live=False):
    """终端报了错：屏幕新增的报错行（不是「… set to …」那种成功确认）。
    在跑时屏幕上随时有任务自己的报错，只认紧跟在命令回显下面的那一行。"""
    if live:
        new = [x for x in fresh(_replies(before), _replies(now)) if BAD.search(x)]
        return new[-1][:100] if new else ""
    for line in _new_lines(before, now):
        if "set to" in line.lower():
            continue
        hit = BAD.search(line) or ERR.match(line)
        if hit:
            return line[:100]
    return ""


def path():
    return Path(os.environ.get("TOWER_AGY_HOME") or os.path.expanduser("~/.gemini/antigravity-cli")) / "settings.json"


def _load(p):
    """-> dict；文件不存在 None；读不了或不是 JSON 对象抛 OSError/ValueError。"""
    try:
        text = Path(p).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    d = json.loads(text)
    if not isinstance(d, dict):
        raise ValueError("settings.json 不是 JSON 对象")
    return d


def snapshot():
    """切前快照 -> {"exists", "keys": {键: 原值}}；读不了返回 None（调用方别切）。"""
    try:
        d = _load(path())
    except (OSError, ValueError):
        return None
    return {"exists": d is not None, "keys": {k: d[k] for k in KEYS if d and k in d}}


def _write(p, d):
    real = os.path.realpath(p)  # 文件刚被删掉就报错，不凭空建一份
    safe_save.write(real, json.dumps(d, indent=2, ensure_ascii=False) + "\n", mode=os.stat(real).st_mode & 0o7777, sync=True)


def restore(snap):
    """-> (ok, 原因)；只还原 model 这一个键（原来是哪个值就写回哪个值，原来没有就删掉），没变化不写文件。"""
    if not isinstance(snap, dict):
        return False, "没有可还原的快照"
    p = path()
    try:
        cur = _load(p)
        if cur is None:
            return True, ""
        old = snap.get("keys") or {}
        new = dict(cur)
        if "model" in old:
            if new.get("model") != old["model"]:
                new["model"] = old["model"]
        else:
            new.pop("model", None)
        if new == cur:
            return True, ""
        _write(p, new)
    except (OSError, ValueError) as e:
        return False, f"{type(e).__name__}: {e}"
    return True, ""
