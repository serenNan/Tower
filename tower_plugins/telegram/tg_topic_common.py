#!/usr/bin/env python3
"""tg_topic_common.py — tg_topic_push.py 的台账查找 + 发送逻辑，抽出来只为让
push.py 压回 300 行以内；不是独立入口，没有 main()。route.py 也引它的 inbox_append
（route 投递成功后记一笔，push 侧消费），是两边共用的落地状态。

台账走 subprocess 调 tasks.py，不 import 台账模块。
"""
import fcntl, json, os, re, socket, subprocess, time
import urllib.error, urllib.request, urllib.parse
from pathlib import Path
from tower_app.features.web.core import fail_log, safe_save

REPO = Path(__file__).resolve().parents[2]
TASKS_PY = REPO / "tower_app" / "tasks.py"
CTX_PY = REPO / "bin/ctx.py"
TIMEOUT_TOTAL = 8  # Stop hook 发送阶段预算(hook 总超时 10s，见 ~/.claude/settings.json
# 里 tg_topic_push.py 那条 hook 的 timeout)；调用方(push_text)拿它算 deadline =
# 进程起跑时刻 + TIMEOUT_TOTAL 传给 _send，退避天然从进程起跑那一刻算起，之前
# ctx_line/bark 等步骤已经吃掉的时间会自动被扣掉，不用另算。
SEND_TIMEOUT = 3  # 单次请求超时
RETRY_DELAYS = (2, 5, 10)  # 目标退避序列；deadline 放不下更晚那档就提前放弃，不逼近它
SUB_TIMEOUT = 5
CTX_TIMEOUT = 2
MAX_LEN = 3500  # 全消息预算：首行 #id 标题 + 正文 + 末行占比
DEFAULT_ENV = os.path.expanduser("~/.claude/channels/telegram/.env")
DEFAULT_INBOX_DIR = REPO / ".local" / "tg-topic-inbox"


def _log_path():
    return Path(os.environ.get("TOWER_TG_PUSH_LOG") or REPO / ".local" / "tg-topic-push.log")


def _log(task_id, err):
    """只记 时间/task id/错误类型，绝不写 token 或正文。"""
    try:
        p = _log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{ts} task={task_id} err={type(err).__name__}\n")
    except Exception:
        pass


