"""会话投递身份：确认「还是这个会话」用，跟 mirror_send_receipts.identity 同式（tests/test_mirror_steward_view.py 钉住两边相等）。"""
import hashlib


def identity(row):
    return hashlib.sha256("\0".join(str(row.get(k) or "") for k in ("id", "sid", "agent", "terminal_id")).encode()).hexdigest()
