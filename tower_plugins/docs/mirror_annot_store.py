"""mirror_annot_store.py — 讲解页批注的存储（纯标准库：服务端 /annot 和命令行 annot.py 共用，不依赖 tower_app 其它模块）。
每份讲解页一个 JSON：<批注目录>/<文件名安全 key>.json，目录 TOWER_ANNOT_DIR（调用时读），缺省主仓库 .local/annot。
记录：id（该页内递增的编号，消息里的序号就是它）、kind（note 批注 / decide 拍板填空；旧数据没有 kind 的读出来当 note）、text 原文、note 意见、state、t 创建时间、ts 改动时间、pos 原文在正文里的大致位置。
拍板记录（kind=decide）：text 同 q（问题，顶部「在等你」卡片用 awaiting 原文）、idx（页面上第几个 .decide，顶部卡片是 0）、pick 选中的选项文字、note 补充说明；同一 (q, idx) 只有一条，自动保存用 op decide 覆盖草稿，内容清空就删掉草稿。
状态只有三种：draft 草稿 -> sent 已交给（会话开始改）-> done 已完成；done 可重新打开回 sent。草稿才能改字、删除。
写文件：flock 独立 .lock + 原子替换。"""
import fcntl, json, os, re, time
from pathlib import Path

from tower_app.features.web.core import safe_save

DRAFT, SENT, DONE = "draft", "sent", "done"
MAX_TEXT, MAX_NOTE, MAX_ITEMS, MAX_PICK = 600, 2000, 300, 100


def root():
    """批注目录；在 worktree 里截回主仓库。"""
    return Path(os.environ.get("TOWER_ANNOT_DIR") or Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0]) / ".local" / "annot")


def safe_key(name):
    """讲解页文件名（或路径，取最后一段）-> 文件系统安全的 key。"""
    base = os.path.basename(str(name).replace("\\", "/")) or "_"
    return re.sub(r"[^\w.#\-一-鿿]", "_", base).lstrip(".")[:120] or "_"


def _path(name):
    return root() / (safe_key(name) + ".json")


def load(name):
    try:
        d = json.loads(_path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [{**x, "kind": x.get("kind") or "note"} for x in d if isinstance(x, dict) and isinstance(x.get("id"), int)] if isinstance(d, list) else []


def _mutate(name, fn):
    """加锁读 -> fn(items) 改列表（抛 ValueError 表示拒绝）-> 原子写回；返回新列表。"""
    p = _path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_suffix(".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        items = load(name)
        fn(items)
        safe_save.write(p, json.dumps(items, ensure_ascii=False, indent=1))
    return items


def _find(items, i):
    it = next((x for x in items if x["id"] == i), None)
    if it is None:
        raise ValueError("没有这条批注")
    return it


def _next(items):
    if len(items) >= MAX_ITEMS:
        raise ValueError("批注太多了")
    return max([x["id"] for x in items] + [0]) + 1


def _decide(items, a, now):
    """拍板填空 upsert：键是 (q, idx)（顶部卡片 idx=0 只认 idx，awaiting 文字会变）；已交给/已完成的先重新打开；内容清空 = 删草稿。"""
    hit = next((x for x in items if x["kind"] == "decide" and x["idx"] == a["idx"] and (a["idx"] == 0 or x["text"] == a["q"])), None)
    if hit and hit["state"] != DRAFT:
        raise ValueError("已交给了，先点「重新打开」再改")
    if not a["pick"] and not a["note"]:
        if hit:
            items.remove(hit)
    elif hit:
        hit.update(text=a["q"], pick=a["pick"], note=a["note"], ts=now)
    else:
        items.append(dict(id=_next(items), kind="decide", text=a["q"], idx=a["idx"], pick=a["pick"], note=a["note"], state=DRAFT, t=now, ts=now, pos=0))


def apply(name, op, a):
    """op: add{text,note,pos} decide{q,idx,pick,note} edit{id,note} del{id} send{ids} done{ids|"all"} reopen{id} redo{id}；非法流转抛 ValueError。返回新列表。"""
    now = round(time.time(), 1)

    def fn(items):
        if op == "add":
            items.append(dict(id=_next(items), kind="note", text=a["text"], note=a["note"], state=DRAFT, t=now, ts=now, pos=a.get("pos", 0)))
        elif op == "decide":
            _decide(items, a, now)
        elif op == "redo":
            it = _find(items, a["id"])
            if it["kind"] != "decide" or it["state"] == DRAFT:
                raise ValueError("这条不用重新打开")
            it.update(state=DRAFT, ts=now)
        elif op in ("edit", "del"):
            it = _find(items, a["id"])
            if it["state"] != DRAFT or op == "edit" and it["kind"] == "decide":
                raise ValueError("只有草稿能改或删")
            if op == "del":
                items.remove(it)
            else:
                it.update(note=a["note"], ts=now)
        elif op == "reopen":
            it = _find(items, a["id"])
            if it["state"] != DONE:
                raise ValueError("这条没完成")
            it.update(state=SENT, ts=now)
        else:  # send / done：按编号批量；done 认 "all"（所有已交给的）
            to = SENT if op == "send" else DONE
            ids = [x["id"] for x in items if x["state"] == SENT] if a["ids"] == "all" else a["ids"]
            for i in ids:
                it = _find(items, i)
                if op == "send" and it["state"] != DRAFT:
                    raise ValueError("只有草稿能交出去")
                it.update(state=to, ts=now)
    return _mutate(name, fn)
