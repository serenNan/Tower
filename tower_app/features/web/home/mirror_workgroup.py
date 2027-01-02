"""mirror_workgroup.py — 工作线类别与旧台账归类回落。
cat 取 company/fix/general；旧台账没有 cat 时：公司写「通用」归 general，标题带 8 位以上单号归 fix，其余有公司的归 company。"""
import re

GENERAL = "通用"
CATS = ("company", "fix", "general")


def task_info(task):
    """台账一条 -> (company, cat)；cat 缺失或非法时按旧线规则推断，没有公司则 cat 为空。"""
    company = (task.get("company") or "").strip()
    cat = task.get("cat")
    if cat not in CATS:
        if company == GENERAL:
            cat = "general"
        elif re.search(r"\d{8,}", task.get("title") or ""):
            cat = "fix"
        else:
            cat = "company" if company else ""
    return company, cat
