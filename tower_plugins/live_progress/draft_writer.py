"""draft_writer.py — 旁路写手：把「轮摘要 + 上一版面板」发给 DeepSeek（本机 WorkBuddy 代理 3425），拿回面板并兜底。
代理免鉴权；失败、返回不合规一律保留上一版，不抛异常。"""
import difflib
import json
import re
import time
import urllib.request
from pathlib import Path

from tower_app.features.web.core import small_model
from tower_plugins.live_progress import draft_keep as keep, todo_writer_mode

VERSION = "v6"  # 线上用的提示词版本；回放评测台用 --version 指别的
TIMEOUT = 15  # 单次请求超时（秒）；3425 离线/限流时快速放弃
STATES = ("pending", "in_progress", "completed")
MAX_ITEMS, CUT_ITEM, CUT_LINE = 5, 24, 40  # 提示词要求 3~5 项、≤20 字/≤30 字，程序侧留一点余量再硬截
KEEP_DONE = 2  # 已完成的只留最近 2 条，更早的程序清掉
DECIDE = re.compile(r"^(决定|定(?!位|义|时|制|根因|原因)|你拍|等你|要不要|是否|待你)|拍板|去留")  # 等用户拍的决定项：只进「下一步」
# 收尾动作只认开头动词（「合并分支」「重启 8792」「提交 README」）；后面带了具体活的是交付物（「重启 8792 加锁」），修复/新增/实现开头的更不算
WRAP = re.compile(r"^(?:先|再|把|将|然后|最后)?(?:合并|合进|合入|重启|提交|关线|收尾|推送|部署)"
                  r"|^(?:先|再|然后|最后)?(?:把|将)[^，,]{0,20}?(?:合进|合入|(?:合并|推送|部署)(?:到|进|上))")  # 含「把分支合并到 main」
WRAP_NOUN = re.compile(r"^(?:先|再|把|将|然后|最后)?合并(?:冲突|逻辑|策略|单元格|字段|请求|结果集)")  # 「合并冲突处理」这类是有产出的活，不是收尾
WRAP_WORK = re.compile(r"加(?!载)|改(?!动)|修|补|实现|新增|拆|写|做|支持|限制|优化|去重|防|检测")
# 过程项：以 读/通知/确认/派/等 开头、又没写出交付物的条目（「读任务书确认范围」「通知执行者改口径」「等前台说挂了」）
PROCESS = re.compile(r"^(读|通知|确认|派|等)")
DELIVERS = re.compile(r"^确认稿|^读取.*(改成|改为|改用|支持|新增|加)|^派.{0,16}(改|做|写|修|补|实现|重构|迁移)|^读.{1,16}(找出?|定位|查出|排查).{0,6}(根因|原因|卡顿|问题)|(改成|改为|改用|修复|新增|加上|实现|做好|写好)")  # 带交付物的不算过程项
PENDING_STATUS = re.compile(r"待审|待合|待你|等你试|等你看|待验|待批|已派|派给|交给执行者|交执行者|还在跑|仍在跑|正在跑")  # 现状里出现这些，说明还在等人/还在别人手上，条目不能算完成
SAME = 0.6  # 新条目与上一版同位置条目相似度 ≥ 此值，视为措辞改写，沿用旧文字
EMPTY = {"todos": [], "status": "", "next": ""}


def prompt(version=VERSION):
    return (Path(__file__).with_name(f"draft_prompt_{version}.txt")).read_text(encoding="utf-8").strip()


def _json(text):
    """模型回复 -> dict；容忍代码围栏和前后废话，解析不了返回 None。"""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    for chunk in (text, text[text.find("{"): text.rfind("}") + 1]):
        try:
            o = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(o, dict):
            return o
    return None


def _cut(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n]


def stabilize(items, prev):
    """措辞稳定：按顺序给新条目找上一版没配过的相似条目，沿用旧文字和 owner；做完的不退回去。"""
    old, used, out = list(prev or []), set(), []
    for it in items:
        best, score = None, 0.0
        for j, p in enumerate(old):
            r = 1.0 if p["content"] == it["content"] else difflib.SequenceMatcher(None, p["content"], it["content"]).ratio()
            if j not in used and r > score:
                best, score = j, r
        if best is not None and score >= SAME:
            used.add(best)
            p = old[best]
            it = {**it, "content": p["content"], **({"owner": p["owner"]} if p.get("owner") else {})}
            if p["status"] == "completed":
                it["status"] = "completed"
        out.append(it)
    return out


