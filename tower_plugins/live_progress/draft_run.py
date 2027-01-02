"""draft_run.py — 后台写手的一次运行（Stop hook 脱钩拉起）：
python3 -m tower_app.features.sessions.todo.draft_run <会话id> <transcript路径>
只在该会话是 ds 模式、且有新一轮时调一次 DeepSeek，把面板（清单/现状/下一步）写进 .local/todos/<sid>.json。
同一会话同时只跑一个（独立 .lock）；拿不到锁就写 .dirty 标记，持锁方跑完看到标记再跑一次，不丢最后一轮。
游标带上末条回复长度，Stop 时回复还没落盘就等几秒再读一次，补落了就补写。失败静默、记一行日志、保留上一版、不推进游标，下一轮再试。
全程不抛异常、不打印。"""
import fcntl
import os
import sys
import time

from tower_app.features.web.core import fail_log, mirror_features as features, mirror_transcript as mt
from tower_plugins.live_progress import draft_digest as dd, draft_writer as dw, todo_mcp, todo_writer_mode

QUIET_REPLY = 200  # 本轮没调工具、回复短于这个字数：当纯问答，只更新现状不动清单
LOG = "ds-writer.log"
LOG_MAX = 200_000  # 日志上限（字节），超了丢掉旧的一半
MAX_RERUN = 2      # 一次运行里最多补跑几次（dirty 标记 / 回复补落）
RECHECK_SEC = 3.0  # 末条回复还没落盘时等多久再读一次


def log(sid, msg):
    try:
        path = todo_mcp.todos_dir() / LOG
        if path.exists() and path.stat().st_size > LOG_MAX:
            tail = path.read_bytes()[-LOG_MAX // 2:].decode("utf-8", "ignore")
            path.write_text(tail[tail.find("\n") + 1:], encoding="utf-8")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {sid} {msg}\n")
    except OSError:
        pass


def _prev(data):
    items = [{"content": t["content"], "status": t["status"], **({"owner": t["owner"]} if t.get("owner") else {})}
             for t in data.get("todos", []) if isinstance(t, dict) and t.get("content") and t.get("status") in dw.STATES]
    return {"todos": items, "status": str(data.get("status") or ""), "next": str(data.get("next") or ""), "held": data.get("held")}


def _cursor(turns):
    """末条记录的位置：最后一轮的用户消息 ts + 回复长度 + 工具数；回复补落盘后它会变，下一次就能补写。"""
    last = turns[-1]
    return f"{last.get('ts') or 'n' + str(len(turns))}|{len(last['reply'])}|{len(last['tools'])}"


def _state(sid, tp):
    """-> (转写比上次写面板时又长了, 末条回复还是空的)。读不出当没变。"""
    try:
        turns = dd.parse_turns(mt._tail_lines(tp, dd.TAIL_BYTES)[0])
    except OSError:
        return False, False
    if not turns:
        return False, False
    return _cursor(turns) != (todo_mcp.load(sid) or {}).get("cursor"), not turns[-1]["reply"]


def _locked(sid, tp, caller, agent=None):
    data = todo_mcp.load(sid) or {}
    prev = _prev(data)
    try:
        turns = dd.parse_turns(mt._tail_lines(tp, dd.TAIL_BYTES)[0])
    except OSError:
        return "no-turns"
    if not turns:
        return "no-turns"
    last = turns[-1]
    cursor = _cursor(turns)
    if data.get("writer") == "ds" and data.get("cursor") == cursor:
        return "unchanged"
    call_fn = (lambda msgs: caller(msgs, agent=agent)) if (agent and caller is dw.call) else caller
    panel, meta = dw.write(dd.build(turns, len(turns) - 1, dd.first_request(tp)), prev, dw.VERSION, call_fn)
    if not meta["ok"]:
        log(sid, f"fail {meta['err']}")
        return "fail"
    if not last["tools"] and len(last["reply"]) < QUIET_REPLY:
        panel = {**panel, "todos": prev["todos"], "held": prev["held"]}
    try:
        items = todo_mcp.normalize(panel["todos"])
    except ValueError as e:
        log(sid, f"fail {e}")
        return "fail"
    todo_mcp.save(sid, items, extra={"status": panel["status"], "next": panel["next"], "writer": "ds", "cursor": cursor,
                                          "held": panel.get("held") or {}})
    return "ok"


def _cycle(sid, tp, caller, dirty, agent=None):
    """持锁期间：先跑一次；再看有没有排队的 Stop（dirty 标记）或转写又长了（回复补落盘），有就补跑，最多 MAX_RERUN 次。"""
    dirty.unlink(missing_ok=True)
    res, waited = _locked(sid, tp, caller, agent=agent), False
    for _ in range(MAX_RERUN):
        if dirty.exists():
            try:
                tp = dirty.read_text(encoding="utf-8").strip() or tp
            except OSError:
                pass
            dirty.unlink(missing_ok=True)
        elif res in ("ok", "unchanged"):
            changed, pending = _state(sid, tp)
            if not changed and pending and not waited:
                waited = True
                time.sleep(RECHECK_SEC)
                changed, _ = _state(sid, tp)
            if not changed:
                break
        else:
            break
        res = _locked(sid, tp, caller, agent=agent)
    return res


def _try_lock(fh):
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def run(sid, tp, caller=dw.call, agent=None):
    """-> disabled | skip-self | busy | no-turns | unchanged | fail | ok。busy = 别的进程持锁，已留 dirty 标记让它补跑。"""
    features.reset()
    if not features.enabled("live_progress"):
        return "disabled"
    if todo_writer_mode.writer_of(sid) != "ds":
        return "skip-self"
    d = todo_mcp.todos_dir()
    d.mkdir(parents=True, exist_ok=True)
    stem = todo_mcp.todo_path(sid).stem
    dirty = d / f"{stem}.dirty"
    with open(d / f"{stem}.lock", "a") as lock:
        if not _try_lock(lock):
            try:
                dirty.write_text(str(tp), encoding="utf-8")
            except OSError:
                fail_log.note()
            if not _try_lock(lock):  # 写标记的瞬间对方可能刚放锁：再抢一次，抢到就自己跑
                return "busy"
        return _cycle(sid, tp, caller, dirty, agent=agent)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) in (2, 3):
            agent = argv[2] if len(argv) == 3 else (os.environ.get("TOWER_DRAFT_AGENT") or None)
            run(argv[0], argv[1], agent=agent)
    except Exception as e:  # 旁路写手任何异常都不能影响别的功能
        try:
            log(argv[0] if argv else "?", f"error {type(e).__name__}: {e}"[:200])
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    fail_log.watch()
    sys.exit(main())
