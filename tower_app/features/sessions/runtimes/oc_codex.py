"""oc 的 codex 执行、日志读取及两种引擎共用的 pane 生命周期。"""
import json, os, re, subprocess, time
from pathlib import Path
from tower_app.features.sessions.runtimes.oc_opencode import json_events, parse_events, find_session, export_answer, run_backend as opencode_run

def execute(root, cmd, timeout=60):
    try:
        return subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        text = lambda s: s.decode(errors="replace") if isinstance(s, bytes) else (s or "")
        return subprocess.CompletedProcess(cmd, 124, text(e.stdout), text(e.stderr) + "\ntimeout")


def query(root, cmd):
    p = execute(root, cmd)
    if p.returncode:
        raise RuntimeError(f"{' '.join(cmd[:2])}: {p.stderr.strip() or p.stdout.strip() or p.returncode}")
    data = json.loads(p.stdout)
    if isinstance(data, dict) and (data.get("ok") is False or data.get("error")):
        raise RuntimeError(str(data.get("error", data)))
    return data.get("result", data) if isinstance(data, dict) else data


def engine_args(record, pane=False):
    engine = record["engine"]
    model = os.environ.get("OC_MODEL", "openai/gpt-6.1-sol" if engine == "opencode" else "gpt-6.1-sol")
    effort = os.environ.get("OC_EFFORT", "high" if record["agent"] == "build" else "medium")
    if engine == "codex":
        return ["-m", model, "-c", f'model_reasoning_effort={json.dumps(effort)}',
                "-c", "check_for_update_on_startup=false",
                "--sandbox", "workspace-write" if record["agent"] == "build" else "read-only"]
    return ["-m", model, "--agent", record["agent"]] + ([] if pane else ["--variant", effort])


def run_backend(root, message, record, slug):
    if record["engine"] == "opencode":
        return opencode_run(root, message, record, slug)
    cmd = ["codex", "exec", "--json", *engine_args(record), "-C", str(root)]
    if record.get("session"):
        cmd += ["resume", record["session"]]
    cmd.append(message)
    p = execute(root, cmd, float(os.environ.get("OC_TIMEOUT", "540")))
    return parse_events(p.stdout), p.returncode, p.stderr


def codex_log(record):
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    return next(home.glob(f"sessions/**/rollout-*-{record.get('session')}.jsonl"), None)


def codex_answer(record):
    res = {"session": record.get("session"), "answer": "", "tokens": 0, "errors": [], "complete": False}
    log = codex_log(record)
    if not log:
        return res
    turn = None
    with log.open("rb") as f:
        f.seek(record.get("log_offset", 0))
        for ev in json_events(f):  # 正在追加的半行稍后 collect 再读。
            payload = ev.get("payload") or {}
            kind = payload.get("type")
            if ev.get("type") == "event_msg":
                if kind == "task_started":
                    turn = payload.get("turn_id")
                    res.update(answer="", errors=[], complete=False)
                elif kind == "token_count":
                    res["tokens"] = ((payload.get("info") or {}).get("total_token_usage") or {}).get("total_tokens", res["tokens"])
                elif kind in ("task_complete", "turn_aborted") and payload.get("turn_id") == turn:
                    res["complete"] = True
                    res["answer"] = payload.get("last_agent_message") or res["answer"]
                    if payload.get("error") or kind == "turn_aborted":
                        res["errors"].append(payload.get("error") or "codex turn aborted")
            elif ev.get("type") == "response_item" and payload.get("role") == "assistant" and payload.get("phase") == "final_answer":
                res["answer"] = "\n".join(p.get("text", "") for p in payload.get("content", []) if p.get("type") == "output_text")
    return res


def collect_result(root, record):
    if not record.get("session"):
        if record["engine"] == "codex" and record.get("herdr_agent"):
            data = query(root, ["herdr", "agent", "get", record["herdr_agent"]])
            record["session"] = (data["agent"].get("agent_session") or {}).get("value")
        elif record["engine"] == "opencode":
            record["session"] = find_session(root, record["started"])
    res = codex_answer(record) if record["engine"] == "codex" else export_answer(root, record["session"])
    return res, 0, "", record["engine"] == "codex" and not res["complete"]


