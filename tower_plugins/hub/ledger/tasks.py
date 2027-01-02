#!/usr/bin/env python3
"""tasks.py — 总管任务台账:add/set/get/list/close,单文件 JSON + flock 并发安全。

用法: python3 -m tower_app.tasks add --title T [--space S] ...
台账路径: $TOWER_TASKS_FILE 或 <仓库根>/.local/tasks.json
"""
import fcntl, json, os, subprocess, sys, time
from datetime import datetime

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


def _repo_root():
    return _REPO_ROOT
from tower_app.features.web.core import fail_log, mirror_plugins, safe_save
from tower_plugins.hub.ledger import stages  # noqa: E402
from tower_plugins.hub.ledger import task_ids  # noqa: E402


class TgApiError(RuntimeError):
    def __init__(self, msg="", *, retryable=False):
        super().__init__(msg)
        self.retryable = retryable


def tg_chat():
    return mirror_plugins.ask("telegram.chat", default="", safe=True) or ""


def _tg_api(method, **params):
    return mirror_plugins.ask("telegram.api", method, params)

FIELDS = ["title", "space", "pane", "agent", "session", "repo", "report", "topic", "runtime", "company", "cat",
          "opened_by", "requested_by"]
# 开线来源：opened_by 是实际开线方，requested_by 是可选的提出方（客户提出但不能算客户开的线）
BY_SOURCES = ("customer", "idea-hub", "work-hub", "issue-desk")
CATS = ("company", "fix", "general")
QUADRANTS = ("q1", "q2", "q3", "q4")  # 艾森豪威尔四象限:紧急重要/重要不紧急/紧急不重要/不重要不紧急
RUNTIMES = ("claude", "codex", "opencode", "pi", "agy")  # 会话运行时:空串等同 claude(旧台账无此字段);跟 kind(待答类型)是两码事
HERDR = os.path.expanduser("~/.local/bin/herdr")
DELETE_RETRY_DELAYS = (1, 3)  # deleteForumTopic 网络错误重试间隔;tasks.py 是同步 CLI 调用,不用跟 Stop hook 那套一样长


def _topic_action(method, **params):
    """话题生命周期动作的统一封装(createForumTopic/editForumTopic 用):未设
    TOWER_TG_CHAT 直接跳过,失败只 stderr 告警不抛出、不重试。deleteForumTopic 的
    重试逻辑在 _delete_topic,不走这条(删话题失败不能像这里一样直接放弃,见该函数
    docstring)。"""
    chat = tg_chat()
    if not chat:
        return None
    try:
        return _tg_api(method, chat_id=chat, **params)
    except Exception as e:
        print(f"[tasks] {method}({params}) 失败: {e}", file=sys.stderr)
        return None


def _delete_topic(thread_id):
    """删话题:网络性失败(TgApiError.retryable=True,如 SSL/超时/5xx/429)按
    DELETE_RETRY_DELAYS 退避重试;确认性失败(retryable=False,如 TOPIC_ID_INVALID——
    话题本来就没法删/已经不在了)不追,直接认了。未知类型异常按可重试处理(宁可多
    留一次待删记录,也别把找不回来的话题静默丢掉——2026-09-14 实测 bug:SSL
    UNEXPECTED_EOF 只打日志不重试,台账却无条件清空 topic 字段,话题变孤儿)。
    未配置 TOWER_TG_CHAT 视为不需要删(跟 _topic_action 语义一致)。
    返回 True = 可以放心清空台账 topic 字段(删成功,或确认删不了/不用删);
    False = 网络问题重试后仍失败,调用方应保留 topic 字段并记进待删列表。"""
    chat = tg_chat()
    if not chat:
        return True
    last_exc = None
    for attempt, delay in enumerate((0,) + DELETE_RETRY_DELAYS):
        if attempt:
            time.sleep(delay)
        try:
            _tg_api("deleteForumTopic", chat_id=chat, message_thread_id=thread_id)
            return True
        except Exception as e:
            last_exc = e
            if getattr(e, "retryable", True) is False:
                print(f"[tasks] deleteForumTopic({thread_id}) 失败(不重试): {e}", file=sys.stderr)
                return True
    print(f"[tasks] deleteForumTopic({thread_id}) 重试后仍失败,留到下次 sync 补删: {last_exc}",
          file=sys.stderr)
    return False


def _clear_topic_if_matches(tid, thread):
    """删话题确认成功后清空台账 topic 字段;按 thread 值兜底比对,避免清掉并发期间
    已经指向别的话题的字段。"""
    def mutate(data):
        t = _find(data, tid)
        if t is not None and t.get("topic") == thread:
            t["topic"] = ""
        return t
    _with_lock(mutate)


def _add_pending_delete(thread):
    """网络失败重试后仍没删掉的话题记进 pending_topic_deletes,下次 sync() 再补删。"""
    def mutate(data):
        pending = data.setdefault("pending_topic_deletes", [])
        if thread not in pending:
            pending.append(thread)
    _with_lock(mutate)


