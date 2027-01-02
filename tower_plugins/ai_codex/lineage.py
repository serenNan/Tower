"""mirror_codex_lineage.py — Codex 0.169 分页 rollout 的段落链（lineage）：只读每段首个 session_meta，
按本段自己的 history_base 逐级回溯，产出有序段链 [{path, start, end}]；边界按 end_byte_offset 截断并与
end_ordinal_exclusive 互相印证，任何不合法一律给错误码（fail closed），绝不静默拼错历史。

连续回退时 history_base.thread_id 也可能指同一会话的上一段分叉编号。
父段必须满足声明边界：size > B 时 offset(B) 处那行的 ordinal == N；
B == size 时该段未被追加过，末行 ordinal == N - 1。
"""
import hashlib
import json
import os
import re
import threading
import time

from tower_plugins.ai_codex import meta as meta_mod

MAX_DEPTH = 64  # 实测最深的同 sid 链为 4 段；给资源上界又能兜住异常长会话
HEAD = meta_mod.HEAD  # header 有界读取；缓存条数等见 mirror_codex_meta


class Segment:
    """链上一段：path 为 None 表示源不可定位；start/end 是段内可用字节区间 [start, end)。"""
    __slots__ = ('path', 'start', 'end', 'mtime_ns', 'size')

    def __init__(self, path, start=0, end=0, mtime_ns=0, size=0):
        self.path, self.start, self.end, self.mtime_ns, self.size = path, start, end, mtime_ns, size

    def stamp(self):
        return '%s|%s|%s|%d' % (self.path, self.start, self.end, self.mtime_ns or 0)

    def __repr__(self):
        return 'Segment(%r, %r, %r)' % (self.path, self.start, self.end)


class Chain(list):
    """有序段链（链尾最后一个）。error 非空时 segments 为空，path 仍是链尾路径（快照与 token 靠它）；调用方据此 fail closed。"""
    error = ''
    detail = ''
    path = None

    def __init__(self, segments=(), error='', detail='', path=None):
        super().__init__(segments)
        self.error, self.detail, self.path = error, detail, path or (segments[-1].path if segments else None)

    @property
    def segments(self):
        return list(self)

    def leaf(self):
        """链尾段；源不可定位时为 None。"""
        return self[-1] if self else None

    def stamp(self):
        """链版本戳：各段路径/区间/stat 组合 + 错误码，任一变化即变化。"""
        raw = ';;'.join(s.stamp() for s in self) + '||' + self.error
        return hashlib.sha1(raw.encode()).hexdigest()[:16]


def chain_of(segments=(), *, error='', detail='', leaf=None):
    """唯一的 Chain 出口：链尾路径一律带上（快照键、等待 token、缓存清理都靠它）；
    出错链（segments 为空）也必须带，否则键变成 None 会串会话。"""
    segs = list(segments)
    return Chain(segs, error=error, detail=detail, path=leaf or (segs[-1].path if segs else None))


_stat = meta_mod.stat
meta = meta_mod.meta
_META = meta_mod._META  # 同一个 dict：测试清缓存照旧清这里
META_N = meta_mod.META_N


_DIRS = {}  # 目录 -> (mtime_ns, 名字)；目录没增删就不重列（上万个记录文件，每次全列要十几毫秒，并发时互相拖）
RACY_NS = 2_000_000_000  # 刚改过的目录不信缓存：同一时间刻度里可能还会再加文件


def _names(path):
    try:
        stamp = os.stat(path).st_mtime_ns
        hit = _DIRS.get(path)
        if hit and hit[0] == stamp:
            return hit[1]
        names = [n for n in os.listdir(path) if not n.startswith('.')]
    except OSError:
        return []
    if time.time_ns() - stamp > RACY_NS:
        if len(_DIRS) > 4096:
            _DIRS.clear()
        _DIRS[path] = stamp, names
    return names


def _rollouts(root, part=''):
    """root/年/月/日/rollout-*.jsonl 中文件名含 part 的。"""
    dirs = [root] if isinstance(root, str) and os.path.isdir(root) else []
    for _ in range(3):
        dirs = [os.path.join(d, n) for d in dirs for n in _names(d)]
    return [os.path.join(d, n) for d in dirs for n in _names(d)
            if part in n and n.startswith('rollout-') and n.endswith('.jsonl')]


