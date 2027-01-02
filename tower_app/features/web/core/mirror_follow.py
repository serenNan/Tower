"""mirror_follow.py — 只增不改的记录文件（transcript）增量读：长大了只读新增的那段，不整份重读。

同一文件（dev/ino 不变）、比上次长、且上次读到的位置前 GUARD 字节没变，才接着读；
截断、重写、同长度改写一律从头来。没有换行的末行可能还没写完：结果里算它，但位置不前移，下次重读。"""
import copy
import os
from collections import namedtuple

GUARD = 256
Rec = namedtuple("Rec", "sig off guard state view")  # state 累计到 off；view = state 加上未换行的末行


def signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _resumable(f, prev, sig):
    if not prev or prev.sig[:2] != sig[:2] or sig[2] <= prev.sig[2] or prev.off > sig[2]:
        return False
    f.seek(prev.off - len(prev.guard))
    return f.read(len(prev.guard)) == prev.guard


def advance(path, prev, fresh, feed):
    """-> Rec；prev 是上次的 Rec 或 None。fresh() 造空状态，feed(state, 字节行迭代器) 就地累加。读不了抛 OSError。

    prev.state 不会被就地改（别的线程可能正拿着旧结果），接着读时先拷一份。"""
    sig = signature(os.stat(path))
    if prev and prev.sig == sig:
        return prev
    with open(path, "rb") as f:
        resume = _resumable(f, prev, sig)
        off = prev.off if resume else 0
        state = copy.deepcopy(prev.state) if resume else fresh()
        tail = []
        f.seek(off)

        def rows():
            nonlocal off
            for row in f:
                if not row.endswith(b"\n"):
                    tail.append(row)
                    return
                off += len(row)
                yield row

        feed(state, rows())
        f.seek(max(0, off - GUARD))
        guard = f.read(min(off, GUARD))
    view = state
    if tail:
        view = copy.deepcopy(state)
        feed(view, iter(tail))
    return Rec(sig, off, guard, state, view)
