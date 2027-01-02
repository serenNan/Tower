"""brain.py — 把用户一句话交给小模型，照 rules/chief.md 拆成「回话 + 准备派的话」。这里只备资料、读回答、守底线，不猜用户的意思。"""
import json
import os
import re
from pathlib import Path

from tower_app.features.web.core import small_model

RULE = Path(__file__).parent / "rules/chief.md"
TIMEOUT, ROWS_MAX, TEXT_MAX, CARDS_MAX = 40, 80, 4000, 8
TONE = {"wait": "停着等用户", "run": "在跑", "done": "刚做完", "idle": "空闲"}
HUB = {"work": "工作", "personal": "个人"}


class Trouble(Exception):
    """没答上来；文字给用户看。"""


def provider():
    """设置里的小模型；没配就用旁聊、润色也在用的本机线路。都没有给 None。"""
    got = small_model.resolve()
    if got:
        return got
    try:
        file = Path(os.environ.get("TOWER_PI_MODELS") or Path.home() / ".pi/agent/models.json")
        line = json.loads(file.read_text(encoding="utf-8"))["providers"]["wb-local"]
        names = [m["id"] if isinstance(m, dict) else m for m in line["models"]]
        name = next((n for n in names if n.startswith("workbuddy/")), names[0])  # 直连线路，和语音用同一条
        return {"url": line["baseUrl"].rstrip("/") + "/chat/completions", "model": name, "key": str(line.get("apiKey") or "")}
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None


def _flat(text, most):
    """压成一行，免得会话里的换行冒充名单的另一行。"""
    return " ".join(str(text or "").split())[:most]


def _line(n, row):
    said = [f"S{n}", _flat(row["name"], 60), HUB.get(row["hub"], "其他"), TONE[row["tone"]]]
    if not row["send"]:
        said.append("只能看，不能派")
    for ask in (row["ask"] or {}).get("asks", [])[:5]:
        opts = "／".join(o["t"] for o in ask.get("opts") or [])
        said.append("在问：" + _flat(ask["text"] + (" 选项：" + opts if opts else ""), 200))
    said += ["留给用户做的：" + _flat(t, 120) for t in row["todo"][:3]]
    return "｜".join(said) + "｜最近：" + _flat(row["brief"], 140)


def _history(msgs):
    who = {"me": "用户", "chief": "总指挥", "report": "会话回报"}
    out = []
    for msg in msgs[-10:]:
        plan = "；".join(f"{i['name']}：{_flat(i['text'], 80)}（{'已确认' if msg.get('state') == 'sent' else '未派'}）" for i in msg.get("plan") or [])
        out.append(f"{who[msg['role']]}{'（' + _flat(msg['name'], 40) + '）' if msg.get('name') else ''}：{_flat(msg.get('text'), 240)}{' 准备派：' + plan if plan else ''}")
    return "\n".join(out)


def prompt(text, rows, msgs, focus=None, detail=""):
    """focus 是正在追问的会话身份，detail 是它的任务清单和最后一条回复。"""
    parts = ["会话名单：\n" + ("\n".join(_line(n, r) for n, r in enumerate(rows, 1)) or "（没有会话）")]
    if msgs:
        parts.append("前面的聊天：\n" + _history(msgs))
    at = next((n for n, r in enumerate(rows, 1) if r["key"] == focus), 0)
    if at:
        parts.append(f"用户正在追问 S{at}（{_flat(rows[at - 1]['name'], 60)}），它的资料：\n{_flat(detail, 2500)}")
    parts.append("用户说：" + text)
    return [{"role": "system", "content": RULE.read_text(encoding="utf-8")}, {"role": "user", "content": "\n\n".join(parts)}]


def _bare(text):
    return re.sub(r"\W+", "", str(text or "")).lower()


def read(raw, rows, text):
    """模型的回答 -> {say, cards:[身份], sends:[{key, text}]}；读不懂抛 Trouble。
    名单外的、只能看的一律不派；要派的每一段都得在用户那句 text 里找得到原话，凭空多出来的整份不认。"""
    raw = str(raw or "")
    try:
        got = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    except ValueError as exc:
        raise Trouble("这句没理顺，点「再试一次」，或换个说法。") from exc
    by = {f"S{n}": r for n, r in enumerate(rows, 1)}
    say = got.get("say") if isinstance(got.get("say"), str) else ""
    sends, blocked = {}, []
    for one in got.get("parts") if isinstance(got.get("parts"), list) else []:
        if not isinstance(one, dict) or not isinstance(one.get("send"), str) or not one["send"].strip():
            continue
        words = _bare(one.get("words"))
        if not words or words not in _bare(text):
            raise Trouble("这句没理顺，点「再试一次」，或换个说法。")
        to = by.get(str(one.get("to")))
        if not to:
            continue
        if not to["send"]:
            blocked.append(to["name"])
            continue
        sends[to["key"]] = (sends[to["key"]] + "\n" if to["key"] in sends else "") + one["send"].strip()
    cards = [by[c]["key"] for c in got.get("cards") if isinstance(c, str) and c in by] if isinstance(got.get("cards"), list) else []
    if blocked:
        say = (say + "\n" if say else "") + "只能看、派不了：" + "、".join(dict.fromkeys(blocked))
    if not say and not sends and not cards:
        raise Trouble("这句没理顺，点「再试一次」，或换个说法。")
    return {"say": say.strip()[:2000], "cards": [c for c in dict.fromkeys(cards) if c not in sends][:CARDS_MAX],
            "sends": [{"key": k, "text": t[:TEXT_MAX]} for k, t in sends.items()]}


def think(text, rows, msgs, focus=None, detail=""):
    line = provider()
    if not line:
        raise Trouble("还没接上小模型：到「设置 → 小模型」填一个，再点「再试一次」。")
    rows, asked = rows[:ROWS_MAX], prompt(text, rows[:ROWS_MAX], msgs, focus, detail)
    for left in (1, 0):  # 偶尔一次回的格式是坏的，自己再问一遍
        try:
            raw, _, _ = small_model.call(asked, timeout=TIMEOUT, **line)
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise Trouble("小模型这会儿没回应，点「再试一次」。") from exc
        try:
            return read(raw, rows, text)
        except Trouble:
            if not left:
                raise