def candidates(root, sid=None):
    """base 下的 rollout 段。给了 sid 就按文件名收窄（本会话段 + 分叉段），
    避免为几百个无关文件读 header；`-<sid>0` 这类前缀相似的 sid 用正则再剔一次。"""
    if not sid:
        return _rollouts(root)
    pat = re.compile(r'-%s(_[^/]*)?\.jsonl$' % re.escape(sid))
    return [p for p in _rollouts(root, '-' + sid) if pat.search(os.path.basename(p))]


def _inside(real, root):
    return real.startswith(os.path.realpath(root) + os.sep)


def active(root, sid, hint=None):
    """在 header session_id 精确等于 sid 的段中选 mtime 最新者（同 mtime 用文件名兜底）；hint 只是候选之一。
    拿不到 header 的旧文件退回文件名规则（`-<sid>.jsonl` / `-<sid>_<fork>.jsonl`），与旧行为一致。"""
    paths = list(dict.fromkeys(candidates(root, sid) + ([hint] if hint else [])))
    for full in (False, True):
        best = None
        for path in paths:
            real = os.path.realpath(path)
            if not _inside(real, root):
                continue  # 越界路径（含软链逃逸）不参与
            try:
                st, m = _stat(real), meta(real)
            except OSError:
                continue
            if st is None:
                continue
            if not re.search(r"-%s(_[^/]*)?\.jsonl$" % re.escape(sid), os.path.basename(real)):
                continue  # 文件名不带这个 sid 的段不属本会话（防 header 陈旧/缺失时串线）
            if m and m['sid']:
                if not full and m['sid'] != sid:
                    continue
            elif not full:
                continue
            key = (st[0], os.path.basename(real), real)
            if best is None or key > best[0]:
                best = (key, real)
        if best:
            return best[1]
    return None


def _line_at(path, offset):
    """-> (该偏移处整行, 该行 ordinal) 或 None；offset 必须落在行首（文件尾也算行边界）。"""
    try:
        size = os.path.getsize(path)
        if offset < 0 or offset > size:
            return None
        with open(path, 'rb') as f:
            f.seek(max(0, offset - 1))
            prev = f.read(1)
            f.seek(offset)
            line = f.readline()
    except OSError:
        return None
    if offset and prev != b'\n':
        return None  # 落在行中间 → 不合法
    if offset == size:
        return b'', None
    return line, ordinal_of(line)


def ordinal_of(line):
    try:
        o = json.loads(line)
    except ValueError:
        return None
    return o.get('ordinal') if isinstance(o.get('ordinal'), int) else None


def _last_ordinal(path, limit=256 * 1024):
    """文件末行 ordinal（祖先段未被追加时的校验用）。"""
    try:
        with open(path, 'rb') as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - limit))
            lines = [x for x in f.read().split(b'\n') if x.strip()]
    except OSError:
        return None
    return ordinal_of(lines[-1]) if lines else None


def _parent(segments, base, start, exclude):
    """在候选里定位真正的父段：回溯 offset 处必须是行首、ordinal 对得上；不唯一即多义。"""
    n, size_b = base.get('end_ordinal_exclusive'), base.get('end_byte_offset')
    if not (isinstance(n, int) and n > 0 and isinstance(size_b, int) and size_b >= 0):
        return None, 'lineage_bad_offset'
    parent_sid = base.get('thread_id') or ''
    found, saw = [], False
    for path in segments:  # 候选是 base 下全量段：父段的文件名带的是父段自己的 sid，按本段 sid 收窄会漏
        if path in exclude:
            continue
        m, st = meta(path), _stat(path)
        if not m or st is None or m['sid'] != parent_sid or m['start'] is None:
            continue
        if m['start'] >= start:
            continue  # 后继段（分叉点之后的段）不可能是父段
        saw = True  # 同线程、更早的段：边界对不上就是 bad_offset，不是缺父
        if st[1] < size_b:
            continue  # 比边界还短：不可能是父段
        # 父段可以在分叉后继续被追加（追加多少都不影响它仍是父段），所以只看边界那一行对不对
        if size_b == st[1]:
            if _last_ordinal(path) != n - 1:
                continue
        else:
            got = _line_at(path, size_b)
            if not got or got[1] != n:
                continue
        found.append((path, st, m))
    if not found:
        return None, 'lineage_bad_offset' if saw else 'lineage_missing_parent'
    if len(found) > 1:
        # 并列时按「起始 ordinal 最大且严格小于本段」择优（祖先段尾部也落区间内的情形）；
        # 择优后还剩多个才报多义，不按 mtime 猜父。
        top = max(m['start'] for _, _st, m in found)
        best = [x for x in found if x[2]['start'] == top]
        if len(best) > 1:
            return None, 'lineage_ambiguous_parent'
        found = best
    path, st = found[0][0], found[0][1]
    return (path, 0, size_b, st[0], st[1]), ''


