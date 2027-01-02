"""handoff.py — 接手离开页面时还没润色完的那条：润色（失败用原文）后只投递一次，并记住结果给页面回查。"""
import re
import threading
from collections import OrderedDict

import tower_app.features.web.chat.mirror_send_receipts as receipt
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core import mirror_preview
from tower_plugins.prompt_opt import hooks, llm

MARK = "{{tower-polished}}"
KEEP = 64
TIMEOUT_S = 8
TEXT_MAX = 16384
_ID = re.compile(r"[A-Za-z0-9_-]{12,80}")
_jobs = OrderedDict()  # 请求编号 -> working / delivered / unknown / rejected
_lock = threading.Lock()


def _set(rid, state):
    with _lock:
        _jobs[rid] = state
        while len(_jobs) > KEEP:
            _jobs.popitem(last=False)


def _find(pane_id):
    return next((p for _, ps in sess.sessions(force=True) or [] for p in ps if p["id"] == pane_id), None)


def parse(body):
    """只认页面发来的那几个字段；不对就给 None。"""
    if not isinstance(body, dict) or type(body.get("plain", False)) is not bool or set(body) - {"plain"} != {"id", "pane", "identity", "draft", "template", "files"}:
        return None
    if not all(isinstance(body[k], str) and body[k] for k in ("id", "pane", "identity", "draft", "template")):
        return None
    if not _ID.fullmatch(body["id"]) or body["template"].count(MARK) != 1:
        return None
    if len(body["draft"]) > hooks.MAX_DRAFT_CHARS or len(body["template"]) > TEXT_MAX:
        return None
    if not isinstance(body["files"], list) or not all(isinstance(x, str) for x in body["files"]):
        return None
    return body


def run(job):
    rid = job["id"]
    state = "rejected"
    try:
        done = None if job.get("plain") else hooks.optimize(job["pane"], job["draft"], timeout_s=TIMEOUT_S, voice=False)  # 短句或关着润色的：发原文
        text = job["template"].replace(MARK, (done or {}).get("prompt") or job["draft"])
        if mirror_preview.active() and not mirror_preview.send_live():  # 预览演练：走完整条路，但一个字都不写终端
            llm._log(rid, "handoff_dryrun", f"pane={job['pane']} polished={bool(done)} text_len={len(text)}")
            return _set(rid, "delivered")
        pane = _find(job["pane"])
        state = "unknown"  # 从这里起可能已经打进终端，出错也不能当没发
        code, _, extra = receipt.dispatch(sess, pane, text, rid, job["identity"], files=job["files"])
        got = dict(extra).get("X-Send-State", "")
        state = ("delivered" if code == 202 or got in ("delivered", "correlated")
                 else "unknown" if code >= 500 or got in ("unknown", "requesting") else "rejected")
        llm._log(rid, "handoff_done", f"pane={job['pane']} polished={bool(done)} code={code} state={state}")
    except Exception as exc:  # noqa: BLE001 后台线程兜底：结果要留给页面回查
        llm._log(rid, "handoff_error", f"pane={job['pane']} err={type(exc).__name__} state={state}")
    _set(rid, state)


def start(job):
    """同一编号只接一次；页面已放弃的（把原文还给用户了）不再发。"""
    with _lock:
        if job["id"] in _jobs:
            return False
        _jobs[job["id"]] = "working"
    llm._log(job["id"], "handoff_start", f"pane={job['pane']} draft_len={len(job['draft'])} files={len(job['files'])}")
    threading.Thread(target=run, args=(job,), daemon=True, name="prompt-opt-handoff").start()
    return True


def state(rid, giveup=False):
    """giveup：页面等够了还没见到，就此作废，之后迟到的也不发，免得原文还给用户又发一遍。"""
    with _lock:
        if rid in _jobs:
            return _jobs[rid]
        with receipt._guard:
            row = receipt._all().get(rid)
        if row:  # 服务重启过：以落盘的投递回执为准
            return {"correlated": "delivered", "requesting": "unknown"}.get(row["state"], row["state"])
        if giveup:
            _jobs[rid] = "rejected"
            return "rejected"
    return "missing"
