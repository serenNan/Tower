"""常驻台标识解析：只认 -数字 后缀唯一命中，且必须回查实际身份。"""
import re

# 名字随换代变的台；其余台继续按精确名定位。
DAILY_DESK = 'herdr-daily-desk'
MOVING_IDENTIFIERS = frozenset({"herdr-module-subset", DAILY_DESK})


def identifier_pattern(identifier):
    """台账里会换代的名字才给模式，其他名字仍按精确名。"""
    return (re.compile(re.escape(identifier) + r"(?:-\d+)?")
            if identifier in MOVING_IDENTIFIERS else None)


def resolve(system, identifier):
    """标识 → 唯一实际名；裸名与数字名同时存在即视为歧义。"""
    pattern = identifier_pattern(identifier)
    if pattern is None:
        return system.agent(identifier)
    claude = [a for a in system.call("agent", "list")["agents"]
              if isinstance(a, dict) and a.get("agent") == "claude"]
    candidates = sorted(a["name"] for a in claude
                        if isinstance(a.get("name"), str)
                        and pattern.fullmatch(a["name"]))
    if len(candidates) == 1:
        # 列表阶段的名字只当线索，实际身份必须回查确认。
        return system.agent(candidates[0])
    missing = sum(1 for a in claude if not isinstance(a.get("name"), str))
    if not candidates:
        raise ValueError(f"标识 {identifier} 未匹配（0 个 claude，{missing} 个缺 name）")
    raise ValueError(f"标识 {identifier} 命中多个（{', '.join(candidates)}）")
