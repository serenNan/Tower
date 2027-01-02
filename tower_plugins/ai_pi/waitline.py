"""Pi 的排队消息：屏幕上每条一行「Steering: 首行」，长的截短成「...」，多行的只露首行；Option+↑ 整批退回输入框，队伍空着时什么都不做。"""
import re

from tower_app.features.web.chat.mirror_queue_screen import back

KEY = "alt+up"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
RULE = re.compile(r"^─{2,}.*─{8,}\s*$")
ROW = re.compile(r"^\s*(?:Steering|Follow-up): (.*?)\s*$")
HINT = re.compile(r"^\s*↳ .*to edit all queued messages")


def _read(screen):
    plain = [ANSI.sub("", ln) for ln in (screen or "").splitlines()]
    rules = [i for i, ln in enumerate(plain) if RULE.match(ln)]
    return plain, (rules[-2], rules[-1]) if len(rules) > 1 else None


def box(screen):
    plain, edges = _read(screen)
    if not edges:
        return None
    return "\n".join(ln.strip() for ln in plain[edges[0] + 1:edges[1]] if ln.strip())


def waiting(screen, path):
    plain, edges = _read(screen)
    if not edges:
        return None
    hint = next((i for i in range(edges[0] - 1, -1, -1) if HINT.match(plain[i])), None)
    if hint is None:
        return []
    out = []
    for line in reversed(plain[:hint]):
        m = ROW.match(line)
        if not m:
            break
        out.append((m.group(1).removesuffix("...").rstrip(), True))  # 多行的只露首行、不带省略号，一律当没看全
    return out[::-1] or None


def mark(screen, path, items):
    return None


def given(screen, path, items, at):
    if waiting(screen, path) != []:
        return None, False
    got = back(box(screen) or "", [text for _, text in items])
    return got, got is not None
