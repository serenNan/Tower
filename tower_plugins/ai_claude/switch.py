"""mirror_model_claude.py — 网页切 Claude Code 终端会话的模型 / 思考档位：mirror_model_switch 的 Claude 适配（命令、切换确认框、回执）。

实测（空闲 2.1.322；在跑 2.1.325、2.1.346、2.1.358）：往输入框发 `/model <名>` 或 `/effort <档>` 再按一次 Enter，一步到位、
不弹选择器（/effort 不带参数才弹滑块）；长会话会先问一次「Switch model?」/「Change effort level?」。
/effort max 只管本会话，其余档会写全局默认，/model 总写全局默认——所以切完要还原 settings.json（见 mirror_model_settings）。
回执：空闲时会话记录里多一条 `<local-command-stdout>Set model to `Sonnet 5.5` …` / `Set effort level to low …`；在跑时不写记录，
这句话只显示在输入框上边线的正上方，任务自己的输出到不了那一行。这一轮随时会结束，所以两处都看。底栏 [模型] 两种情况都立刻变。"""
import re

import tower_app.features.sessions.claude_models as claude_models
import tower_app.features.web.chat.mirror_draft as mirror_draft
from tower_plugins.ai_claude import bar, settings as _settings

WHO = "Claude"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MODELS = ()
TRACK_RECORD = True
PLAIN_PASTE = True
LIVE_EFFORT_DELAYED = True
input_text = mirror_draft.input_text
path = _settings.path
snapshot = _settings.snapshot
restore = _settings.restore


def models():
    return claude_models.menu()


def _fresh(old, seen):
    """seen 里相对 old 新增的条目：屏幕滚动时 old 头部会掉出去，找最长重叠后取新增部分。"""
    for m in range(min(len(old), len(seen)), -1, -1):
        if old[len(old) - m:] == seen[:m]:
            return seen[m:]
    return seen

OUTPUT = re.compile(r'(?<!\\)"content":"<local-command-stdout>(.*?)</local-command-stdout>')
SET_MODEL = re.compile(r"Set model to [`']?([^`'\n<]+?)[`']?(?: and saved| \(|$)", re.M)
SET_EFFORT = re.compile(r"Set effort level to (\w+)")
# 长会话切换前会问一次「要重读全部历史，确定吗」；2.1.325 的框下面没有按键提示那行
CONFIRM = re.compile(r"(?:^|\n)❯ 1\. Yes, switch to (.+)\n2\. No, go back(?:\n[Ee]nter to confirm · [Ee]sc to cancel)?$")


def command(kind, value, by):
    return f"/model {by[value]['arg']}" if kind == "model" else f"/effort {value}"


def _squash(s):
    return re.sub(r"[^0-9a-z]", "", s.lower())


def same(name, label):
    """底栏/记录里的模型名是否就是 label：忽略空格连字符差异（GPT-6.1 Terra / GPT-6.1-Terra），允许后缀（Opus 5.5 (1M context)）；
    老版本 Claude Code 不认识新模型时显示的是原始编号（claude-opus-5-6），先翻成名字再比。"""
    name = (claude_models.name(name) or name or "").strip().lower()
    return bool(name) and (_squash(name) == _squash(label) or name.startswith(label.lower() + " "))


def footer(screen):
    """底栏里的模型名；读不出 (None, None)。"""
    st = bar.status(screen.splitlines())
    return (st["model"], st.get("effort")) if st else (None, None)


def _lines(screen):
    return [ln.strip() for ln in screen.splitlines() if ln.strip()]


def dialog(screen):
    """屏幕最末正好是一个完整的切换确认框，光标停在「Yes」上；历史里的旧框不算。"""
    return CONFIRM.search("\n".join(_lines(screen)[-3:]))


def asking(screen, kind, value, by):
    """正开着切换确认框，而且问的就是这次要切的目标。"""
    m = dialog(screen)
    if not m:
        return False
    if kind != "model":
        return m[1] == value
    return m[1].removesuffix(" (1M context)") in (by[value]["label"], by[value]["arg"])  # 整串一致才算，不做模糊比对


def _notice(screen):
    """输入框上边线正上方那一行。"""
    lines = _lines(screen)
    rules = [i for i, ln in enumerate(lines) if mirror_draft.RULE.match(ln)]
    return lines[rules[-2] - 1] if len(rules) > 1 and rules[-2] else ""


def _outputs(new):
    """会话记录新增的部分里命令自己的输出；任务读到（工具结果）、写出（assistant 的工具入参）的同样一段字不算。"""
    return [m[1].strip() for ln in new.splitlines() if "tool_result" not in ln and '"type":"assistant"' not in ln and (m := OUTPUT.search(ln))]


def applied(kind, value, by, now, before, live=False, new=""):
    """看底栏和命令自己的输出；在跑时屏幕上随时可能冒出任务打的同样的字，只认输入框正上方那一行。"""
    said = "\n".join([*_outputs(new), *([_notice(now)] if live else [])])
    if kind == "effort":
        line = f"Set effort level to {value}"
        return SET_EFFORT.findall(said)[-1:] == [value] or not live and now.count(line) > before.count(line)
    label, shown = by[value]["label"], footer(now)[0]
    if live and shown:
        return same(shown, label)
    fresh = [] if live else _fresh(SET_MODEL.findall(before), SET_MODEL.findall(now))  # 刚开的会话还没有记录文件，靠屏幕新增的确认行
    return same(shown, label) or any(same(m, label) for m in [*SET_MODEL.findall(said), *fresh[-1:]])


def rejected(now, before="", live=False, new=""):
    """命令的输出不是「Set …」，就是终端报的错。"""
    text = new if (new or before or live) else now
    return next((out[:100] for out in _outputs(text) if not out.startswith("Set ")), "")
