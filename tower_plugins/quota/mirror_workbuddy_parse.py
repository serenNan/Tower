"""mirror_workbuddy_quota 的纯解析层：Magpie 额度 JSON -> 条目/合计，不做 I/O、不持缓存。

规则（readAt 必填、amount 缺 key 按 0、未来时间拒绝、同 provider 多账号各自成条等）见
mirror_workbuddy_quota 顶部说明。
"""
import math
import re
from datetime import datetime, timezone

PROVIDERS = ("workbuddy-ai", "workbuddy")  # 国际版 / 国内版（copilot.tencent.com），两者额度都算进来
FUTURE = 60
# WorkBuddy 插件对真掉登录的号给的说法。只认这三种：一时续不上（renewing it failed）开头结尾都一样，但号还登着，不能跳过
SIGNED_OUT = re.compile(r"refused this account's sign-in .*(refused the refresh token too|its refresh token has ended|there is no refresh token)", re.I | re.S)


def _valid(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)


def _epoch(text):
    """RFC3339 -> 秒；非法返回 None。"""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _iso(ts):
    """epoch 秒 -> ISO-8601 字符串（UTC，Z 结尾）；非法返回 None。"""
    if not _valid(ts):
        return None
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        return None


def _window(w):
    """单个 credits 窗口 -> (total, remaining, amount)；坏数据返回 None。"""
    if not isinstance(w, dict) or w.get("unit") != "credits":
        return None
    if "limit" not in w or not _valid(w["limit"]) or w["limit"] < 0:
        return None
    amount = w["amount"] if "amount" in w else 0
    if not _valid(amount) or amount < 0 or amount > w["limit"]:
        return None
    return w["limit"], w["limit"] - amount, amount


def _source_time(row, now):
    """readAt 必填；asOf 若存在也必须合法。每项都按同一 now 判未来，越界返回 None。"""
    read_at = _epoch(row.get("readAt"))
    if read_at is None:
        return None
    as_of = row.get("asOf")
    if as_of is not None:
        as_of = _epoch(as_of)
        if as_of is None:
            return None
    times = [read_at] if as_of is None else [read_at, as_of]
    for t in times:
        if t > now + FUTURE:
            return None
    return min(times)


def _signed_out(row):
    return isinstance(row.get("error"), str) and bool(SIGNED_OUT.search(row["error"]))


def _one(row, now):
    """单个账号行 -> 条目；坏数据/时间不可证返回 None。"""
    if row.get("error") or row.get("readDeferred"):
        return None
    read_at = _source_time(row, now)
    if read_at is None:
        return None
    wins = row.get("windows")
    if not isinstance(wins, list):
        return None
    credits = [x for x in wins if isinstance(x, dict) and x.get("unit") == "credits"]
    if len(credits) != 1:
        return None
    parsed = _window(credits[0])
    if parsed is None:
        return None
    total, remaining, amount = parsed
    expiring = credits[0].get("runsOut")
    return {"account": row.get("user") or "", "provider": row.get("provider") or "",
            "total": total, "remaining": remaining, "used": amount,
            "unit": "credits", "read_at": _iso(read_at),
            "reset_at": _iso(_epoch(credits[0].get("resetsAt"))),
            "expires_at": _iso(_epoch(credits[0].get("runsOutAt"))),
            "expiring_credits": expiring if _valid(expiring) and expiring >= 0 else None,
            "read_at_s": read_at}


def _parse(data, now):
    """合成 JSON -> {"accounts": [...], "total":…}；None = 未知/坏数据，其余 reason 字符串 = 失败原因。

    只认 PROVIDERS 里的 provider（国际版 workbuddy-ai 和国内版 workbuddy）；同 provider 多账号各自成条，
    合计剩余/总量给各账号之和。掉登录的号本来就没有额度可读，跳过，登着几个算几个（页面另写掉了几个）；
    其余账号任一坏数据就整体 parse_failed，不悄悄丢掉一个号。
    """
    if not isinstance(data, dict) or data.get("readDeferred") or data.get("error"):
        return None
    rows = data.get("data")
    if not isinstance(rows, list):
        return None
    rows = [r for r in rows if isinstance(r, dict) and r.get("provider") in PROVIDERS and not _signed_out(r)]
    if not rows:
        return None
    items = []
    for row in rows:
        item = _one(row, now)
        if item is None:
            return "parse_failed"
        items.append(item)
    total = sum(i["total"] for i in items)
    remaining = sum(i["remaining"] for i in items)
    used = sum(i["used"] for i in items)
    read_at = min(i["read_at_s"] for i in items)
    accounts = sorted(({"account": i["account"], "provider": i["provider"],
                        "remaining": i["remaining"], "total": i["total"],
                        "used": i["used"], "reset_at": i["reset_at"], "expires_at": i["expires_at"],
                        "expiring_credits": i["expiring_credits"]} for i in items),
                      key=lambda a: (-a["total"], a["account"]))
    return {"accounts": accounts, "total": total, "remaining": remaining, "used": used, "unit": "credits",
            "read_at": _iso(read_at), "read_at_s": read_at,
            "reset_at": min((i["reset_at"] for i in items if i["reset_at"]), default=None),
            "expires_at": min((i["expires_at"] for i in items if i["expires_at"]), default=None),
            "expiring_credits": sum(i["expiring_credits"] for i in items if _valid(i["expiring_credits"])) or None,
            "reason": "ok"}