def compact(items):
    """收缩清单：已完成的只留最近 KEEP_DONE 条（按清单顺序，靠后的更新），再截到 MAX_ITEMS。"""
    done = [i for i, t in enumerate(items) if t["status"] == "completed"]
    gone = set(done[:-KEEP_DONE] if KEEP_DONE else done)
    return [t for i, t in enumerate(items) if i not in gone][:MAX_ITEMS]


def keep_item(content):
    """决定项、收尾动作、纯过程项不入清单（程序兜底，提示词里也写了）。"""
    if DECIDE.search(content) or (WRAP.search(content) and not WRAP_WORK.search(content[2:]) and not WRAP_NOUN.search(content)):
        return False
    return not (PROCESS.search(content) and not DELIVERS.search(content))


def demote_premature(items, prev, status):
    """现状里还在等人（待审/待合/待你/已派/还在跑…）时，只把本轮新变 completed 里最后一条（现状说的就是最近做的那件）降下来；
    没有别的在做项就降成 in_progress，否则 pending。其余已完成的、上一版已完成的都不动。"""
    if not PENDING_STATUS.search(status or ""):
        return items
    done = {t["content"] for t in prev if t["status"] == "completed"}
    fresh = [i for i, t in enumerate(items) if t["status"] == "completed" and t["content"] not in done]
    if not fresh:
        return items
    busy = any(t["status"] == "in_progress" and not t.get("owner") for t in items)
    items = list(items)
    items[fresh[-1]] = {**items[fresh[-1]], "status": "pending" if busy else "in_progress"}
    return items


def validate(text, prev=None):
    """模型回复 -> (面板, 是否采用)。不合规返回 (prev, False)。"""
    prev = prev or EMPTY
    o = _json(text or "")
    if not o or not isinstance(o.get("todos"), list):
        return prev, False
    items = []
    for r in o["todos"]:
        c = _cut(r.get("content") if isinstance(r, dict) else None, CUT_ITEM)
        if c and keep_item(c):
            st = r.get("status")
            items.append({"content": c, "status": st if st in STATES else "pending"})
    items = stabilize(items, prev["todos"])
    seen = False
    for it in items:  # 最多一条 in_progress（带 owner 的并行项不限）
        if it["status"] == "in_progress" and not it.get("owner"):
            if seen:
                it["status"] = "pending"
            seen = True
    items = demote_premature(items, prev["todos"], o.get("status"))
    status, nxt = _cut(o.get("status"), CUT_LINE), _cut(o.get("next"), CUT_LINE)
    items, held = keep.retain(items, prev["todos"], status, nxt, prev.get("held"), keep_item)
    return {"todos": compact(items), "status": status, "next": nxt, "held": held}, True


def _user_msg(digest, prev, tasks=None):
    cur = json.dumps(prev["todos"], ensure_ascii=False) if prev["todos"] else "（空，这是第一版）"
    big = "【任务面板里的大事清单（不要重复这些，只写它们底下眼前的步骤）】\n" + "\n".join(f"- {t}" for t in tasks) + "\n\n" if tasks else ""
    return f"{big}【上一版面板】\n清单：{cur}\n现状：{prev['status']}\n下一步：{prev['next']}\n\n【会话记录摘要】\n{digest}"


def call(messages, timeout=TIMEOUT, agent=None):
    """-> (回复文本, usage dict, 耗时秒)。网络/HTTP 错误抛出。
    优先走核心小模型设置；未显式配置时照旧走原有默认地址和模型（todo_writer_mode）。"""
    return small_model.call(messages, agent=agent, timeout=timeout,
                            default_url=todo_writer_mode.ds_url(), default_model=todo_writer_mode.ds_model())


def write(digest, prev=None, version=VERSION, caller=call, tasks=None):
    """-> (面板, meta)。meta: ok/in/out/sec/err；caller 可注入便于测试；tasks=任务面板里的大事清单（可选，字符串列表）。"""
    prev = prev or EMPTY
    msgs = [{"role": "system", "content": prompt(version)}, {"role": "user", "content": _user_msg(digest, prev, tasks)}]
    try:
        text, usage, sec = caller(msgs)
    except Exception as e:  # 旁路写手失败不能影响主流程：保留上一版
        return prev, {"ok": False, "in": 0, "out": 0, "sec": 0.0, "err": f"{type(e).__name__}: {e}"[:120]}
    panel, ok = validate(text, prev)
    est = len(msgs[0]["content"] + msgs[1]["content"])
    return panel, {"ok": ok, "in": usage.get("prompt_tokens") or est, "out": usage.get("completion_tokens") or len(text),
                   "sec": sec, "err": "" if ok else "JSON 不合规", "raw": text}
