"""内置浏览器插件给核心提供的口子（对应 plugin.json 的 provides）。"""
from tower_app.features.web.core import mirror_ui_morebtn
from tower_plugins.browser import agent, mirror_ui_browser


def chat_css():
    return mirror_ui_browser.CSS + mirror_ui_morebtn.tuck(".browserbtn", "globe")


def chat_js():
    return mirror_ui_browser.JS


def add_tools(server, service):
    return agent.add_tools(server, service)


def cli_parser(commands):
    return agent.add_parser(commands)


def cli_run(service, args):
    return agent.run(service, args)


def keys_group():
    """「导航」里的开关键，和浏览器面板里自己用的一组（由 Mac 原生面板执行，组名跟核心约定好）。"""
    tabs = [{"id": f"tab{n}", "label": "最后一个标签" if n == 9 else f"切到标签 {n}", "keys": f"M+{n}"} for n in range(1, 10)]
    one = lambda id_, label, keys: {"id": id_, "label": label, "keys": keys}  # noqa: E731
    return [
        {"group": "导航", "rank": 90, "items": [{**one("browser", "开关浏览器", "MS+b"), "app": True}]},
        {"group": "内置浏览器", "rank": 90, "items": [
            one("newTab", "新建标签", "M+t"), one("closeTab", "关闭标签", "M+w"), one("nextTab", "下一个标签", "C+Tab"),
            one("previousTab", "上一个标签", "CS+Tab"), *tabs,
            one("address", "聚焦地址栏", "M+l"), one("webFind", "网页查找", "M+f"), one("details", "更多操作", "MS+d"),
            one("webUp", "网页放大", "M+= MS+="), one("webDown", "网页缩小", "M+-"), one("webReset", "网页原始大小", "M+0")]},
    ]


def more_tiles():
    return {"rank": 60, "key": "globe", "label": "浏览器", "for": ".head .browserbtn", "icon": "globe"}
