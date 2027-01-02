"""mirror_askq_send.py — 网页提交 AskUserQuestion 多选题 / 多题 / 自己写的回答：严格校验答案，重读屏确认确认框还是这一份。
Claude 交给 mirror_askq_drive 边看屏幕边按；agy 和自带题目的工具仍按 keys 的固定按键序列发。校验、按键生成都是纯函数。"""
import subprocess, time

import tower_app.features.sessions.ai as ai
import tower_app.features.web.core.mirror_approve as appr
import tower_app.features.web.chat.mirror_askq as askq
import tower_app.features.web.chat.mirror_askq_drive as drive
import tower_app.features.web.chat.mirror_draft as mirror_draft
from tower_app.features.web.core.mirror_mask import mask

MAX_Q, MAX_OPT = 4, 8  # 题数 / 单题选项数上限（数字键只到 9，要留位置给 Type something）
NEXT, REVIEW_OK, GAP = "Right", "1", 0.15  # 右方向键 = 下一题 / 到确认页；确认页按 1 = Submit answers


def _ints(a, k):
    return isinstance(a, list) and 1 <= len(a) <= k and all(type(n) is int and 1 <= n <= k for n in a) and len(set(a)) == len(a)


def own_texts(d, shapes):
    """每题自己写的字（没写为空串）；格式不对、太长、写在不能自己写的题上返回 None。"""
    raw = d.get("texts")
    if raw is None:
        return [""] * len(shapes)
    if not (isinstance(raw, list) and len(raw) == len(shapes) and all(isinstance(x, str) for x in raw)):
        return None
    out = [drive.clean(x) for x in raw]
    return out if any(out) and all(len(x) <= drive.MAX_TEXT and (not x or s.get("free")) for x, s in zip(out, shapes)) else None


def validate(d, shapes, texts=None):
    """body（{"multi":[..]} 或 {"answers":[[..],..]}，自己写的另带 texts）+ 屏幕上的题目形状 -> answers 或 None。
    shapes: [{"multi": bool, "opts": [...]}]；单选题恰好一个数，多选题至少一个、不重复、不超选项数；自己写了的单选题不能再选别的，多选题可以不勾。"""
    texts = texts or [""] * len(shapes)
    if not isinstance(d, dict) or len(set(d) - {"q", "texts"}) != 1:
        return None
    ans = [d["multi"]] if "multi" in d and len(shapes) == 1 else d.get("answers")
    if not (isinstance(ans, list) and len(ans) == len(shapes) <= MAX_Q) or (len(shapes) == 1 and not shapes[0]["multi"] and not texts[0]):
        return None
    for a, s, x in zip(ans, shapes, texts):
        k = len(s["opts"])
        if k > MAX_OPT or not (_ints(a, k) or (x and a == [])) or (not s["multi"] and len(a) != (0 if x else 1)):
            return None
    return ans


def keys(multis, answers):
    """实测规则：数字键勾选/取消一项（多选光标不动）；多选题勾完按右方向键到下一题；单选题按数字自动跳下一题；
    最后一题答完进「Review your answers」确认页，按 1 提交。只有一道单选题时数字键直接提交，没有确认页。"""
    ks = []
    for m, a in zip(multis, answers):
        ks += [str(n) for n in sorted(a)] + ([NEXT] if m else [])
    return ks if multis == [False] else ks + [REVIEW_OK]


def submit(pane, d):
    """点提交 -> (状态码, 说明)。"""
    q = d.get("q") if isinstance(d, dict) else None
    if not isinstance(d, dict) or set(d) - {"q"} not in ({"multi"}, {"answers"}, {"answers", "texts"}) or not (q is None or isinstance(q, str) and len(q) <= 200):
        return 400, "bad request"
    screen = appr.read_screen(pane["id"]) if pane and pane.get("status") == appr.BLOCKED else None
    own = ai.can(pane, "question")
    if not own and ai.foreign(pane):
        return 403, appr.LOST
    c = ai.call(pane, "question", pane) if own else (appr._build(pane, screen) if screen else {"opts": []})
    shapes = c.get("qs") or [{"q": c.get("q", ""), "multi": bool(c.get("multi")), "opts": [o for o in c["opts"] if not o.get("type") and not o["t"].startswith("Chat about")],
                              "free": c.get("free")}]
    changed = (409, "确认框已变，刷新再试")
    if not screen or not c["opts"]:
        return changed
    texts = own_texts(d, shapes)
    if texts is None:
        return 400, f"自己写的内容是空的、太长（最多 {drive.MAX_TEXT} 字），或这题不能自己写"
    ans = validate(d, shapes, texts)
    if ans is None:
        return (400, "答案不合法") if any(texts) or any(s["multi"] for s in shapes) else changed  # 屏幕上已不是多选题 = 确认框变了
    first = c["qs"][0]["q"] if c.get("qs") else c["q"]
    blind = not drive.claude(pane)  # 没实测过能边看边按的，照旧发固定按键
    boxes = (appr.parse_prompt(screen) or {}).get("opts", []) if blind else []
    if (c.get("cur") or 0) != 0 or "Review your answers" in screen or askq.solid(first)[:24] not in askq.solid(screen) \
            or any(o.get("on") for o in boxes) or (q is not None and askq.norm(q)[:24] not in askq.norm(mask(first))):  # 页面带来的题目（已打码）要和屏幕上的对上
        if not (own and ai.call(pane, "ask_screen", screen)):  # 题目由接入插件给的，界面文案不同，只要求仍是提问界面
            return changed
    if not blind:
        qid = c.get("id")
        past = lambda: (askq.pending(pane, with_id=True) or (None,))[0] != qid  # 记录里已经不在等这一题
        with mirror_draft.pane_lock(pane["id"]):
            if qid and past():  # 排队等锁时别处已经答了
                return changed
            try:
                return drive.answer(drive.Form(pane["id"], lambda: appr.read_screen(pane["id"])), shapes, ans, texts, lambda: not qid or past())
            except drive.Stop as e:
                return e.args
    seq = keys([s["multi"] for s in shapes], ans)
    if own and seq and seq[-1] == REVIEW_OK:
        seq[-1] = ai.fact(pane, "REVIEW_KEY", REVIEW_OK)
    for k in seq:
        try:
            r = subprocess.run(["herdr", "pane", "send-keys", pane["id"], k], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return 502, "herdr 没响应"
        if r.returncode != 0:
            return 502, "发送失败"
        time.sleep(GAP)
    if own:
        return ai.call(pane, "answered", c)
    return 202, "已提交"
