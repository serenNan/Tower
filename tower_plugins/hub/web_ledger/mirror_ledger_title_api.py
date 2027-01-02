"""mirror_ledger_title_api.py — 统一标题写入口 `POST /ledger/title`。

只收 `{id, pane, created, title}` 四个字符串；按 id+pane+created 三元核身份（台账里编号
可复用给新任务，光靠 id 会串到旧记录），通过后走 `tasks.Commands.cmd_set` 这个既有加锁
写入口落台账（flock、updated、TG 话题改名、stages 等副作用一处实现，不另写一套）。
正式模式写成功后按台账真源同步 herdr 的 pane / tab 显示标题（保留 `#编号`），失败或没有
稳定 pane 时如实回 `skipped` / `failed`，不冒充成功；预览模式一次子进程都不起。
"""
import argparse
import json
import os
import subprocess
import sys

import tower_plugins.hub.ledger.tasks_commands as commands
import tower_app.features.web.core.mirror_preview as preview
from tower_app.features.web.core import session_meta

FIELDS = ("id", "pane", "created", "title")
TITLE_MAX = 200
BODY_MAX = 2048
TIMEOUT = 5


def _tasks_module():
    import importlib
    return importlib.import_module("tower_plugins.hub.ledger.tasks")


def validate(body):
    """-> (错误文本, 规范化的四元组)。错误文本为空表示通过。"""
    if not isinstance(body, dict):
        return "body 必须是 JSON 对象", None
    extra = set(body) - set(FIELDS)
    if extra:
        return f"不许多余字段：{','.join(sorted(extra))}", None
    for name in FIELDS:
        if name not in body:
            return f"缺少字段：{name}", None
        if not isinstance(body[name], str):
            return f"字段 {name} 必须是字符串", None
    title = body["title"].strip()
    if not title:
        return "标题不能为空", None
    if len(title) > TITLE_MAX:
        return f"标题最长 {TITLE_MAX} 字", None
    if not body["id"].strip():
        return "缺少编号", None
    return "", {"id": body["id"].strip(), "pane": body["pane"], "created": body["created"], "title": title}


def preview_ready():
    """预览写入前的隔离自检：台账指向隔离副本、TG 话题与置顶刷新已禁用，缺一律不写。"""
    if not preview.active():
        return ""
    ledger = os.environ.get("TOWER_TASKS_FILE") or ""
    if not ledger:
        return "预览进程没设 TOWER_TASKS_FILE（会用主仓库台账），拒绝写入"
    if os.environ.get("TOWER_TG_CHAT") is None or os.environ.get("TOWER_TG_CHAT") != "":
        return "预览进程没清空 TOWER_TG_CHAT，拒绝写入（防发 TG）"
    if os.environ.get("TOWER_PIN_CMD") != "":
        return "预览进程没清空 TOWER_PIN_CMD，拒绝写入（防刷生产置顶）"
    return ""


def write_title(form):
    """调用既有 tasks 写入口。-> (code, task|None, error)。"""
    api = _tasks_module()
    try:
        tid = api.task_ids.parse_id(form["id"])
    except ValueError as exc:
        return 400, None, str(exc)
    # 身份核对交给 cmd_set 在台账锁内做（同一 _find 取到的那条记录），这里不锁外预判，避免 TOCTOU。
    args = argparse.Namespace(id=tid, title=form["title"],
                              expect={"pane": form["pane"], "created": form["created"]})
    try:
        task = commands.cmd_set(api, args)
    except LookupError as exc:
        return 409, None, str(exc)
    except ValueError as exc:
        return 409, None, str(exc)
    return 200, task, ""


def _pane_tab(herdr, pane):
    """查询失败与明确不存在分开回报；无效响应不能冒充同步成功。"""
    try:
        got = subprocess.run([herdr, "pane", "get", pane], capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        return "", {"state": "failed", "detail": f"herdr 不可用：{exc}"}
    if got.returncode != 0:
        detail = (got.stderr or got.stdout or f"herdr pane get 返回 {got.returncode}").strip()[:200]
        missing = detail.lower() in ("no such pane", "pane not found", f"no such pane: {pane}".lower(),
                                     f"pane not found: {pane}".lower())
        return "", {"state": "skipped" if missing else "failed", "detail": detail}
    try:
        payload = json.loads(got.stdout)
    except ValueError as exc:
        return "", {"state": "failed", "detail": f"herdr pane get 响应不是合法 JSON：{exc}"}
    result = payload.get("result") if isinstance(payload, dict) else None
    record = result.get("pane") if isinstance(result, dict) else None
    tab_id = record.get("tab_id") if isinstance(record, dict) else None
    if not isinstance(tab_id, str) or not tab_id.strip():
        return "", {"state": "failed", "detail": "herdr pane get 响应缺有效 pane/tab_id"}
    return tab_id, None


def sync_title(tid, title, pane):
    """把显示标题同步到 herdr pane / tab（`#<编号> <标题>`）。-> {"state", "detail"}。"""
    if preview.active():
        return {"state": "skipped", "detail": "预览模式不改真实 pane/tab"}
    pane = (pane or "").strip()
    if not pane:
        return {"state": "skipped", "detail": "该任务没有 pane，未同步"}
    herdr = os.environ.get("TOWER_HERDR_BIN") or "herdr"
    tab_id, error = _pane_tab(herdr, pane)
    if error:
        return error
    label = f"#{tid} {title}"
    problems = []
    for argv in ([herdr, "pane", "rename", pane, label], [herdr, "tab", "rename", tab_id, label]):
        try:
            res = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            problems.append(f"herdr {' '.join(argv[1:3])} 失败：{exc}")
            continue
        if res.returncode != 0:
            problems.append(f"herdr {' '.join(argv[1:3])} 返回 {res.returncode}：{(res.stderr or '').strip()[:120]}")
    if problems:
        return {"state": "failed", "detail": "；".join(problems)[:300]}
    return {"state": "synced", "detail": ""}


def error_json(error):
    """统一错误体；路由层解析失败也走这里，格式一致。"""
    return json.dumps({"ok": False, "error": error}, ensure_ascii=False)


def post(body):
    """路由入口 -> (code, json 文本)。"""
    error, form = validate(body)
    if error:
        return 400, json.dumps({"ok": False, "error": error}, ensure_ascii=False)
    blocked = preview_ready()
    if blocked:
        return 503, json.dumps({"ok": False, "error": blocked}, ensure_ascii=False)
    code, task, error = write_title(form)
    if code != 200:
        return code, json.dumps({"ok": False, "error": error}, ensure_ascii=False)
    pane_id = (task.get("pane") or "").strip()
    shown_title = task.get("title") or form["title"]
    if pane_id and not preview.active():
        tid_str = str(task.get("id") or "").strip()
        session_meta.set_name(pane_id, f"#{tid_str} {shown_title}" if tid_str else shown_title, sid=str(task.get("session") or ""))
    sync = sync_title(str(task.get("id")), shown_title, task.get("pane") or "")
    return 200, json.dumps({"ok": True, "id": task.get("id"), "title": shown_title, "sync": sync},
                           ensure_ascii=False)


def main(argv=None):
    """命令行跑一次（手工核对用）：post <json>。"""
    body = json.loads(sys.argv[1] if len(sys.argv) > 1 else "{}")
    code, text = post(body)
    print(code, text)
    return 0 if code == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
