"""构造脱敏的最小 Codex 分页 rollout 段：写行时自动维护顶层 ordinal 与物理偏移。

只用于 lineage / 读取层测试，不复制任何真实日志。
"""
import json
import os
from pathlib import Path

TS = "2026-11-15T00:00:00.000Z"


class Segment:
    """一段 rollout：path / start ordinal / 已写字节数 / 各行起始偏移。"""

    def __init__(self, path, sid, start):
        self.path, self.sid, self.start = Path(path), sid, start
        self.ordinal = start
        self.size = 0
        self._offsets = []
        self.rows = []  # [(ordinal, 起始偏移, 整行 bytes)]

    def line(self, obj):
        """写一行（自动补 timestamp/ordinal），返回该行起始物理偏移。"""
        data = (json.dumps({"timestamp": TS, "ordinal": self.ordinal, **obj}, ensure_ascii=False) + "\n").encode()
        off = self.size
        with self.path.open("ab") as f:
            f.write(data)
        self.size += len(data)
        self.ordinal += 1
        self._offsets.append(off)
        self.rows.append((self.ordinal - 1, off, data))
        return off

    def message(self, role, text):
        """写一条对话消息行，返回起始偏移。"""
        kind = "input_text" if role == "user" else "output_text"
        return self.line({"type": "response_item", "payload": {"type": "message", "role": role,
                                                              "content": [{"type": kind, "text": text}]}})

    def turns(self, *texts):
        """按 user/assistant 交替写多条消息。"""
        for i, text in enumerate(texts):
            self.message("user" if i % 2 == 0 else "assistant", text)
        return self

    def offset_of(self, ordinal):
        """某 ordinal 行的起始字节偏移。"""
        return self._offsets[ordinal - self.start]

    def touch(self, mtime):
        os.utime(self.path, (mtime, mtime))
        return self


def segment(root, name, sid, start=0, thread=None, base=None, mtime=None):
    """开工一段（先写 session_meta）；base=(end_ordinal_exclusive, end_byte_offset) 即分页段。"""
    seg = Segment(Path(root) / "2026" / "11" / "15" / name, sid, start)
    seg.path.parent.mkdir(parents=True, exist_ok=True)
    if base is not None:
        text = header_line(sid, start, base[0], base[1], **(({"thread_id": thread}) if thread else {}))
    else:
        text = json.dumps({"timestamp": TS, "ordinal": start, "type": "session_meta",
                           "payload": {"id": sid, "session_id": sid, "cli_version": "0.169.0"}},
                          ensure_ascii=False, sort_keys=True) + "\n"
    seg.path.write_text(text)
    seg.size, seg.ordinal = len(text.encode()), start + 1
    seg._offsets.append(0)
    seg.rows.append((start, 0, text.encode()))
    return seg.touch(mtime) if mtime is not None else seg


def header_of(path):
    """该文件当前的首行（做定宽改写时的 old）。"""
    return Path(path).read_text().splitlines(True)[0]


def lineage(root, depth, sid, *, prefix="rollout", per_seg=2, tail=0, mtime0=1000):
    """造 depth 段的分页链，返回 (段列表, 链尾文件 path)。

    第 i 段继承上一段的「分叉点」；分叉点之后父段还能有自己的尾巴行（tail 条，真实场景是
    turn_aborted 收尾），这些行不属于新链；mtime 越往后越新，与真实写入顺序一致。
    """
    segs, point = [], None
    for i in range(depth):
        seg = segment(root, "%s-%02d-%s.jsonl" % (prefix, i, sid), sid,
                      start=0 if point is None else point[0], base=point)
        seg.turns(*["段%d 第%d 条" % (i, n) for n in range(per_seg)])
        point = (seg.ordinal, seg.size)
        if i < depth - 1 and tail:
            seg.turns(*["段%d 分叉后旧尾巴%d" % (i, n) for n in range(1, tail + 1)])
        segs.append(seg.touch(mtime0 + i))
    return segs, segs[-1].path


WIDTH = 20


def header_line(sid, ordinal=0, count=None, offset=None, **payload):
    """定宽 header：count/offset 用空格补齐到固定宽度，二次改写不会移动后续行的偏移。"""
    body = {"id": sid, "session_id": sid, "cli_version": "0.169.0"}
    if count is not None:
        body.update(history_mode="paginated",
                    history_base={"thread_id": payload.pop("thread_id", sid),
                                  "end_ordinal_exclusive": count, "end_byte_offset": offset})
    body.update(payload)
    text = json.dumps({"timestamp": TS, "ordinal": ordinal, "type": "session_meta", "payload": body},
                      ensure_ascii=False, sort_keys=True)
    if count is not None:
        text = text.replace('"end_ordinal_exclusive": %s' % count, '"end_ordinal_exclusive": %*s' % (WIDTH, count))
        text = text.replace('"end_byte_offset": %s' % offset, '"end_byte_offset": %*s' % (WIDTH, offset))
    return text + "\n"


def raw(root, name, lines):
    """按给定文本行原样写一个 rollout（放在 YYYY/MM/DD 目录下），返回 path。"""
    path = Path(root) / "2026" / "11" / "15" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines))
    return path


def message_lines(start, *texts):
    """不带 header 的消息行（ordinal 从 start 起），返回文本行列表。"""
    out, ordinal = [], start
    for i, text in enumerate(texts):
        role = "user" if i % 2 == 0 else "assistant"
        kind = "input_text" if role == "user" else "output_text"
        out.append(json.dumps({"timestamp": TS, "ordinal": ordinal, "type": "response_item",
                               "payload": {"type": "message", "role": role,
                                           "content": [{"type": kind, "text": text}]}}, ensure_ascii=False) + "\n")
        ordinal += 1
    return out


def rewrite(path, old, new):
    """同宽度替换（不移动偏移）。"""
    data = path.read_text()
    assert len(old) == len(new) and old in data, (old, new)
    path.write_text(data.replace(old, new))
    return path
