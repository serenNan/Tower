"""缓存预算：按真实 UTF-8 字节给轻量索引与未配对原文各设一条线，并管拒写标记。

只做纯计算与淘汰决策，不读盘、不起线程、不认识转录格式：
- 计费是**缓存内容的 UTF-8 字节**（`len(x.encode("utf-8"))`，不是字符数），
  它是内容预算，不是进程 RSS 上限，不换算倍率。
- 未配对原文（pending）超预算时**整条失效**，绝不裁剪 pending 只留 events：
  否则之后才落盘的成功创建会永久丢失，把多候选唯一化成旧的那一个。
- 单条自身超预算：拒写 + 按 (path, stamp) 记有界标记，同 stamp 不再重建（防忙循环）。
"""
import json

HEADER = 64                 # 每条目的固定头（key/progress/时间戳）估计量
GIVEUP_CAP = 64             # 拒写标记条数上限（FIFO）

PLACED = "placed"           # 已写入并留在索引里
TOO_BIG = "too_big"         # 单条自身就超预算：拒写，调用方记标记（同 stamp 别再重建）
EVICTED = "evicted"         # 条目合法但装不下：已淘汰，不记标记（下次请求可重建）


def pending_bytes(entry):
    """未配对原文的真实 UTF-8 字节（含每行换行）。"""
    return sum(len(raw.encode("utf-8")) + 1 for raw in entry.get("pending") or ())


def payload(entry):
    """单条目缓存内容的 UTF-8 字节：固定头 + 事件 JSON + 未配对原文。"""
    total = HEADER + pending_bytes(entry)
    for event in entry.get("events") or ():
        total += len(json.dumps(event, ensure_ascii=False).encode("utf-8"))
    return total


def over_budget(entry, light_budget, pending_budget):
    """单条自身是否已超限（超了就必须拒写，不能靠"不逐出自己"硬塞进去）。"""
    return payload(entry) > light_budget or pending_bytes(entry) > pending_budget


def place(index_map, target, entry, light_budget, pending_budget, hard_entries):
    """写入一条并维持预算，返回 PLACED / TOO_BIG / EVICTED（原因必须分开）。

    "单条自身装不下"与"条目合法但被挤掉"是两件事：前者要记标记防忙循环，
    后者只是这一次没装下，绝不能被当成永久结论（否则历史会话会永远停在未决）。
    entry 已由调用方构造好；本函数只动 index_map。
    """
    if over_budget(entry, light_budget, pending_budget):
        index_map.pop(target, None)
        return TOO_BIG
    index_map[target] = entry
    _trim_pending(index_map, pending_budget)
    _trim_light(index_map, light_budget, hard_entries)
    return PLACED if target in index_map else EVICTED


def _trim_pending(index_map, pending_budget):
    """pending 超预算：逐出含 pending 的整条（最老优先），不裁剪部分候选。"""
    while sum(pending_bytes(e) for e in index_map.values()) > pending_budget:
        victim = next((t for t, e in index_map.items() if e.get("pending")), None)
        if victim is None:
            return
        index_map.pop(victim)


def _trim_light(index_map, light_budget, hard_entries):
    """轻量索引超预算或条目兜底超限：FIFO 逐出整条，不为刚写入的这条破例。

    目标条目若恰是最老的（覆盖写不移位），它也会被逐出 —— 由 place 返回 EVICTED，
    调用方只放弃这一次结果，不记标记。宁可回落未决，也不为"永不逐出自己"突破预算。
    """
    while len(index_map) > 1 and (len(index_map) > hard_entries or _total(index_map) > light_budget):
        index_map.pop(next(iter(index_map)))


def _total(index_map):
    return sum(payload(e) for e in index_map.values())


def mark(giveup, target, key, cap=GIVEUP_CAP):
    """记拒写标记并保持有界（FIFO）。key 变化等价于"文件变了，可以再试一次"。"""
    giveup[target] = key
    while len(giveup) > cap:
        giveup.pop(next(iter(giveup)))


def suppressed(giveup, target, key):
    """同一 (path, stamp) 是否已被拒写过 —— 用来挡住重复重建（忙循环）。"""
    if giveup.get(target) != key:
        giveup.pop(target, None)
        return False
    return True