def _load_token():
    """TELEGRAM_BOT_TOKEN 环境变量优先，否则读 .env（TOWER_TG_ENV 可覆盖，调用时读）。"""
    env_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if env_token:
        return env_token
    path = os.environ.get("TOWER_TG_ENV") or DEFAULT_ENV
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("TELEGRAM_BOT_TOKEN="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        fail_log.note()
    return None


def _tasks_list():
    """只读台账，走 subprocess 调 tasks.py list；任何失败返回空列表。"""
    try:
        r = subprocess.run(["python3", str(TASKS_PY), "list"],
                            capture_output=True, text=True, timeout=SUB_TIMEOUT)
        if r.returncode != 0:
            return []
        return json.loads(r.stdout)
    except Exception:
        fail_log.note()
        return []


def _rewrite_session(task_id, session_id):
    """pane 命中但台账 session 是旧的，回写新 session_id；失败只记日志不挡发送。"""
    try:
        r = subprocess.run(["python3", str(TASKS_PY), "set", str(task_id),
                             "--session", session_id],
                            capture_output=True, text=True, timeout=SUB_TIMEOUT)
        if r.returncode != 0:
            _log(task_id, RuntimeError("session rewrite non-zero"))
    except Exception as e:
        _log(task_id, e)


def _find_task(session_id, pane=None):
    """pane 优先（未传显式 pane 时退 HERDR_PANE_ID），再退 session_id；
    同 pane 多条未关任务视为台账脏，记日志不发。"""
    tasks = _tasks_list()
    live = [t for t in tasks if t.get("state") != "closed"]

    pane = pane if pane is not None else os.environ.get("HERDR_PANE_ID")
    if pane:
        hits = [t for t in live if t.get("pane") == pane]
        if len(hits) > 1:
            _log("?", RuntimeError("ambiguous pane match"))
            return None
        if len(hits) == 1:
            task = hits[0]
            if session_id and task.get("session") != session_id:
                _rewrite_session(task["id"], session_id)
            return task

    if session_id:
        hits = [t for t in live if t.get("session") == session_id]
        if len(hits) == 1:
            return hits[0]
    return None


def _ctx_line(transcript_path, cwd=None):
    """跑 ctx.py --status 拿「模型 · effort · 文件夹」一行；cwd 由调用方传（Stop hook
    JSON 的 cwd，或 CLI 场景退 os.getcwd()）。拿不到/超时/异常一律返回空串，不挡发送。"""
    if not transcript_path:
        return ""
    try:
        r = subprocess.run(["python3", str(CTX_PY), "--file", transcript_path,
                             "--status", "--cwd", cwd or os.getcwd()],
                            capture_output=True, text=True, timeout=CTX_TIMEOUT)
        if r.returncode != 0:
            return ""
        out = r.stdout.strip()
        if not out:
            return ""
        return out.splitlines()[-1].strip()
    except Exception:
        fail_log.note()
        return ""


def _trunc_suffix(task):
    """截断提示：任务台账有 report 字段就指到报告全文，否则指到会话。"""
    report = (task.get("report") or "").strip()
    if report:
        return f"\n…(已截断，全文见报告 {report})"
    return "\n…(已截断，全文见会话)"


def _build_message(task, body, ctx_line):
    """正文 + 末行占比（有则加），正文截断预算扣掉占比行。话题就是该会话的单间，
    不带 `#id 标题`（2026-09-13 用户定）；会话自己写了（可能带 * 加粗）也去掉。"""
    first, _, rest = body.partition("\n")
    if re.match(rf"#{task.get('id')}(\s|$)", first.strip("*_ ")):
        body = rest.lstrip("\n")
    suffix = _trunc_suffix(task)
    reserved = len(ctx_line) + 1 if ctx_line else 0
    budget = max(0, MAX_LEN - reserved)
    if len(body) > budget:
        cut = max(0, budget - len(suffix))
        body = body[:cut] + suffix
    parts = [body]
    if ctx_line:
        parts.append(ctx_line)
    return "\n".join(parts)


def _inbox_dir():
    return Path(os.environ.get("TOWER_TG_INBOX_DIR") or DEFAULT_INBOX_DIR)


def _inbox_path(pane):
    """一 pane 一个状态文件，`:` 换成 `_` 免得撞路径分隔符（pane 形如 `w1:pA`）。"""
    safe = (pane or "unknown").replace(":", "_")
    return _inbox_dir() / f"{safe}.jsonl"


def _inbox_rw(pane, mutate):
    """独立 `<path>.lock` 文件 flock 排他锁，锁住「读整份 jsonl -> mutate(list) -> 原子
    写回」临界区（照 tasks.py 惯例：锁文件独立、原子写用 tempfile+os.replace，不直接
    锁 jsonl 本身）。文件不存在当空列表；坏行整行跳过，不报错、不中断。mutate 原地改
    传入的 list（append 或 `entries[:] = ...`），改完整份重新落盘。"""
    path = _inbox_path(pane)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a+", encoding="utf-8") as lockf:
        fcntl.flock(lockf, fcntl.LOCK_EX)
        try:
            entries = []
            if path.exists():
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except ValueError:
                        continue
            result = mutate(entries)
            safe_save.write(path, "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries))
            return result
        finally:
            fcntl.flock(lockf, fcntl.LOCK_UN)


def inbox_append(pane, message_id, ts=None):
    """route.py 话题消息投递成功后调用：追加一行 {message_id, ts}。ts 缺省取
    time.time()。任何失败静默吞掉——绝不能因这一步卡住话题投递主流程。"""
    def mutate(entries):
        entries.append({"message_id": message_id, "ts": ts if ts is not None else time.time()})
    try:
        _inbox_rw(pane, mutate)
    except Exception:
        fail_log.note()


def inbox_consume(pane, max_ts):
    """取 ts <= max_ts 里最晚一条的 message_id 作引用目标，并把所有 ts <= max_ts 的
    条目从文件删除（ts 更晚的、还没轮到的留给下一轮）。没有符合条件的条目返回
    None、不改文件；任何失败（文件系统异常等）同样返回 None，不挡发送。"""
    picked = {"id": None}

    def mutate(entries):
        due = [e for e in entries
               if isinstance(e.get("ts"), (int, float)) and e["ts"] <= max_ts]
        if not due:
            return
        picked["id"] = due[-1].get("message_id")
        due_ids = {id(e) for e in due}
        entries[:] = [e for e in entries if id(e) not in due_ids]
    try:
        _inbox_rw(pane, mutate)
    except Exception:
        fail_log.note()
        return None
    return picked["id"]


def _retryable(exc):
    """URLError（含超时的 socket.timeout）值得重试；HTTPError 只在 5xx 或 429（限流）
    才重试，其余 4xx 是客户端错误，重试也不会好。"""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500 or exc.code == 429
    return isinstance(exc, (urllib.error.URLError, socket.timeout))


def _send(token, chat, topic, text, reply_to=None, deadline=None):
    """失败（URLError/超时/5xx/429）按 RETRY_DELAYS=(2,5,10)s 退避重试，最多
    len(RETRY_DELAYS) 次，全部失败才抛出（由调用方 push_text 记日志）。单次超时
    SEND_TIMEOUT。deadline（time.monotonic() 绝对时刻，调用方按 Stop hook 预算算好
    传入；不传就不设限，按 RETRY_DELAYS 退避到底，供单测/CLI 直调）：每次重试前若
    「下一档等待 + 下一次尝试的 SEND_TIMEOUT」放不下 deadline，直接放弃，不逼近它、
    不再 sleep。reply_to 给了就带 reply_parameters 引用那条原消息
    （allow_sending_without_reply 防止原消息被删导致整条发送失败）。"""
    payload = {"chat_id": chat, "message_thread_id": topic, "text": text}
    if reply_to:
        payload["reply_parameters"] = json.dumps(
            {"message_id": reply_to, "allow_sending_without_reply": True})
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    for attempt, delay in enumerate((0,) + RETRY_DELAYS):
        if attempt:
            if deadline is not None and time.monotonic() + delay + SEND_TIMEOUT > deadline:
                raise last_exc
            time.sleep(delay)
        try:
            with urllib.request.urlopen(req, timeout=SEND_TIMEOUT) as resp:
                resp.read()
            return
        except Exception as e:
            last_exc = e
            if not _retryable(e):
                raise
    raise last_exc
