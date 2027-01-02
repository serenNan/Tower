"""手机和桌面通知开关；Host、Origin、CSRF 在 mirror_server 统一验证。"""
import json, re

import tower_plugins.notify.bark_switch as switch
import tower_plugins.notify.mirror_bark_store as store

PANE = re.compile(r"w[0-9A-Za-z]{1,8}:p[0-9A-Za-z]{1,8}\Z")


def get(channel="bark"):
    """手机回开了的 panes，桌面回关了的 muted：键名不同，没刷新的旧页面会报错而不是把开关显示反。
    手机在「设置 → 通知」里被整个关掉时多回一个 off，各会话自己的开关照样回。"""
    if channel == "desktop":
        return json.dumps({"muted": store.muted()})
    return json.dumps({"panes": store.enabled(), **({} if switch.allowed("chat") else {"off": True})})


def post(data, channel="bark"):
    if not isinstance(data, dict) or set(data) != {"pane", "on"} or not isinstance(data["on"], bool) \
            or not isinstance(data["pane"], str) or not PANE.fullmatch(data["pane"]):
        return 400, "bad request"
    store.set_pane(data["pane"], data["on"], channel)
    return 200, get(channel)