def live_panes(root, sessions):
    live = []
    for record in sorted(sessions.values(), key=lambda r: r.get("started", 0)):
        if not record.get("pane") or record.get("closed"):
            continue
        for kind, target in (("agent", record.get("herdr_agent")), ("pane", record["pane"])):
            if not target:
                continue
            try:
                data = query(root, ["herdr", kind, "get", target])
                idle = data.get("agent", {}).get("agent_status") == "idle"
                if idle and record.get("pending") and record.get("engine") == "codex":
                    idle = codex_answer(record)["complete"]
                live.append((record, idle)); break
            except (OSError, ValueError, RuntimeError):
                continue
    return live


def close_pane(root, record, live=True):
    if live and record.get("pane"):
        query(root, ["herdr", "pane", "close", record["pane"]])
    record.pop("pane", None); record.pop("herdr_agent", None)
    record["closed"] = True


def pane_start(root, slug, record, sessions):
    live = live_panes(root, sessions)
    if len(live) >= 3:
        oldest = next((r for r, idle in live if idle), None)
        if oldest is not None:
            close_pane(root, oldest)
            live = [(r, idle) for r, idle in live if r is not oldest]
    caller = live[-1][0]["pane"] if live else os.environ.get("HERDR_PANE_ID")
    if not caller:
        raise RuntimeError("HERDR_PANE_ID 未设置")
    pane = query(root, ["herdr", "pane", "split", "--pane", caller, "--direction", "down" if live else "right",
                        "--cwd", str(root), "--no-focus"])["pane"]["pane_id"]
    record.update(pane=pane, herdr_agent=f"oc-{slug}")
    cmd = ["herdr", "agent", "start", record["herdr_agent"], "--kind", record["engine"],
           "--pane", pane, "--timeout", "60000", "--", *engine_args(record, pane=True)]
    for attempt in range(2):  # codex 启动失败仅重试一次。
        try:
            query(root, cmd)
            return
        except (OSError, ValueError, RuntimeError) as e:
            if record["engine"] != "codex" or attempt:
                raise RuntimeError(f"herdr agent start · pane {pane}: {e}") from e


def pane_prompt(root, record, message):
    seconds = float(os.environ.get("OC_TIMEOUT", "540"))
    interval = float(os.environ.get("OC_POLL_INTERVAL", "2"))
    deadline = time.monotonic() + seconds
    p = execute(root, ["herdr", "agent", "prompt", record["herdr_agent"], message,
                       "--wait", "--timeout", str(int(seconds * 1000))], seconds + 5)
    data = {}
    for stream in (p.stdout, p.stderr):
        try:
            data = json.loads(stream)
            if data.get("error"):
                break
        except ValueError:
            continue
    stalled = isinstance(data.get("error"), dict) and data["error"].get("code") == "agent_prompt_stalled"
    result = data.get("result") or {}
    timeout = (p.returncode == 124 or result.get("timed_out") is True
               or result.get("status") == "timeout"
               or bool(re.search(r"timed?\s*out|timeout|超时", str(data.get("error", "")) + p.stderr, re.I)))
    if not (timeout or stalled) and (p.returncode or data.get("ok") is False or data.get("error")):
        raise RuntimeError(f"herdr prompt: {data.get('error') or p.stderr or p.returncode}")
    if (timeout or stalled) and record["engine"] == "opencode":
        record["session"] = record.get("session") or find_session(root, record["started"])
        return None, 0, "", True
    result = collect_result(root, record)
    while stalled and result[-1] and (remaining := deadline - time.monotonic()) > 0:
        execute(root, ["herdr", "agent", "wait", record["herdr_agent"], "--timeout", str(int(remaining * 1000))], remaining)
        result = collect_result(root, record)
        if result[-1]:
            time.sleep(min(interval, max(0, deadline - time.monotonic())))
    return result

