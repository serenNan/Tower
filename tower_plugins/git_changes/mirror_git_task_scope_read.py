"""转录区间读取：只按字节偏移读新增部分，不整份重扫、不缓存原文。

`tail(path, offset)` 从 offset 读到文件末尾；offset 为 0 时按冷定位上限只读末尾一段
（超长转录不整份读）。读失败一律返回空串，调用方按无证据处理。
"""
import os

COLD_CAP = 8 * 1024 * 1024


def tail(path, offset, cap=COLD_CAP):
    try:
        size = os.path.getsize(path)
    except OSError:
        return ""
    if offset is None or offset < 0:
        return ""
    start = min(offset, size)
    if start == 0 and size > cap:
        start = size - cap           # 冷定位：只看末尾 cap 字节
    if start >= size:
        return ""
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            data = fh.read(size - start)
    except OSError:
        return ""
    text = data.decode("utf-8", "replace")
    if start and start != offset:
        text = text.split("\n", 1)[1] if "\n" in text else text  # 丢掉被切断的首行
    return text
