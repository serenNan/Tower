"""auto_notify 的读取端：从 Claude transcript 里取最后一条 assistant 正文（Stop hook 只给 transcript_path）。"""
import json
from pathlib import Path


def text_of(message):
    """从 assistant message 里拼出文本块。"""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "\n".join(parts)


def last_assistant_text(transcript):
    """Claude Stop hook 只给 transcript_path：取最后一条 assistant 正文；读不到返回空串。

    先读尾部 256KB；取不到（单条超长被截断）就从更靠前的位置扩读，最多翻到整文件。
    """
    if not transcript:
        return ""
    path = Path(transcript)
    if not path.is_file():
        return ""
    import io
    try:
        size = path.stat().st_size
    except OSError:
        return ""
    window = 256_000
    while True:
        try:
            with path.open("rb") as fh:
                fh.seek(max(0, size - window))
                chunk = fh.read().decode("utf-8", "replace")
        except OSError:
            return ""
        last = ""
        for raw in io.StringIO(chunk):
            try:
                row = json.loads(raw)
            except ValueError:
                continue  # 首行可能被截断
            if row.get("type") != "assistant":
                continue
            text = text_of(row.get("message")).strip()
            if text:
                last = text
        if last or window >= size:
            return last
        window *= 2
