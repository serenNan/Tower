"""GUI 单写者策略；worker 只读。状态和日志集中在工具目录。"""
import json
import os
import tempfile
import time
from pathlib import Path
from .locking import FileLock
from . import lifetime

DEFAULT = {"enabled": False, "cpu_percent": 20, "memory_mb": 2048,
           "stop_generation": 0, "revision": 0, "gui_instance_id": "",
           "boot_id": "", "heartbeat_seq": 0, "heartbeat_tick": 0,
           "manual_off_at": 0, "enable_source": "manual"}
GRANT_HOSTS = ("claude", "codex", "board")  # board：Tower 看板上用户点的按钮
GRANT_TTL = 300
TRANSPORT_MARGIN = 5
TOOL_ROOT = Path("D:/Tools/AI-Tools/remote_test")
SOURCE_ROOT = Path("D:/Projects/Tower-remote-test")
CPU_PRESETS = (20, 50, 80)


def validate(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULT):
        raise ValueError("策略字段不完整")
    if type(value["enabled"]) is not bool:
        raise ValueError("enabled 必须是布尔值")
    for key, low, high in [("cpu_percent", 1, 100), ("memory_mb", 128, 4096),
                           ("stop_generation", 0, 2**53), ("revision", 0, 2**53),
                           ("heartbeat_seq", 0, 2**53)]:
        if type(value[key]) is not int or not low <= value[key] <= high:
            raise ValueError(f"无效策略字段: {key}")
    if value["memory_mb"] != 2048 or not isinstance(value["heartbeat_tick"], (int, float)):
        raise ValueError("内存固定 2 GiB 或心跳无效")
    if not all(isinstance(value[k], str) for k in ("gui_instance_id", "boot_id")):
        raise ValueError("心跳身份无效")
    if (isinstance(value["manual_off_at"], bool) or not isinstance(value["manual_off_at"], (int, float))
            or value["manual_off_at"] < 0 or value["enable_source"] not in ("manual", "remote")):
        raise ValueError("手动关闭时刻或开启来源无效")
    return value


def sharing_retry(operation):
    for attempt in range(5):
        try:
            return operation()
        except PermissionError:
            if attempt==4:
                raise
            time.sleep(.01*(attempt+1))


def read(root=TOOL_ROOT):
    try:
        raw=sharing_retry(lambda:(Path(root)/"policy.json").read_text("utf-8"))
        value=json.loads(raw)
        legacy={"enabled","cpu_percent","memory_mb","stop_generation"}
        if isinstance(value,dict) and set(value)==legacy:
            # 精确旧schema才迁移，先验证原字段，再强制关闭；只读不写盘。
            value=validate({**DEFAULT,**value})
            value["enabled"]=False
        elif isinstance(value,dict) and set(value)==set(DEFAULT)-{"manual_off_at","enable_source"}:
            value={**DEFAULT,**value}  # 现装机 9 字段：只在内存补默认值，不写盘、不动额度
        return validate(value)
    except FileNotFoundError:
        return DEFAULT.copy()
    except (json.JSONDecodeError,UnicodeError) as exc:
        raise ValueError("策略损坏，已拒绝运行") from exc


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.stem + "-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, separators=(',',':'))
            f.flush()
            os.fsync(f.fileno())
        sharing_retry(lambda:os.replace(temp,path))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def update(root=TOOL_ROOT, *, stop=False, expected_generation=None, **changes):
    if set(changes) - {"enabled", "cpu_percent", "memory_mb"}:
        raise ValueError("GUI 不拥有取消代次或心跳字段")
    with FileLock(Path(root) / "policy.lock"):
        current = read(root)
        value = {**current, **changes}
        if expected_generation is not None and expected_generation != current["stop_generation"]:
            value["enabled"] = False
        if stop:
            value.update(enabled=False, stop_generation=value["stop_generation"] + 1)
        if current["enabled"] and not value["enabled"] or stop:
            value["manual_off_at"] = time.time()  # 手动关闭时刻（墙钟秒），远程置位据此判断授权是否过时
        if value["enabled"] and not current["enabled"]:
            value["enable_source"] = "manual"
        value["revision"] += 1
        write_json(Path(root) / "policy.json", validate(value))
        return value


