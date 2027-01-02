"""mirror_priority.py — 会话列表的「急不急」：把「在等」文本拆成件、分档（立刻/等你/等别人/在跑/静默）、同档排序、
等待时长。规则见 #8 设计稿 spec 第 2、3 节。build() 读台账和 board-status 状态文件，其余全是纯函数。"""
import json, re, time

import board_status
import tower_app.features.web.home.mirror_docs_index as dix
import tower_app.features.web.chat.mirror_materials as mat
from tower_app.features.web.core.mirror_mask import mask
from tower_app.features.web.core import session_meta

VERBS = (("批不批", "批"), ("批准", "批"), ("批", "批"), ("拍板", "定"), ("拍", "定"), ("决定", "定"), ("定", "定"), ("选", "选"), ("授权", "授权"),
         ("审批", "审"), ("审", "审"), ("答复", "回"), ("回复", "回"), ("确认", "确认"))
WHO = ((r"^(用户|你)", "you"), (r"^总管", "hub"), (r"^客户", "client"), (r"^(部署台|飞书台账|语音前台|#(?:[0-9]+|[A-Z]+))", "peer"))
WHO_CN = {"you": "你", "hub": "总管", "client": "客户", "peer": "其他会话", "other": "别人"}
TAIL = re.compile(r"^(.*?)由(用户|你|总管|客户)(定|批|决定)$")
NON_DECISION = re.compile(r"^(?:定[时期位义]|审计|批(?:处理|量)|选(?:项|择器)|拍[照摄])")
LATE = 24 * 60


def parse_aw(aw):
    """在等文本 -> [{who, verb, obj, raw}]；认不出动词 verb 为空、obj 原样，不编。"""
    out, prev = [], None
    for raw in (x.strip().lstrip("，、") for x in re.split(r"[；;\n]|，?以及|(?:^|(?<=\s))\d+[.、)]\s*(?!\d)", aw or "")):
        if not raw:
            continue
        who, s = None, raw
        for rx, w in WHO:
            m = re.match(rx, s)
            if m:
                who, s = w, s[m.end():]
                break
        t = TAIL.match(s)
        if t:  # 「…由用户定」：句尾点名主语，宾语取前半句
            prev = {"总管": "hub", "客户": "client"}.get(t.group(2), "you")
            out.append({"who": prev, "verb": "定", "obj": t.group(1), "raw": raw})
            continue
        key = "" if NON_DECISION.match(s) else next((k for k, _ in VERBS if s.startswith(k)), "")
        decision = re.match(r"^(?:[0-9a-f]{7,40}\s+)?(?:要不要|是否|该不该)|^方案.{0,12}待批", s)
        verb = dict(VERBS).get(key) or ("定" if decision else "")
        # 明确他人主体不变；独立用户决策先于旧格式的省略主语继承。
        user_decision = verb in ("批", "定", "选", "授权", "审", "确认") or re.search(r"(?:要你|等你)", s)
        who = prev = who or ("you" if user_decision else prev or "other")
        s = s[len(key):]
        out.append({"who": who, "verb": verb, "obj": re.sub(r"^[：:\s]+", "", s) or raw, "raw": raw})
    return out


SHA = re.compile(r"(?<![0-9a-z])[0-9a-f]{7,40}(?![0-9a-z])")
ME = ("you", "hub")  # 等总管审 = 等你：总管审完就转给你拍


def merge_stage(asks):
    """[ask] -> (阶段, 卡在谁)：待审 / 合并中 / 待合 / 方案待批；不像这几类返回 None。待审优先（「审完部署台再合」算待审）。"""
    def who(a):
        m = re.match(WHO[3][0], a["raw"]) if a["who"] == "peer" else None
        return m.group(1) if m else "部署台" if "部署台" in a["raw"] and a["who"] == "other" else WHO_CN[a["who"]]
    for a in asks:
        if "审" in a["raw"] and (SHA.search(a["raw"]) or "REVIEW" in a["raw"]):
            return "待审", who(a)
    for a in asks:
        r = a["raw"]
        if "部署台" in r and re.search(r"合|部署", r) and not re.match(r"^(用户|你|总管)", r):
            return "合并中", "部署台"
        if re.search(r"合进|「\d+ ?合|说.{0,3}合|待合|合并", r):
            return "待合", who(a)
        if re.search(r"PLAN|方案", r) and re.search(r"批|定", r):
            return "方案待批", who(a)
    return None


