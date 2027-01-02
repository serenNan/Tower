#!/usr/bin/env python3
"""oc — 组长派活给 codex(GPT 6.1) 的快捷往返，OC_ENGINE=opencode 切旧执行器。
  oc <slug> <任务书文件>          只读派活(read-only / plan)，跑前跑后比 git 指纹
  oc <slug> --ask "追问"          按 slug 接同一 session 追问
  oc <slug> --write <任务书文件>  可写(workspace-write / build)，只许在 git worktree 里跑
  oc <slug> --collect            收集未完成任务的最新回答
  oc <slug> --close              关闭 pane，保留 session 和回答文件
回答全文落 <仓库根>/.local/handoff/oc-<slug>.md，屏幕只打摘要；slug→session 记在 .local/oc-sessions.json。
环境变量: OC_MODEL(默认 gpt-6.1-sol，opencode 加 openai/) / OC_EFFORT(只读 medium、写 high)
OC_TIMEOUT(秒) / OC_POLL_INTERVAL(轮询秒，默认 2) / CODEX_HOME(codex 数据目录) / OC_ATTACH(opencode serve 地址，可选)
herdr 内只占右侧一列，后续向下切；达到 3 个时回收最早空闲 pane，全忙则照常开。
否则 exec/run 后台跑。codex 以日志 task_complete 确认结束；stalled 继续等待，超时后 --collect。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import argparse, os, re, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tower_app.features.sessions.runtimes.oc_git import git, repo_root, is_linked_worktree, fingerprint, changed_files
from tower_app.features.sessions.runtimes.oc_store import load_sessions, save_sessions, save_answer, summarize
from tower_app.features.sessions.runtimes.oc_codex import query, run_backend, codex_log, collect_result, live_panes, close_pane, pane_start, pane_prompt

READ_GUARD = ("【地界】只读：不新建/修改/删除任何文件，不跑 git 写操作，不联网，只在当前仓库内搜索。"
              "结论给 path:line，没亲自核实的标「未核实」。回答以 `## TL;DR`(≤12 行)开头。\n\n")
WRITE_GUARD = ("【地界】只改任务书点名的文件，不 git commit/checkout/push，不 ssh，不联网，不碰客户数据。"
               "回答以 `## TL;DR`(≤12 行，含改动文件列表)开头。\n\n")
def dispatch(root, a, record, message, store, sessions):
    if a.collect:
        return collect_result(root, record)
    use_pane = os.environ.get("HERDR_ENV") == "1"
    if a.ask is not None:
        name = record.get("herdr_agent")
        if use_pane and name:
            try:
                query(root, ["herdr", "agent", "get", name])
            except (OSError, ValueError, RuntimeError):
                use_pane = False
        else:
            use_pane = False
    elif use_pane:
        pane_start(root, a.slug, record, sessions)
    if use_pane:
        if record["engine"] == "codex":
            log = codex_log(record)
            record["log_offset"] = log.stat().st_size if log else 0
        sessions[a.slug] = record
        save_sessions(store, sessions)
        return pane_prompt(root, record, message)
    if a.ask is not None and not record.get("session"):
        raise RuntimeError("没有可续接的 session，先 --collect")
    record.pop("herdr_agent", None); record.pop("pane", None)
    record.pop("log_offset", None)
    return (*run_backend(root, message, record, a.slug), False)


def arguments(argv):
    ap = argparse.ArgumentParser(prog="oc", description=__doc__.split("\n")[0])
    ap.add_argument("slug")
    ap.add_argument("brief", nargs="?", help="任务书文件(只读派活)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--ask", metavar="追问")
    g.add_argument("--write", metavar="任务书文件")
    g.add_argument("--collect", action="store_true")
    g.add_argument("--close", action="store_true")
    ap.add_argument("--dir", default=".", help="目标仓库，默认当前目录")
    a = ap.parse_args(argv)
    a.slug = re.sub(r"[^a-z0-9_-]", "-", a.slug.lower())[:29].strip("-") or "task"
    if sum(x is not None for x in (a.brief, a.ask, a.write)) + a.collect + a.close != 1:
        ap.error("五选一：<任务书文件> / --ask / --write / --collect / --close")
    return a


def prepare(root, a, sessions):
    if a.ask is not None or a.collect:
        prev = sessions.get(a.slug)
        if not prev:
            raise RuntimeError(f"slug {a.slug} 没有记录的 session，先派活")
        record, message = dict(prev), a.ask
        record.setdefault("engine", "opencode")  # 兼容上一轮旧台账。
    else:
        brief = Path(a.write or a.brief)
        if not brief.is_file():
            raise RuntimeError(f"任务书不存在 {brief}")
        record = {"agent": "build" if a.write else "plan", "session": None, "started": int(time.time() * 1000),
                  "engine": os.environ.get("OC_ENGINE", "codex")}
        message = (WRITE_GUARD if a.write else READ_GUARD) + brief.read_text()
    if record["engine"] not in ("codex", "opencode"):
        raise RuntimeError(f"未知 OC_ENGINE: {record['engine']}")
    if record["agent"] == "build" and not is_linked_worktree(root):
        raise RuntimeError(f"--write 只许在 git worktree 里跑，{root} 是主工作树")
    if not a.collect:
        record.update(before_fp=fingerprint(root), before_st=git(root, "status", "--porcelain"), question=a.ask)
    return record, message


def check_fingerprint(root, record):
    after_fp, after_st = fingerprint(root), git(root, "status", "--porcelain")
    before_fp = record.get("before_fp", after_fp)
    if record["agent"] == "plan" and before_fp != after_fp:
        print(f"⚠⚠ 只读任务改动了工作树！指纹 {before_fp} → {after_fp}，新增/变化:")
        print("\n".join(changed_files(record.get("before_st", ""), after_st)) or "(HEAD 或已改文件内容变化，见 git diff)")
    if record["agent"] == "build":
        print("改动文件:\n" + (after_st.rstrip() or "(无)"))


def report(root, a, record, res, rc, stderr, secs):
    check_fingerprint(root, record)
    print(f"oc {a.slug} · {record['agent']} · {secs:.0f}s · tokens {res['tokens']} · session {record.get('session')}")
    if rc or res["errors"] or not res["answer"]:
        print(f"⚠ {record['engine']} 退出码 {rc}；错误: {res['errors'] or stderr.strip()[-300:] or '无回答'}")
        return 1
    out = save_answer(root, a.slug, record, res, secs)
    print(summarize(res["answer"]))
    print(f"全文: {out}")
    return 0


def main(argv=None):
    a = arguments(argv)
    try:
        root = repo_root(a.dir)
        store = root / ".local/oc-sessions.json"
        sessions = load_sessions(store)
        if a.close:
            record = sessions.get(a.slug)
            if record:
                close_pane(root, record, bool(live_panes(root, {a.slug: record})))
                save_sessions(store, sessions)
            print(f"oc {a.slug} · pane 已关闭或不存在")
            return 0
        record, message = prepare(root, a, sessions)
        if a.ask is None and not a.collect and live_panes(root, {a.slug: sessions.get(a.slug, {})}):
            close_pane(root, sessions[a.slug])
            save_sessions(store, sessions)
        t0 = time.monotonic()
        try:
            res, rc, stderr, pending = dispatch(root, a, record, message, store, sessions)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as e:
            res, rc, stderr, pending = {"session": None, "answer": "", "tokens": 0, "errors": [str(e)]}, 1, "", False
        if res and res.get("session"):
            record["session"] = res["session"]
        sessions[a.slug] = record
        record.update(updated=int(time.time()), pending=pending)
        save_sessions(store, sessions)
        if pending:
            print(f"还在跑，稍后 `oc {a.slug} --collect` · pane {record.get('pane')} · session {record.get('session')}")
            return 0
        return report(root, a, record, res, rc, stderr, time.monotonic() - t0)
    except (OSError, ValueError, RuntimeError) as e:
        print(f"oc: {e}", file=sys.stderr)
        return 1



if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