def resolve(path, root=None, max_depth=MAX_DEPTH):
    """链尾路径 -> Chain；root 给定时据此判越界（默认取 path 的 base 之上第 4 层）。"""
    path = os.path.realpath(path) if isinstance(path, str) else None
    m = meta(path) if path else None
    if not m:
        return chain_of(error='lineage_unreadable', detail='首行 session_meta 不可读', leaf=path)
    if not m['sid']:
        return chain_of(error='lineage_unreadable', detail='header 缺 session_id', leaf=path)
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(path))))
    st = _stat(path)
    if st is None:
        return chain_of(error='lineage_unreadable', detail='链尾段 stat 失败', leaf=path)
    out = [Segment(path, 0, st[1], st[0], st[1])]
    seen = {path}
    for _ in range(max_depth):
        cur, m = out[0], meta(out[0].path)
        base = (m or {}).get('base')
        if not base or (m or {}).get('mode') != 'paginated':
            return chain_of(out, leaf=path)
        if m.get('start') is None:
            return chain_of(error='lineage_unreadable', detail='分页段 header 缺 ordinal', leaf=path)
        got, err = _find_parent(root, base, m['start'], seen, m['sid'])
        if err:
            return chain_of(error=err, detail='%s ← %s' % (os.path.basename(cur.path), base), leaf=path)
        p = got[0]
        if p in seen:
            return chain_of(error='lineage_cycle', detail='%s' % os.path.basename(p), leaf=path)
        seen.add(p)
        out.insert(0, Segment(*got))
    return chain_of(error='lineage_depth_exceeded', detail='超过 %d 段' % max_depth, leaf=path)


def _find_parent(root, base, start, exclude, session_id):
    """先定位同会话的精确分叉编号，否则按常规会话编号查找。"""
    sid = base.get('thread_id')
    if sid and sid != session_id:
        suffix = f'-{session_id}_{sid}.jsonl'
        forks = [path for path in candidates(root, session_id)
                 if path.endswith(suffix) and _inside(os.path.realpath(path), root)]
        if forks:
            return _parent(forks, dict(base, thread_id=session_id), start, exclude)
    got, err = (_parent(candidates(root, sid), base, start, exclude) if sid else (None, 'lineage_missing_parent'))
    if not err and got:
        return got, err
    if err == 'lineage_bad_offset':
        return None, err  # 有同线程更早的段但边界不合：确定是坏偏移，不是漏看
    return _parent(candidates(root), base, start, exclude)


_CACHE, _CACHE_LOCK = {}, threading.Lock()


def cached(path, root=None, ttl=2.0):
    """链缓存：TTL 内只 stat 各段（追加内容/删段立刻反映），过期才重扫目录（新 fork ≤ ttl 被发现）。"""
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(path)
    if hit and now - hit[0] < hit[4]:
        fresh = [(p, _stat(p)) for p in hit[2]]
        if all(st is not None for _, st in fresh):
            return _restat(hit[1], fresh)
    chain = resolve(path, root)
    if not chain.path:
        chain = chain_of(chain, error=chain.error, detail=chain.detail, leaf=path)
    segs = [s.path for s in chain] or [path]
    with _CACHE_LOCK:
        if len(_CACHE) >= 32:
            _CACHE.clear()
        _CACHE[path] = (now, chain, segs, tuple((p, _stat(p)) for p in segs), ttl)
    return chain


def _restat(chain, fresh):
    """用新 stat 更新链各段大小（不扫目录）：父段变小即边界不合法，不靠丢行蒙混。
    出错时必带链尾 path（快照与 token 靠它，缺了会串会话）。"""
    out = []
    for seg, (path, st) in zip(chain, fresh):
        if st[1] < seg.end:
            return chain_of(error='lineage_bad_offset', detail='%s 变短' % os.path.basename(path), leaf=chain.path)
        end = st[1] if seg is chain[-1] else seg.end
        out.append(Segment(path, seg.start, end, st[0], st[1]))
    return chain_of(out, error=chain.error, detail=chain.detail, leaf=chain.path)
