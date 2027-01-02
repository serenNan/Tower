"""机器状态给核心提供的口子与生命周期，登记在 plugin.json 的 provides / start / stop。"""
from tower_plugins.machine import mirror_perf, ui


def start():
    mirror_perf.start()


def stop():
    mirror_perf.stop()


def page_css():
    return ui.CSS


def page_html():
    return ui.HTML


def page_js():
    return ui.JS


def dock_btn():
    return ui.DOCK_BTN


def sim_asked():
    return list(mirror_perf.sim_asked)
