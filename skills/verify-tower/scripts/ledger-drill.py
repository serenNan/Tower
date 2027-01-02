#!/usr/bin/env python3
"""ledger-drill.py — 台账改标题演练：证明预览里唯一真生效的写操作落在快照上。

用法: python3 skills/verify-tower/scripts/ledger-drill.py .local/verify/<运行号> [新标题]

流程：读 run.env → 从快照里挑第一条有 pane/created 的任务 → 按服务端同一算法算
X-Board-Token（HMAC-SHA256(CSRF 密钥, "tower-ipad-mirror-csrf-v1")）→ POST /ledger/title →
复核「快照里标题变了」「主仓库 .local/tasks.json 的 mtime 没变」「主仓库里那条标题没变」。
"""
import hashlib
import hmac
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SALT = b"tower-ipad-mirror-csrf-v1"


def read_env(evid):
    env = {}
    for line in (evid / "run.env").read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            env[k] = v
    return env


def pick(data):
    """挑一条能改标题的任务：按服务端 _find 的口径（同号优先未关闭、再取 updated 最新的那条），
    并要求这条本身有 pane+created，否则身份核对必失败（台账里同一编号会被复用给新任务）。"""
    def matches(t, tid):
        return str(t.get("id")) == str(tid)

    seen = []
    for t in data.get("tasks", []):
        if str(t.get("pane") or "") and str(t.get("created") or "") and str(t.get("id")) not in seen:
            seen.append(str(t.get("id")))
    for tid in seen:
        hits = [t for t in data["tasks"] if matches(t, tid)]
        live = [t for t in hits if t.get("state") != "closed"]
        pool = live or hits
        top = max(pool, key=lambda t: t.get("updated", ""))
        if str(top.get("pane") or "") and str(top.get("created") or ""):
            return top
    return None


def post(port, token, body):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/ledger/title",
        data=json.dumps(body, ensure_ascii=False).encode(),
        headers={
            "Content-Type": "application/json",
            "Origin": f"http://127.0.0.1:{port}",
            "X-Board-Token": token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main():
    if len(sys.argv) < 2:
        print("用法: ledger-drill.py .local/verify/<运行号> [新标题]", file=sys.stderr)
        return 2
    evid = Path(sys.argv[1])
    evid = evid if evid.is_absolute() else ROOT / evid
    env = read_env(evid)
    port = env["PORT"]
    snap = Path(env["TASKS_FILE"])
    main_ledger = Path(env.get("MAIN_ROOT", str(ROOT))) / ".local" / "tasks.json"

    before_main = main_ledger.stat().st_mtime if main_ledger.exists() else None
    data = json.loads(snap.read_text(encoding="utf-8"))
    task = pick(data)
    if task is None:
        print("SKIP 快照里没有带 pane/created 的任务，演练不了")
        return 0
    old_title = task.get("title") or ""
    new_title = sys.argv[2] if len(sys.argv) > 2 else f"{old_title}｜演练{time.strftime('%H%M%S')}"
    old_main_title = None
    if main_ledger.exists():
        for t in json.loads(main_ledger.read_text(encoding="utf-8")).get("tasks", []):
            if str(t.get("id")) == str(task["id"]) and str(t.get("created")) == str(task["created"]):
                old_main_title = t.get("title")
                break

    key_path = evid / "ipad-mirror.key"
    token = hmac.new(key_path.read_text(encoding="utf-8").strip().encode(), SALT, hashlib.sha256).hexdigest()

    code, text = post(port, token, {"id": str(task["id"]), "pane": str(task["pane"]),
                                    "created": str(task["created"]), "title": new_title})
    print(f"POST /ledger/title -> {code}")
    print(text.strip()[:300])
    if code != 200:
        print("FAIL 演练没写进去")
        return 1

    after = json.loads(snap.read_text(encoding="utf-8"))
    hit = [t for t in after.get("tasks", []) if str(t.get("id")) == str(task["id"])
           and str(t.get("created")) == str(task["created"])]
    snap_title = hit[0].get("title") if hit else None
    ok = snap_title == new_title
    print(f"快照标题：{old_title!r} -> {snap_title!r} {'OK' if ok else 'FAIL'}")
    after_main = main_ledger.stat().st_mtime if main_ledger.exists() else None
    same_mtime = after_main == before_main
    print(f"主仓库台账 mtime：{before_main} -> {after_main} {'未变 OK' if same_mtime else '变了 FAIL'}")
    main_title = None
    if main_ledger.exists():
        for t in json.loads(main_ledger.read_text(encoding="utf-8")).get("tasks", []):
            if str(t.get("id")) == str(task["id"]) and str(t.get("created")) == str(task["created"]):
                main_title = t.get("title")
                break
    print(f"主仓库里同一条标题：{old_main_title!r} -> {main_title!r} "
          f"{'未变 OK' if main_title == old_main_title else '变了 FAIL'}")
    print("演练结论：" + ("PASS 改的是快照，真台账没动" if ok and same_mtime and main_title == old_main_title
                          else "FAIL 见上面哪项不对"))
    return 0 if ok and same_mtime and main_title == old_main_title else 1


if __name__ == "__main__":
    sys.exit(main())