def _flush_pending_deletes():
    """sync() 附带调用:把之前网络失败留下的待删话题再试一次;删成功(或确认不用再
    删)就从列表摘掉,仍是网络问题就留着下次再来。永不抛异常(调用方 sync() 已有
    外层 try/except,这里额外兜一层防这一步本身的意外拖垮对账主流程)。"""
    try:
        pending = _with_lock(lambda data: list(data.get("pending_topic_deletes") or []), read_only=True)
        if not pending:
            return
        deleted = [t for t in pending if _delete_topic(t)]
        if deleted:
            _with_lock(lambda data: data.__setitem__(
                "pending_topic_deletes",
                [t for t in data.get("pending_topic_deletes") or [] if t not in deleted]))
    except Exception as e:
        print(f"[tasks] 补删待删话题异常: {e}", file=sys.stderr)


def _persist_topic(tid, thread):
    def mutate(data):
        t = _find(data, tid)
        if t is not None:
            t["topic"] = thread
        return t
    _with_lock(mutate)


def _pin_lock_path():
    """调用时读环境变量,不在 import 时算。独立锁文件,绝不锁 tasks.json 或它的
    .lock(那把锁是台账读改写的临界区锁,语义不同,混用会互相卡死)。"""
    repo = _repo_root()
    return os.environ.get("TOWER_PIN_LOCK") or os.path.join(repo, ".local", "pin-refresh.lock")


def _require_id_schema():
    data = _with_lock(lambda current: current, read_only=True)
    if data.get("id_schema_version") != 2:
        raise ValueError("请先执行 migrate-ids；旧号段台账禁止外部写入")


def _refresh_pin():
    """置顶看板刷新：后台跑 `tasks.py pin-refresh`(见 cmd_pin_refresh),不在这里直接
    起 tg_board.sh 管道——并发触发要靠那边的 flock 排队,这里只管起进程、不等待。
    命令是否要跑、跑什么由 TOWER_PIN_CMD 决定(设为空串则整体不执行),这里不重复判断,
    交给子进程读。输出追加进 $TOWER_PIN_LOG 或 <仓库根>/.local/pin-refresh.log 供失败
    排查；任何异常只 stderr 提示，绝不影响调用方的返回值/输出 JSON。"""
    if os.environ.get("TOWER_PIN_CMD") == "":
        return
    repo = _repo_root()
    log_path = os.environ.get("TOWER_PIN_LOG") or os.path.join(repo, ".local", "pin-refresh.log")
    tasks_py = os.path.abspath(__file__)
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S} refresh pin\n")
            log.flush()
            subprocess.Popen([sys.executable, tasks_py, "pin-refresh"], start_new_session=True,
                             stdout=log, stderr=subprocess.STDOUT, env=os.environ.copy())
    except Exception as e:
        print(f"[tasks] 刷新置顶看板失败: {e}", file=sys.stderr)


def _tasks_file():
    """环境变量随时可能被测试/调用方改写,每次调用动态读取,不用模块级常量缓存。"""
    return os.environ.get("TOWER_TASKS_FILE") or os.path.join(
        _repo_root(), ".local", "tasks.json")


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M")


def _load(text):
    """内容损坏(非法 JSON / 缺关键字段)直接抛错,绝不静默重建覆盖用户数据。"""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"tasks.json 内容不是合法 JSON: {e}") from e
    if not isinstance(data, dict) or "next_id" not in data or "tasks" not in data:
        raise ValueError("tasks.json 顶层必须是 dict 且含 next_id/tasks 字段")
    return data


def _save(path, data):
    safe_save.write(path, json.dumps(data, ensure_ascii=False, indent=2))


def _with_lock(mutate, migration=False, read_only=False):
    """独立 <path>.lock 文件加 flock 排他锁,锁住整个「读-改-写」临界区。
    不直接锁 tasks.json 本身: _save 用 os.replace 做原子写会换 inode,
    若锁开在 tasks.json 的 fd 上,等锁进程解锁后重新拿到的是被替换掉的旧 inode,
    读到的是过期内容(实测两个并发 add 都分到 id=1)。锁文件从不被 replace,inode 稳定。
    """
    path = _tasks_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a+", encoding="utf-8") as lockf:
        fcntl.flock(lockf, fcntl.LOCK_EX)
        try:
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    content = f.read()
                data = _load(content) if content.strip() else {"next_id": 1, "tasks": [], "id_schema_version": 2}
            else:
                data = {"next_id": 1, "tasks": [], "id_schema_version": 2}
            if not migration and not read_only and data.get("id_schema_version") != 2:
                raise ValueError("请先执行 migrate-ids；旧号段台账禁止写入")
            before = json.dumps(data, ensure_ascii=False, sort_keys=True)
            result = mutate(data)
            if json.dumps(data, ensure_ascii=False, sort_keys=True) != before:
                if read_only:
                    raise ValueError("只读操作不可修改台账")
                _save(path, data)
            return result
        finally:
            fcntl.flock(lockf, fcntl.LOCK_UN)


