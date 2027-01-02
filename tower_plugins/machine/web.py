"""机器状态的网页接口：/perf.json、/perf/history.json、/perf/action。"""
import json
from urllib.parse import parse_qs, urlsplit

from tower_app.features.coordination.machine_tests.tower_machine_tests import budget as test_budget
from tower_app.features.web.core import mirror_nav, mirror_plugins as plugins
from tower_app.plugin_api import JSON, Reply
from tower_plugins.machine import (
    mirror_perf,
    mirror_perf_actions as perf_actions,
    mirror_perf_history as history_mod,
)


def perf_json(handler, _path, _tok):
    data = mirror_perf.snapshot()
    if parse_qs(urlsplit(handler.path).query).get("budget") == ["1"]:
        data["test_budget"] = test_budget.status()
        offload = plugins.ask("offload.view", safe=True)
        if offload is not None:
            data["offload"] = offload
    elif "plan" in data:  # 程序清单只有打开着的面板用得上，各页面平时的轮询不带
        data["plan"] = {k: v for k, v in data["plan"].items() if k not in ("programs", "by_app")}
    data.update(mirror_nav.nav_data())  # 顺带返回导航角标与横幅，前端不多打请求
    return handler.reply(200, json.dumps(data), JSON)


def perf_history(ask):
    name = (ask.query.get("range") or [""])[0]
    return Reply(json.dumps(history_mod.series(name), ensure_ascii=False), 200, JSON)


def perf_action(ask):
    status, body = perf_actions.post(ask.data)
    return Reply(body, status, JSON)
