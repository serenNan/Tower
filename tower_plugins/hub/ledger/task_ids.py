"""任务编号的类型、归属和排序；不读写台账。"""
import re

PERSONAL_SPACES = frozenset(("w3J", "w3R", "w3N"))


def parse_id(value):
    if type(value) not in (int, str):
        raise ValueError("任务编号须是正整数或字母")
    value = str(value)
    if re.fullmatch(r"[1-9][0-9]*", value):
        return int(value)
    if re.fullmatch(r"[A-Za-z]+", value):
        return value.upper()
    raise ValueError(f"无效任务编号: {value!r}")


def effective_hub(task):
    hub = task.get("hub")
    if hub in ("work", "personal"):
        return hub
    return "personal" if task.get("space") in PERSONAL_SPACES else "work"


def id_hub(value):
    return "work" if isinstance(parse_id(value), int) else "personal"


def letter_id(number):
    out = ""
    while number:
        number, digit = divmod(number - 1, 26)
        out = chr(65 + digit) + out
    return out


def id_order(value):
    value = parse_id(value)
    if isinstance(value, int):
        return (0, value)
    order = 0
    for char in value:
        order = order * 26 + ord(char) - 64
    return (1, order)


def task_order(task):
    return (0 if effective_hub(task) == "work" else 1, id_order(task["id"]))


def matches(task, value):
    value = parse_id(value)
    return effective_hub(task) == id_hub(value) and parse_id(task["id"]) == value


def free_id(data, hub):
    used = {parse_id(t["id"]) for t in data["tasks"]
            if t.get("state") != "closed" and effective_hub(t) == hub}
    number = 1
    candidate = lambda n: n if hub == "work" else letter_id(n)
    while candidate(number) in used:
        number += 1
    return candidate(number)
