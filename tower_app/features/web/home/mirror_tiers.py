"""会话分档：待你指示 / 在跑 / 等别人 / 空闲。左栏、讲解页目录共用；档位数字见 mirror_priority。"""
TIERS = (("you", "待你指示", (0, 1)), ("run", "在跑", (3,)), ("oth", "等别人", (2,)), ("idle", "空闲", (4,)))


def qtier(it):
    """常驻会话在 mirror_priority 里只分等你/静默，这里补上在跑和等别人。"""
    if not it["resident"] or it["tier"] in (0, 1) or it.get("line"):
        return it["tier"]
    return 3 if it["state"] == "working" else 2 if it["asks"] else 4


def key(it):
    return next(k for k, _, ts in TIERS if it["tier"] in ts)


def kind(it):
    """分档图标名。"""
    return "block" if it["state"] == "blocked" else ["q1", "you", "other", "run", "quiet"][it["tier"]]
