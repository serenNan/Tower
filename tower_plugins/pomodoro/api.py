"""番茄钟给核心提供的口子，登记在 plugin.json 的 provides。"""
from tower_plugins.pomodoro import mirror_ui_pomo_toggle as pomo_on, mirror_ui_pomodoro as pomo


def page_head():
    return pomo.HEAD + pomo_on.HEAD


def page_css():
    return pomo.CSS + pomo.PANEL_CSS + pomo_on.CSS


def page_html():
    return pomo.HTML


def page_js():
    return pomo_on.JS


def settings_panel():
    return {
        "cat": "focus",
        "html": pomo_on.PANEL + pomo.PANEL,
        "aliases": {"番茄钟": "计时器 倒计时 pomodoro 专注"},
    }


def keys_group():
    return {
        "group": "番茄钟",
        "items": [
            {"id": "pomoOn", "label": "启用或关闭番茄钟", "click": "#tnPomoOn"},
            {"id": "start", "label": "开始或继续专注", "click": '#tnPomo[data-run="0"][data-rest="0"] .tn-pomo-go', "skip_if_attr": "pomoOff"},
            {"id": "pause", "label": "暂停专注", "click": '#tnPomo[data-run="1"][data-rest="0"] .tn-pomo-go', "skip_if_attr": "pomoOff"},
            {"id": "end", "label": "结束并重置专注", "click": '#tnPomo [data-pomo-act="reset"]', "skip_if_attr": "pomoOff"},
        ],
    }


def more_tiles():
    return {"rank": 50, "key": "pomo", "label": "番茄钟", "for": ".tn-pomo-main", "icon": "timer",
            "live": '.tn-pomo:is([data-run="1"],[data-rest="1"]) .tn-pomo-time'}
