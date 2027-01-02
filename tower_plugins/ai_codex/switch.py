"""mirror_model_codex.py — 网页切 Codex 终端会话的模型 / 思考档位：mirror_model_switch 的 Codex 适配。

实测（codex-cli 0.167.1）：`/model <slug>` 切模型，`/model --reasoning=<档>` 只切档位（不带 slug 保持当前模型），都是一步到位、
不弹选择器、只管本会话（~/.codex/config.toml 逐字节不变，不需要还原）；屏幕上多一行 `• Model changed to <slug> <档> for this session only`，
在跑时也能切（0.174.0 实测），下一句起用；出错是 `■ Model 'x' is unavailable…` / `■ Reasoning level 'x' is unavailable for …`；底栏 `GPT-6.1-Sol medium · …` 同步变（极少数档位底栏版式会变形，
所以读回以屏幕上新增的确认行为准）。换模型后档位会回到该模型的默认档。输入框是 `›` 开头的一行，没写字时是灰色（dim）的占位字。
模型候选由 mirror_model_catalog 问 Codex 自己要；MODELS 只在从没采到过时兜底（不可用时 Codex 会报错、页面原样显示）。"""
import json
import re

from tower_plugins.ai_codex import bar

WHO = "Codex"
LIVE_DELAYED = True
LIST_COMMAND = ("codex", "debug", "models")
_WORD = re.compile(r"[a-z]{2,12}")
_SLUG = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")

MODELS = (
    {"id": "gpt-6.1-sol", "label": "GPT-6.1-Sol", "arg": "gpt-6.1-sol"},
    {"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra", "arg": "gpt-6.1-terra"},
    {"id": "gpt-6-astra", "label": "GPT-6-Astra", "arg": "gpt-6-astra"},
    {"id": "gpt-6-sol", "label": "GPT-6-Sol", "arg": "gpt-6-sol"},
    {"id": "gpt-6-luna", "label": "GPT-6-Luna", "arg": "gpt-6-luna"},
)
EFFORTS = ("low", "medium", "high", "xhigh", "max")
CHANGED = re.compile(r"^• Model changed to (\S+) (\w+) for\b", re.M)  # 顶格带圆点才是终端自己说的：任务打出来的同样的字前面有「└」或缩进
ERROR = re.compile(r"^\s*■ (.+?)\s*$", re.M)
OURS = re.compile(r"model|reasoning", re.I)  # 在跑时 ■ 行也可能是任务自己的报错，提到模型 / 档位的才是切换的回执
NOT_NOW = "' is disabled"  # 不许在跑时切的版本这么回
RULE = re.compile(r"\s*─{6,}\s*")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DIM = re.compile(r"\x1b\[2m.*?(?=\x1b\[(?:0|22)?m|$)")
# Codex 的 composer 下方只有固定的提示/状态行（实测几种版本都出现）：这些行绝不能算草稿正文
FOOTER_HINT = re.compile(r"^\s*(?:← for agents|tab to queue message|esc to interrupt|esc again to edit previous message"
                         r"|Browsing transcript|Press (?:up|↑) to edit queued messages)\b")
WEEKLY = re.compile(r"·\s*weekly \d{1,3}% left\s*$")
CONTEXT_BAR = re.compile(r"^(?:gpt-|o\d|codex-)[\w.-]*(?: [\w-]+)?(?: · [^·]*)* · Context(?: \d{1,3}% used)?$", re.I)
PERSISTS = False


def parse_list(text):
    """保持 Codex 自己给的顺序；隐藏的不收；efforts 是这个模型自己支持的思考档位。"""
    out = []
    for m in json.loads(text)["models"]:
        slug = str(m.get("slug") or "")
        if m.get("visibility") == "list" and _SLUG.fullmatch(slug):
            words = [r.get("effort") for r in m.get("supported_reasoning_levels") or [] if isinstance(r, dict)]
            out.append({"id": slug, "label": str(m.get("display_name") or slug), "arg": slug,
                        "efforts": [w for w in words if isinstance(w, str) and _WORD.fullmatch(w)]})
    return out


def command(kind, value, by_id):
    return f"/model {by_id[value]['arg']}" if kind == "model" else f"/model --reasoning={value}"


def _composer(lines):
    for index in range(len(lines) - 1, -1, -1):
        if ANSI.sub('', lines[index]).lstrip().startswith('›'):
            visible = ANSI.sub('', DIM.sub('', lines[index])).lstrip()
            return index, visible
    return None, ''


def disabled_composer(screen):
    index, visible = _composer((screen or '').splitlines())
    return index is not None and not visible.startswith('›')


def input_text(screen):
    """读屏（带 ANSI）-> 输入框里的字；空串=确认是空（灰色占位字不算），None=认不出输入框。
    composer 是**一整块**：从最后一个 `›` 提示符行往下收到 footer 之前（空行也留着），
    所以首行只有提示符、续行有字时读到的仍是草稿，不会被当成空框提交。"""
    lines = (screen or "").splitlines()
    idx, visible = _composer(lines)
    if idx is None or not visible.startswith('›'):
        return None
    head = visible[1:].strip()
    body = []
    for ln in _without_wrapped_footer(lines[idx + 1:]):
        plain = ANSI.sub("", ln)
        if _footer(plain) or RULE.fullmatch(plain):
            break  # 底栏 / 快捷键行 / 输入框下边那条横线（终端没报底色时用横线框住）不算草稿
        body.append(ANSI.sub("", DIM.sub("", ln)).strip())
    return "\n".join(x for x in [head, *body] if x)


def _without_wrapped_footer(lines):
    """只拼输入框有底色的空白边界之后、快捷提示之前的无底色状态行。"""
    plain = [ANSI.sub("", line).strip() for line in lines]
    end = len(lines)
    while end and (not plain[end - 1] or FOOTER_HINT.match(plain[end - 1])
                   or bar.CONTROL.fullmatch(plain[end - 1])):
        end -= 1
    start = end
    while start and plain[start - 1] and "\x1b[48;" not in lines[start - 1]:
        start -= 1
    if start and not plain[start - 1] and "\x1b[48;" in lines[start - 1] and end > start:
        status = " ".join(plain[start:end])
        if '\x1b[38;' in lines[start] and re.match(r'^(?:gpt-|o\d|codex-)[\w.-]+(?: [\w-]+)? · ', status, re.I):
            return lines[:start]
        if CONTEXT_BAR.fullmatch(status) or bar.status([status]):
            return lines[:start]
    return lines


def _footer(plain):
    """这一行是不是 composer 下方的固定提示/状态行（不是用户打的字）。"""
    s = plain.strip()
    return bool(bar.CONTROL.fullmatch(s) or bar.status([s])
                or FOOTER_HINT.match(plain) or WEEKLY.search(s) or CONTEXT_BAR.fullmatch(s))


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


def applied(kind, value, by_id, now, before, live=False):
    """屏幕上新增了一条对应的「Model changed to …」确认行（或底栏已经是目标）。"""
    new = fresh(CHANGED.findall(before), CHANGED.findall(now))
    if new:
        return any(slug == by_id[value]["arg"] if kind == "model" else level == value for slug, level in new)
    model, effort = footer(now)
    fm, fe = footer(before)
    if kind == "model":
        return bool(model) and model != fm and model.lower() == by_id[value]["label"].lower()
    return effort == value and fe != value


def rejected(now, before, live=False):
    new = [x for x in fresh(ERROR.findall(before), ERROR.findall(now)) if not live or OURS.search(x)]
    return new[-1][:100] if new else ""
