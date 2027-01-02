#!/usr/bin/env python3
"""每日常驻台交接重启。默认 live；--dry-run 只读，launchd 安装另行授权。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import argparse
import json
import shlex
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from tower_app import local_config
from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.features.sessions.resident.resident_restart_identity import identifier_pattern
from tower_app.features.sessions.resident.resident_restart_runtime import IDLE_STATES, System, handoff_error, pending_items


def desk_config(name):
    return plugins.ask("resident.mcp_config", name, off=True)


def managed_config(value, *, daily):
    return plugins.ask("resident.mcp_managed", value, daily, default=False, off=True)

# 名称是跨 pane 换代的身份；旧 pane 只作诊断，不作为操作目标。
# 第 2 列是「标识」：会换代的台写稳定标识（如 herdr-module-subset），
# 一律先列清单按裸名或 -数字 后缀唯一匹配并回查；其余台写精确名直取。
# 末两项为模型、档位；档位 None 表示沿用原启动参数里的 --effort。
# 有哪几台因机器而异，写在本机 .local/residents.json（样例见 tower.env.example），没有就什么都不重启。
RESIDENTS = ()


def residents():
    """-> 要重启的台；文件写坏了照常报错，不当成没配。"""
    if RESIDENTS:
        return RESIDENTS
    file = Path(os.environ.get("TOWER_RESIDENTS_FILE") or local_config.env_file().with_name("residents.json"))
    try:
        rows = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except ValueError as error:
        raise ValueError(f"{file} 读不懂：{error}") from error
    if not isinstance(rows, list) or not all(isinstance(row, list) and len(row) == 5 and all(isinstance(one, str) and one for one in row[:4])
                                             and (row[4] is None or isinstance(row[4], str)) for row in rows):
        raise ValueError(f"{file} 每行要写 [名称, 标识, 窗号, 模型, 档位]")
    return tuple(map(tuple, rows))


VALUE_FLAGS = {"--effort", "--settings", "--worktree", "-w", "--name", "-n",
               "--permission-mode", "--allowedTools", "--disallowedTools",
               "--mcp-config", "--channels", "--add-dir", "--agent"}
# 空闲窗口：真实活动（用户/助手/工具）在这么久之内就跳过，摘要写入不算。
IDLE_WINDOW = 300
# 等接管书写完的上限（秒）与轮询间隔；轮次上限与它配套，两者谁先到都收工。
HANDOFF_TIMEOUT = 600
HANDOFF_POLL = 2
# 新会话重建定时任务后重列清单的等待上限（秒）与轮询间隔。
REBUILD_TIMEOUT = 300
REBUILD_GAP = 2.0
BOOL_FLAGS = {"--dangerously-skip-permissions", "--allow-dangerously-skip-permissions",
              "--disable-slash-commands", "--strict-mcp-config"}


def start_command(data, model="sonnet", effort=None, label=None):
    """拒绝未知启动形态；给 label 时用且仅用它作新会话的 -n 名称。"""
    original = iter(data["process"]["argv"][1:])
    agent = data["agent"]
    config = desk_config(agent['name'])
    args = []
    for token in original:
        flag, equals, _ = token.partition("=")
        if flag in {"--continue", "-c", "--fork-session"}:
            continue
        if flag in {"--resume", "-r", "--session-id", "--model"} | VALUE_FLAGS:
            try:
                value = token.split("=", 1)[1] if equals else next(original)
            except StopIteration as error:
                raise ValueError("启动选项缺少值") from error
            if not value or value.startswith("--"):
                raise ValueError("启动选项值不明确")
            if flag in {"--name", "-n"} and label:
                continue
            if flag == '--mcp-config' and managed_config(value, daily=config is not None):
                continue
            if flag in VALUE_FLAGS and not (flag == "--effort" and effort):
                args.extend([flag, value])
        elif token in BOOL_FLAGS:
            args.append(token)
        else:
            raise ValueError(f"无法安全保留启动参数 {flag if flag.startswith('-') else '旧 prompt'}")
    if config:
        args.extend(['--mcp-config', config])
    return ["herdr", "agent", "start", agent["name"], "--kind", "claude",
            "--pane", agent["pane_id"], "--", *args,
            *(["-n", label] if label else []), "--model", model,
            *(["--effort", effort] if effort else [])]


def skip_reason(data, now, check_transcript=True):
    if data["agent"]["agent_status"] not in IDLE_STATES:
        return f"herdr 状态 {data['agent']['agent_status']} 非空闲（需 idle/done）"
    if not check_transcript:
        return ""
    # 五分钟窗口按「真实活动」算：系统摘要会一直写文件，用 mtime 会永久判忙。
    # 读不清（缺字段/取不到活动时间）一律跳过，不假设台空闲。
    active = data.get("active", ...)
    if active is ...:
        active = data.get("modified")
    if not isinstance(active, (int, float)) or isinstance(active, bool):
        return "transcript 活动时间读不清（先不动这台）"
    if now - active <= IDLE_WINDOW:
        return "transcript 最近五分钟有真实写入"
    return ""


def same_session(before, after):
    return all(before["agent"][key] == after["agent"][key]
               for key in ("name", "pane_id", "agent_session", "cwd")) and (
        before["process"]["pid"] == after["process"]["pid"])


def merge_pending(before, after):
    return list(dict.fromkeys([*before, *after]))


def request_handoff(system, resident, data, handoff):
    """发交接请求：先复核会话身份和空闲，再把待拍事项带给常驻台；返回 (写前 stamp, 待拍列表)。"""
    previous = system.stamp(handoff)
    # 发交接前再检查，防止扫描其他常驻台期间本台开始忙。
    current = system.snapshot(resident)
    if not same_session(data, current):
        raise ValueError("交接前会话身份变化")
    reason = skip_reason(current, system.time())
    if reason:
        raise ValueError(reason)
    pending = merge_pending(pending_items(data["board"]), pending_items(current["board"]))
    text = "\n".join(pending) or "无"
    # 用回查过的实际名发提示：台账里可能是会换代的标识。
    system.prompt(current["agent"]["name"], f"请把在办事项、等谁、今天要做的覆盖写进 {handoff}，"
                  "不超过 4000 字符（含路径和 sha），写指针不抄内容，用户授权原话照抄。"
                  "必须有「## 待拍事项」段，把当前 AWAITING 原样逐条抄进去，无则写「无」。"
                  "还必须有「## 定时任务」段：逐条列出你这个会话当前挂的定时任务，"
                  "每条一行、写全「- 时间规则（时区）· 执行内容 · 身份」"
                  "（时间规则只认「每天 HH:MM」和「每 N 分钟」，时区写 IANA 名如 Asia/Shanghai）；"
                  "一条都没有也要写「无」，不许省略这一段或留空。"
                  f"当前 AWAITING：\n{text}\n完成后回到待命。")
    return previous, pending


def restart_one(system, resident, data):
    # 台账第 2 列可能是会换代的标识；实际名称一律取回查后的 agent。
    label, _, _, model, effort = resident
    handoff = system.root / ".local/handoff" / f"{label}-接管.md"
    previous, pending = request_handoff(system, resident, data, handoff)
    # 下限是本次运行起点：台可能不重写（内容没变），此时 mtime 不变，只要
    # 那份书不早于本次运行就认；更旧的隔夜书不认，仍须它真写一次。
    floor = getattr(system, "started_ns", None)
    if not isinstance(floor, int):
        floor = None
    deadline = system.monotonic() + HANDOFF_TIMEOUT
    # 只信时钟会被停走的模拟时钟拖死：同时限轮次上限。
    for _ in range(int(HANDOFF_TIMEOUT / HANDOFF_POLL) + 1):
        if system.monotonic() >= deadline:
            break
        current = system.snapshot(resident)
        if not same_session(data, current):
            raise ValueError("交接中会话身份变化")
        current_stamp = system.stamp(handoff)
        # 只比 mtime：内容大小变化不算重写，避免别的进程动文件就放行。
        # 原来没有文件、现在有了，也算重写。
        rewritten = bool(current_stamp) and (
            previous is None or current_stamp[0] != previous[0])
        # 台在收到交接提示之后又写过一次（或本来就在这之后写的），也算交班。
        after_floor = (current_stamp is not None and floor is not None
                       and current_stamp[0] >= floor)
        if rewritten or after_floor:
            if not system.valid_handoff(handoff):
                content = handoff.read_text(encoding="utf-8")
                raise ValueError(handoff_error(content))
            # 清单读不懂就别关旧会话：关掉之后没人再列得出它挂的任务。
            declared = declared_tasks(system, handoff)
            reason = skip_reason(current, system.time(), check_transcript=False)
            if not reason:
                pending = merge_pending(pending, pending_items(current["board"]))
                # 本次交接会更新 transcript，不能再套用五分钟门槛。
                system.exit_session(current, handoff)
                system.start(start_command(data, model, effort, label))
                fresh = system.verify_started(data)
                return take_over(system, fresh, label, handoff, pending, declared)
        system.sleep(2)
    stale = "（接管书早于本次启动，需台重写）" if floor is not None else ""
    raise TimeoutError(
        f"交接超时十分钟（需接管文件更新且 herdr 为 idle/done）{stale}")


def declared_tasks(system, handoff):
    """交接书写明的定时任务清单；读不到就抛 ValueError（不猜、不当成空）。"""
    from tower_app.features.sessions.resident import resident_restart_tasks as tasks
    return tasks.from_handoff(handoff)


def after_path(handoff):
    """新会话重建后重列清单落盘的地方（与交接书同目录，便于人工复核）。"""
    handoff = Path(handoff)
    return handoff.with_name(handoff.stem + "-定时任务.md")


def listing_hint():
    return "用你的定时任务工具列，或 `ls ~/.claude/scheduled-tasks` 看这一代会话的清单"


def take_over(system, fresh, label, handoff, pending, declared=None):
    """新会话接手：先全量重列现有定时任务，再按交接书补缺去重，最后重列全量核实。

    返回 '' 表示交接完成；非空字符串是给人看的待跟进结果（不静默失败）。
    定时任务这一轮无论有没有待拍事项都要核：空待拍不等于空定时任务。
    """
    from tower_app.features.sessions.resident import resident_restart_tasks as tasks
    text = "\n".join(pending) or "无"
    try:
        if declared is None:
            declared = declared_tasks(system, handoff)
    except ValueError as error:
        return f"交接书的定时任务清单读不了，没法核对重建：{error}"
    rebuilt = after_path(handoff)
    try:
        if rebuilt.exists():
            rebuilt.unlink()  # 上一代的旧清单不能当成这一代的重列结果
        system.prompt(fresh["name"], f"读 .local/handoff/{label}-接管.md 接手，"
                      "按 AGENTS.md 你的常驻台职责继续。"
                      f"接管文件绝对路径：{handoff}；"
                      f"常驻台职责以 {system.root / 'AGENTS.md'} 为准。"
                      "接手后第一轮结尾按 AWAITING: 格式写出「## 待拍事项」里的待拍事项，"
                      f"原样保留，无则写 AWAITING: 无。重启前待拍事项：\n{text}\n"
                      "然后按下面三步处理定时任务（这一步必做，清单为空也要做）：\n"
                      f"1) 先列出你这个会话当前挂的全部定时任务（{listing_hint()}）；\n"
                      "2) 对着接管书「## 定时任务」逐条比对：缺的按清单原文建，重复的删到只剩一条，"
                      "时间规则、时区、执行内容、身份必须与清单完全一致；\n"
                      "3) 重建完再把全量清单写进 "
                      f"{rebuilt}（同样是「- 时间规则（时区）· 执行内容 · 身份」行格式，"
                      "一条都没有写「无」），让人核对。")
        if pending and not system.verify_awaiting(fresh, pending):
            return "300 秒内未确认新会话首轮结束且至少保留一项原待拍"
        why = verify_rebuilt(system, declared, rebuilt)
    except (OSError, ValueError, TimeoutError) as error:
        return f"新会话定时任务核失败：{error}"
    return why


def verify_rebuilt(system, declared, rebuilt):
    """等新会话把全量清单写出来，对着交接书核：缺失、重复、多出、时区不符都报失败。

    轮询必须有界：按「最多几轮」计数，不只看时钟——模拟时钟不走时，只看 deadline 会死等。
    """
    from tower_app.features.sessions.resident import resident_restart_tasks as tasks
    rounds = max(1, int(REBUILD_TIMEOUT / REBUILD_GAP) + 1)
    raw = ""
    for _ in range(rounds):
        try:
            raw = Path(rebuilt).read_text(encoding="utf-8")
        except (OSError, ValueError):
            raw = ""
        if raw.strip():
            break
        raw = ""
        system.sleep(REBUILD_GAP)
    if not raw.strip():
        return f"新会话没把重列结果写进 {rebuilt}（等满 {REBUILD_TIMEOUT} 秒），定时任务没核成"
    try:
        got = tasks.parse_tasks(raw, where="新会话重列的清单")
    except ValueError as error:
        return f"新会话重列的清单读不懂，没核成：{error}"
    why = tasks.recheck(got, declared)
    if why:
        return f"定时任务重建后与交接书不一致：{why}"
    return ""


def run(system, dry_run=False):
    try:
        desks = residents()
    except (OSError, ValueError) as error:
        if not dry_run:
            system.record("名单", "失败", str(error))
            system.bark("常驻台每日重启", f"名单读不了，一台都没重启：{error}")
        raise
    if not desks:
        print("没配常驻台（.local/residents.json），什么都没做", flush=True)
    for resident in desks:
        label, _, recorded_pane, model, effort = resident
        command = "不可用（未取得可信原参数）"
        pane = f"{recorded_pane}（台账）"
        attempted = False
        try:
            data = system.snapshot(resident)
            pane = data["agent"]["pane_id"]
            command = shlex.join(start_command(data, model, effort, label))
            reason = skip_reason(data, system.time())
            result = "跳过" if reason else "重启"
            if not dry_run and not reason:
                attempted = True
                reason = restart_one(system, resident, data)
                result = "重启成功但待拍未核实" if reason else "已重启"
        except (OSError, ValueError, KeyError, TypeError, TimeoutError) as error:
            result, reason = "失败" if attempted else "跳过", str(error)
        # 只报本轮实测的窗号：台账里的旧号会被别的会话复用，当「任务书位置」印出去是错的。
        line = f"{label} [{pane}] {result}：{reason or '通过安全检查'}"
        print(line, flush=True)
        if dry_run:
            print(f"  启动命令：{command}", flush=True)
        else:
            system.record(label, result, reason or "交接完成，新会话已启动")
            if result != "已重启":
                system.bark("常驻台每日重启", line)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--repo", type=Path, default=Path(os.environ.get(
        "TOWER_ROOT", str(Path.home() / "Projects/Tower"))))
    args = parser.parse_args(argv)
    from tower_app.features.web.core import mirror_features
    if not mirror_features.enabled("hub"):
        return 0
    system = System(args.repo.resolve())
    if args.dry_run:
        run(system, dry_run=True)
    else:
        with system.lock():
            run(system)


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    main()
