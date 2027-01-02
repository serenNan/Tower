"""脚本侧任务编号契约：数字（工作）与字母（个人）编号标准化、归属与排序。"""
import re


def normalize(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str):
        if re.fullmatch(r"[1-9][0-9]*", value):
            return int(value)
        if re.fullmatch(r"[A-Za-z]+", value):
            return value.upper()
    raise ValueError("任务编号须是正整数或字母")


def hub_of(task):
    value = task.get("hub")
    return value if value in ("work", "personal") else ("personal" if task.get("space") in ("w3J", "w3R", "w3N") else "work")


def sort_key(value):
    value = normalize(value)
    return (0, value) if type(value) is int else (1, len(value), value)


def matches(task, value):
    value = normalize(value)
    return task.get("id") == value and hub_of(task) == ("work" if type(value) is int else "personal")
