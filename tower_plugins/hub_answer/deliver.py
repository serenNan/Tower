"""deliver.py — 把用户在总管处点的答案送进下属会话。送之前重读一遍对方的问题，变了就不送。"""
import datetime
import os
import re
from pathlib import Path

import tower_app.features.web.chat.mirror_askq_send as askq_send
import tower_app.features.web.chat.mirror_send_receipts as receipt
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.core.mirror_approve as appr
from tower_app.features.web.core import mirror_preview
from tower_plugins.hub_answer import questions, told

ROOT = Path(__file__).resolve().parents[2]
LOG_MAX = 512 * 1024
SAY_MAX = 2000
ASKS_MAX = 12
UNSURE = "不确定送到没有，请到原会话看一下，别直接重送"
CHANGED = "对方的问题已经变了，请看新问题再答"
_ID = re.compile(r"[A-Za-z0-9_-]{12,80}")
_HEAD = re.compile(r"第[1-9]\d?条(?:「[^」\n]{1,40}」)?：")


def log(run, step, **fields):
    """一行一步；不写问题和答案的文字。"""
    path = Path(os.environ.get("TOWER_HUB_ANSWER_LOG") or ROOT / ".local/hub-answer.log")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX:
            path.replace(path.with_name(path.name + ".1"))
        with path.open("a", encoding="utf-8") as out:
            out.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} [{run}] {step} " + " ".join(f"{k}={v}" for k, v in fields.items()) + "\n")
    except OSError as exc:
        print(f"[hub-answer] 日志写不进去：{type(exc).__name__}", flush=True)


def parse(body):
    """{id, boss, pane, identity, turn, answers:[{key, head, say} 或 {key, pick}]}；不对给 None。"""
    if not isinstance(body, dict) or set(body) != {"id", "boss", "pane", "identity", "turn", "answers"}:
        return None
    if not all(isinstance(body[k], str) and body[k] for k in ("id", "boss", "pane", "identity", "turn")) or not _ID.fullmatch(body["id"]):
        return None
    answers = body["answers"]
    if not isinstance(answers, list) or not 1 <= len(answers) <= ASKS_MAX or not all(isinstance(a, dict) and isinstance(a.get("key"), str) for a in answers):
        return None
    for a in answers:
        said = (set(a) == {"key", "head", "say"} and isinstance(a["head"], str) and _HEAD.fullmatch(a["head"])
                and isinstance(a["say"], str) and 0 < len(a["say"].strip()) <= SAY_MAX)
        if not said and not (set(a) == {"key", "pick"} and type(a["pick"]) is int):
            return None
    return body if len({a["key"] for a in answers}) == len(answers) else None


def _find(panes, pane_id):
    return next((p for p in panes if p["id"] == pane_id), None)


def send(body):
    """-> (状态码, {ok} 或 {error, changed})。"""
    run, keys = body["id"], [a["key"] for a in body["answers"]]
    panes = [p for _, ps in sess.sessions(force=True) or [] for p in ps]
    boss, pane = _find(panes, body["boss"]), _find(panes, body["pane"])
    hub = questions.boss_hub(boss) if boss else ""
    if not hub or not pane or pane.get("hub") != hub:
        log(run, "refuse", boss=body["boss"], pane=body["pane"], why="not_member")
        return 404, {"error": "找不到这条会话，可能已经关了"}
    now = questions.read(pane, fresh=True, todo=True, include_other=True)
    if (not now or now["identity"] != body["identity"] or now["turn"] != body["turn"]
            or not set(keys) <= {a["key"] for a in now["asks"]} or not questions.claim(pane, now["turn"], keys)):
        log(run, "changed", pane=pane["id"], had=bool(now))
        return 409, {"error": CHANGED, "changed": True}
    code, why = 500, UNSURE
    try:
        code, why = _put(run, pane, now, body["answers"])
    finally:
        if 400 <= code < 500:  # 只有明确没送的才放开；5xx 和中途出错都说不准送没送到，不能再送一遍
            questions.release(pane, now["turn"], keys)
        log(run, "sent", pane=pane["id"], blocked=now["blocked"], count=len(keys), code=code)
    if code in (200, 202):
        if not mirror_preview.active() or mirror_preview.send_live():
            _tell(run, boss, pane, now, body["answers"])
        return 200, {"ok": True}
    return (409 if code < 500 else 502), {"error": (why or "没送出去") if code < 500 else UNSURE, "changed": False}


def _tell(run, boss, pane, now, answers):
    """给总管留一笔。答案已经送到了，这里写不成也不能报成没送到。"""
    asks = {a["key"]: a for a in now["asks"]}
    try:
        said = [a["head"] + a["say"] if "say" in a else
                f"「{asks[a['key']]['text'][:60]}」：" + next((o["t"] for o in asks[a["key"]]["opts"] if o["n"] == a["pick"]), "") for a in answers]
        told.note(boss.get("sid"), pane["name"], said)
    except Exception as exc:  # noqa: BLE001
        log(run, "note_failed", why=type(exc).__name__)


def _put(run, pane, now, answers):
    first = answers[0]
    if mirror_preview.active() and not mirror_preview.send_live():  # 预览演练：核对照走，不写终端
        return 202, ""
    if now["blocked"]:
        ask = now["asks"][0]
        if ask["visit"]:
            return 409, "这道题要到原会话里答"
        if "pick" in first:
            text = next((o["t"] for o in ask["opts"] if o["n"] == first["pick"]), None)
            return appr.choose(pane, first["pick"], (ask["id"], text)) if text else (409, CHANGED)
        if not ask["free"]:
            return 409, "这道题只能选，不能自己写"
        return askq_send.submit(pane, {"q": ask["text"][:200], "answers": [[]], "texts": [first["say"].strip()]})
    if any("pick" in a for a in answers):
        return 409, CHANGED
    text = "\n".join("〔等你〕" + a["head"] + " ".join(a["say"].split()) for a in answers)
    code, why, _ = receipt.dispatch(sess, pane, text, run, now["identity"])
    return code, why