def _free_id(data, hub="work"):
    """工作与个人分别取最小空闲编号；closed 可复用。"""
    return task_ids.free_id(data, hub)


def _find(data, tid):
    """按编号找任务: 编号可复用, 同号优先取未关闭的, 都关了取最近更新的。"""
    hits = [t for t in data["tasks"] if task_ids.matches(t, tid)]
    live = [t for t in hits if t.get("state") != "closed"]
    pool = live or hits
    return max(pool, key=lambda t: t.get("updated", "")) if pool else None


def _live_panes():
    """herdr pane list 拿实况 pane_id 集合。拿不到(缺二进制/超时/非0/非法JSON/缺字段)返回 None,绝不当成空集合——那会被 sync 解读成"所有 pane 都消失了",错误清空台账。"""
    if not os.path.exists(HERDR):
        return None
    try:
        p = subprocess.run([HERDR, "pane", "list"], capture_output=True, text=True, timeout=10)
        if p.returncode != 0:
            return None
        data = json.loads(p.stdout)
        return {pn["pane_id"] for pn in data["result"]["panes"]}
    except Exception:
        fail_log.note()
        return None


def sync():
    """对账 herdr 实况,关掉 pane 已消失的任务。返回 {"closed":[...], "skipped":bool, "reason":str}。永不抛异常。"""
    try:
        _require_id_schema()
        live = _live_panes()
        if live is None:
            print("[tasks.sync] herdr 不可用或返回异常,跳过对账,台账未改动", file=sys.stderr)
            return {"closed": [], "skipped": True, "reason": "herdr 不可用或返回异常"}
        def mutate(data):
            closed, now = [], _now()
            running = sum(1 for t in data["tasks"] if t["state"] not in ("closed", "parked") and t.get("pane"))
            if not live and running:  # 查询成功却一个窗口都没有：多半是 herdr 刚重启，照着关会关掉全部在跑的线
                raise RuntimeError(f"herdr 返回 0 个窗口，台账还有 {running} 条在跑")
            for t in data["tasks"]:
                pane = t.get("pane") or ""
                if t["state"] not in ("closed", "parked") and pane and pane not in live:
                    topic = t.get("topic") or ""
                    # topic 字段先不清:确认删掉之前留着,网络失败要能补进待删列表
                    t["state"], t["closed_reason"], t["updated"] = "closed", "pane gone", now
                    stages.apply(t, now, "关闭")
                    closed.append({"id": t["id"], "pane": pane, "title": t.get("title", ""), "topic": topic})
            return closed
        closed = _with_lock(mutate)
        for c in closed:
            if c["topic"]:
                if _delete_topic(c["topic"]):
                    _clear_topic_if_matches(c["id"], c["topic"])
                else:
                    _add_pending_delete(c["topic"])
        _flush_pending_deletes()
        return {"closed": closed, "skipped": False, "reason": ""}
    except Exception as e:
        print(f"[tasks.sync] 异常,跳过对账,台账未改动: {e}", file=sys.stderr)
        return {"closed": [], "skipped": True, "reason": str(e)}


from tower_plugins.hub.ledger import tasks_commands, tasks_cli

def cmd_pin_refresh(args):
    return tasks_commands.cmd_pin_refresh(sys.modules[__name__], args)

def cmd_add(args):
    return tasks_commands.cmd_add(sys.modules[__name__], args)

def cmd_set(args):
    return tasks_commands.cmd_set(sys.modules[__name__], args)

def cmd_renumber(args):
    return tasks_commands.cmd_renumber(sys.modules[__name__], args)

def cmd_get(args):
    return tasks_commands.cmd_get(sys.modules[__name__], args)

def cmd_list(args):
    return tasks_commands.cmd_list(sys.modules[__name__], args)

def cmd_close(args):
    return tasks_commands.cmd_close(sys.modules[__name__], args)

def cmd_reopen(args):
    return tasks_commands.cmd_reopen(sys.modules[__name__], args)

def cmd_topic_import(args):
    return tasks_commands.cmd_topic_import(sys.modules[__name__], args)

def cmd_migrate_ids(args):
    return tasks_commands.cmd_migrate_ids(sys.modules[__name__], args)

def cmd_rollback_ids(args):
    return tasks_commands.cmd_rollback_ids(sys.modules[__name__], args)

def build_parser():
    return tasks_cli.build_parser(sys.modules[__name__])

def main(argv=None):
    return tasks_cli.main(sys.modules[__name__], argv)

if __name__ == "__main__":
    fail_log.watch()
    sys.exit(main())