def apply_remote_enable(root=TOOL_ROOT, *, grant_age, host, sha, boot=None, tick=None, now=None):
    """仅供经授权的远程置位：不伪造心跳，GUI 不在或手动关更晚都拒绝；不改额度。

    授权时刻用「Mac 传来的年龄」换算成本机墙钟，避开两台机器时钟差。
    """
    def refuse(code, reason):
        write_action(Path(root) / "actions.jsonl", {"action": "remote_enable", "at": time.time(),
                     "ok": False, "code": code, "host": str(host)[:16], "sha": str(sha)[:12]})
        return {"ok": False, "code": code, "reason": reason, "enabled": False}
    if (host not in GRANT_HOSTS or isinstance(grant_age, bool) or not isinstance(grant_age, (int, float))
            or not 0 <= grant_age <= GRANT_TTL or not isinstance(sha, str) or len(sha) != 64
            or any(c not in "0123456789abcdef" for c in sha)):
        return refuse("invalid_grant", "授权参数无效或已过期")
    now = time.time() if now is None else now
    with FileLock(Path(root) / "policy.lock"):
        value = read(root)
        if not gui_alive(value, boot=boot, tick=tick):
            return refuse("gui_required", "Windows 上的分担窗口没在跑：请先打开「为 Mac 分担测试」窗口（可最小化，别关闭）。")
        if value["manual_off_at"] > now - (grant_age + TRANSPORT_MARGIN):  # 扣传输延迟，偏保守
            return refuse("manual_off_wins", "你在 Windows 上手动关过，比这次授权更新：请重新说口令。")
        if not value["enabled"]:
            value.update(enabled=True, enable_source="remote", revision=value["revision"] + 1)
            write_json(Path(root) / "policy.json", validate(value))
        write_action(Path(root) / "actions.jsonl", {"action": "remote_enable", "at": time.time(), "ok": True,
                     "code": "enabled", "host": host, "sha": sha[:12], "cpu_percent": value["cpu_percent"]})
        return {"ok": True, "code": "enabled", "enabled": True, "cpu_percent": value["cpu_percent"],
                "enable_source": value["enable_source"]}


def heartbeat(root, instance, *, boot=None, tick=None, restart=False):
    with FileLock(Path(root) / "policy.lock"):
        value = read(root)
        if restart or value["gui_instance_id"] != instance:
            value.update(enabled=False, gui_instance_id=instance, enable_source="manual")
        value.update(boot_id=boot or lifetime.boot_id(),
                     heartbeat_tick=lifetime.tick() if tick is None else tick,
                     heartbeat_seq=value["heartbeat_seq"] + 1,
                     revision=value["revision"] + 1)
        write_json(Path(root) / "policy.json", validate(value))
        return value


def gui_alive(value, *, boot=None, tick=None):
    now = lifetime.tick() if tick is None else tick
    return (value["boot_id"] == (boot or lifetime.boot_id()) and
            bool(value["gui_instance_id"]) and 0 <= now - value["heartbeat_tick"] <= 5)


def active(root=TOOL_ROOT):
    try:
        return json.loads((Path(root) / "active.json").read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def stop(root=TOOL_ROOT, *, reason="", wait=5.0):
    """关闭接单并递增取消代次，等在途 worker（≤0.25 秒轮询）终止进程树，落一条动作记录。"""
    before = active(root)
    value = update(root, stop=True)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and _active_for_status(root, active(root)):
        time.sleep(0.1)
    remaining = _active_for_status(root, active(root))
    record = {"at": time.time(), "action": "stop", "reason": str(reason),
              "stop_generation": value["stop_generation"],
              "was_active": before, "still_active": remaining}
    write_action(Path(root) / "actions.jsonl", record)
    stopped = remaining is None
    return {"stopped": stopped, "code": "stopped" if stopped else "stop_requested", "enabled": False,
            "stop_generation": value["stop_generation"], "was_active": before,
            "active": remaining, "reason": str(reason),
            "hint": ("接单已关闭，当前任务已确认停止；重新派活需用户在 Windows 窗口重新勾选允许接单。"
                     if stopped else "接单已关闭，已请求终止但任务仍在收尾；先查 status 确认 active 为空。")}


def actions(root=TOOL_ROOT, limit=10):
    """最近的动作记录（停止、运行），供 Mac 侧核对行为。"""
    try:
        lines = (Path(root) / "actions.jsonl").read_text("utf-8").splitlines()
    except FileNotFoundError:
        return []
    recent = []
    for line in lines[-limit:]:
        try:
            recent.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return recent


def write_action(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def status(root=TOOL_ROOT):
    value = read(root)
    active_state = _active_for_status(root, active(root), probe_starting=False)
    return {**value, "active": active_state, "max_parallel": 1,
            "tool_root": str(root), "cpu_is_upper_bound": True}


def _active_for_status(root, active_state, *, probe_starting=True):
    if os.name != "nt":
        return active_state
    if active_state is None and not probe_starting:
        return None
    if not hasattr(root, "mkdir"):
        root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    from .runner import SingleRun
    try:
        with SingleRun(root):
            return None  # worker 已退出，旧 active.json 不阻止下一次派活
    except ValueError:
        return active_state or {"test": "启动中", "pid": None}
