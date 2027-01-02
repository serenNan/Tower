"""工作总管会话名与旧名兼容；按名字优先级选择，不依赖会话返回顺序。"""

NAMES = ("工作总管", "总管")


def matches(name):
    return name.strip() in NAMES


def find(panes, key="name"):
    panes = list(panes)
    return next((p for name in NAMES for p in panes if (p.get(key) or "").strip() == name), None)