def tier_of(state, q1, mine, asks, resident):
    """0 立刻 / 1 等你 / 2 等别人 / 3 在跑 / 4 静默。在跑优先：上一轮的 AWAITING 多半已被回复。"""
    if state == "blocked":
        return 0
    if resident:
        return 1 if mine and state != "working" else 4
    if state == "working":
        return 3
    return 0 if mine and q1 else 1 if mine else 2 if asks else 4


def sort_key(it):
    """同档内：立刻档 blocked 在前；0~2 档等得久的在前；在跑和静默按最近动静。"""
    t = it["tier"]
    if t >= 3:
        return (t, 0, -(it["mt"] or 0))
    return (t, 0 if it["state"] == "blocked" else 1, -(it["wait"] or 0))


def fmt_age(m):
    if m is None:
        return ""
    if m < 60:
        return f"{int(m)} 分钟"
    if m < 1440:
        return f"{int(m // 60)} 小时"
    return "1 天多" if m < 2880 else f"{int(m // 1440)} 天"


def _ts(s):
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


def state_of(sid):
    """pane 的状态文件 dict（带 _mt 修改时间）；没有返回 None。"""
    try:
        p = board_status.status_dir() / f"{sid}.json"
        return {**json.loads(p.read_text(encoding="utf-8")), "_mt": p.stat().st_mtime}
    except (OSError, ValueError, TypeError):
        return None


def stamp(groups):
    """台账和各会话状态文件的修改时间串：并进长轮询 token，排序或在等文字一变就唤醒。"""
    def mt(p):
        try:
            return str(p.stat().st_mtime_ns)
        except OSError:
            return "-"
    d = board_status.status_dir()
    return "|".join([mt(dix.tasks_path()), session_meta.stamp()] + [mt(d / f"{p.get('sid')}.json") for _, ps in groups or [] for p in ps])


def _item(p, task, st, now, files=None):
    state = {"等确认": "blocked", "在跑": "working"}.get(p["status"], "idle")
    resident = not task and not p["name"].startswith("#")
    items = (st or {}).get("awaiting_items")
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        items = [(st.get("awaiting") if st is not None else (task or {}).get("awaiting")) or ""]
    items = [mask(x) for x in items]
    aw, asks = "；".join(items), [a for x in items for a in parse_aw(x)]
    mine = [a for a in asks if a["who"] in ME]
    q1 = (task.get("quadrant") == "q1") if task else (session_meta.tag_of(p["id"], p.get("sid")) == "urgent")
    line = p.get("line")
    if line:  # 整条线真实状态定档，AWAITING 只当说明文字
        state = {"old": "blocked", "run": "working"}.get(line, "idle")
        tier = {"old": 0, "you": 0 if q1 else 1, "run": 3}.get(line, 4)
    else:
        tier = tier_of(state, q1, mine, asks, resident)
    mt = p.get("mt")
    # 等待起点：awaiting_at > 状态文件修改时间 > transcript 修改时间；卡在确认框的从 transcript 停下来算
    since = (_ts((st or {}).get("awaiting_at")) or (st or {}).get("_mt") or mt) if state != "blocked" else (mt or (st or {}).get("_mt"))
    effective = mat.context_task(task, p.get("cwd"))
    doc = (dix.doc_url(effective, now) if files is None else dix.doc_url(effective, now, files=files)) if task else None
    # 显示名：preview 下 herdr 还是旧名，台账改过标题就以台账为准（只影响显示，寻址仍按 id/pane）
    shown = ((task or {}).get("title") and f'#{(task or {})["id"]} {task["title"]}'.strip()) or session_meta.name_of(p["id"], p.get("sid")) or p["name"]
    return dict(id=p["id"], name=shown, state=state, line=line, bg=p.get("line_bg"), tier=tier, q1=q1, resident=resident, asks=asks, mine=mine,
                others=[a for a in asks if a["who"] not in ME], stage=merge_stage(asks), company=(task or {}).get("company") or "",
                sum=p.get("sum") or "", stuck=p.get("stuck") or "", ago=p.get("ago") or "", mt=mt, aw=aw,
                cwd=p.get("cwd"), doc=doc,
                wait=max(0, (now - since) / 60) if since and (tier <= 2 or p.get("stuck")) else None)


def build(groups, now=None, files=None):
    """[(space, [pane])] -> 按档、同档内排好序的 item 列表（平铺，不分 space）。"""
    now, tasks = now or time.time(), dix.by_pane()
    files = mat.flat_files() if files is None else files
    its = [_item(p, tasks.get(p["id"]), state_of(p.get("sid")), now, files) for _, ps in groups or [] for p in ps]
    return sorted(its, key=sort_key)
