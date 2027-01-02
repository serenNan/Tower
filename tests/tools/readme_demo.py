"""README 截图用的演示看板：全是编造的会话，放在临时目录里跑，读不到本机的真实会话和数据。

隔离办法：源码导出到临时目录（.local 是空的），HOME 换成临时目录，终端命令换成只会吐演示数据的替身；
再套一层系统沙盒：真实用户目录读不了，本机别的服务和外网也连不上（额度代理的地址是写死的，换 HOME 挡不住）。
用法：python3 tests/tools/readme_demo.py <空目录> [端口]   起好后打印 READY 和地址，Ctrl-C 停。
截图：node tests/tools/readme_shots.mjs <地址> docs/images
"""
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WS = {"shop": ("wA", "网店小程序"), "blog": ("wB", "个人博客"), "tool": ("wC", "记账工具")}
# 键, 项目, 名字, 哪家, 状态, 台账分类, 在等什么
LINES = [
    ("cart", "shop", "#1 购物车结算页", "claude", "working", "fix", ""),
    ("coupon", "shop", "#2 优惠券叠加规则", "claude", "idle", "fix", "你拍 叠加上限：最多两张（建议）/不限"),
    ("search", "shop", "#3 商品搜索提速", "codex", "working", "general", ""),
    ("theme", "blog", "#4 深色主题", "claude", "idle", "general", "你做：看一眼首页效果"),
    ("rss", "blog", "#5 订阅源修复", "opencode", "working", "fix", ""),
    ("import", "tool", "#6 账单导入", "claude", "working", "general", ""),
    ("chart", "tool", "#7 月度图表", "claude", "idle", "general", "你拍 图表样式：柱状（建议）/折线"),
    # 名字不带编号的是常驻会话，不进台账
    ("hub", "tool", "工作总管", "claude", "idle", None, ""),
    ("icon", "shop", "图标设计", "claude", "idle", None, ""),
    ("weekly", "tool", "周报助手", "claude", "idle", None, ""),
]
PERSONAL = {"blog"}
CHATS = {
    "cart": [
        ("user", "结算页在小屏手机上按钮被挡住了，修一下，顺便把合计金额做得醒目一点"),
        ("ai", "**找到原因了：底部按钮没有避开手机的安全区。**\n\n- **已做**：按钮上移，合计金额放大并加粗\n"
               "- **验证**：三种屏幕宽度都截图看过，没有遮挡\n\n接下来补一条测试，防止以后再被挡住。"),
        ("user", "好，优惠后的价格也一起显示"),
        ("ai", "**优惠价已经加上，正在跑测试。** 没有优惠券时只显示应付金额，不多占一行。\n\n| 项目 | 金额 |\n|---|---|\n| 商品合计 | ¥128.00 |\n"
               "| 优惠券 | −¥20.00 |\n| 应付 | **¥108.00** |"),
    ],
    "coupon": [
        ("user", "优惠券能不能叠加？先给我方案"),
        ("ai", "**可以叠加，建议最多两张。**\n\n- **好处**：规则好解释，不会出现倒贴\n- **代价**：结算时多一步校验\n\n"
               "AWAITING:\n1. 你拍 叠加上限：最多两张（建议）/不限"),
    ],
    "theme": [("user", "给博客加深色主题"),
              ("ai", "**深色主题做好了，跟随系统自动切换。**\n\nAWAITING:\n1. 你做：看一眼首页效果")],
    "import": [("user", "支持导入银行导出的表格"), ("ai", "正在写解析，已经能认出日期、金额和备注三列。")],
    "chart": [("user", "加一张每月支出图"), ("ai", "**两种样式都画好了，选一个。**\n\nAWAITING:\n1. 你拍 图表样式：柱状（建议）/折线")],
    "hub": [("user", "现在几件事在做？"),
            ("ai", "**四件在跑，三件等你。**\n\n- **最急**：优惠券叠加规则，定了上限才能接着写\n- **顺利**：结算页在补测试，账单导入过半"),
            ("user", "博客的订阅源也派人看一下"),
            ("ai", "**已派给 #5，修好后我来验收。**")],
    "icon": [("user", "换一套新图标"), ("ai", "**新图标已换好，浅色深色都看过。**")],
}
FOOTER = "[Opus 5.6] │ demo │ ⏱️ 1h 12m\n◐ ███░░░░░░░ 31% │ ⚡ ██░░░░░░░░ 24% (2h 40m) | 7d: 38% (3d 6h)\n"
TODOS = {"cart": [("修好按钮被遮挡", "completed"), ("显示优惠后的价格", "completed"),
                  ("补小屏幕测试", "in_progress"), ("整理改动说明", "pending")]}
GOALS = {"cart": ("让结算页在手机上好用", [("修好小屏遮挡", True, False), ("显示优惠价", False, True), ("补测试", False, False)])}
STUB = '''#!{python}
import json, sys
data = json.load(open({data!r}))
key = " ".join(a for a in sys.argv[1:3])
if key in data:
    json.dump(data[key], sys.stdout)
elif sys.argv[1:2] == ["agents"]:
    print("[]")
elif key == "pane get":
    json.dump({{"result": {{"pane": next(p for p in data["pane list"]["result"]["panes"] if p["pane_id"] == sys.argv[3])}}}}, sys.stdout)
elif key == "pane read":
    print({footer!r}, end="")
else:
    sys.exit(1)
'''


def sandbox(base):
    """系统沙盒规则：后写的优先。Python 自己和演示目录可能在用户目录下，单独放行。"""
    real = json.dumps(str(Path.home().resolve()), ensure_ascii=False)
    keep = " ".join(f"(subpath {json.dumps(str(p), ensure_ascii=False)})" for p in
                    sorted({base, Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), Path(sys.executable).resolve().parent}))
    return (f"(version 1)(allow default)(deny network-outbound)"
            f"(deny file-read-data file-write* (subpath {real}))(allow file-read-data {keep})"
            f"(allow file-write* (subpath {json.dumps(str(base), ensure_ascii=False)}))")


def sid(key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "tower-demo/" + key))


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def transcript(home, key, turns, cwd):
    start, rows = datetime.now(timezone.utc) - timedelta(minutes=4 * len(turns)), []
    for i, (who, text) in enumerate(turns):
        role = "user" if who == "user" else "assistant"
        body = text if role == "user" else [{"type": "text", "text": text}]
        rows.append({"type": role, "uuid": str(uuid.uuid4()), "sessionId": sid(key), "cwd": cwd,
                     "timestamp": (start + timedelta(minutes=4 * i)).isoformat().replace("+00:00", "Z"),
                     "message": {"role": role, "content": body, **({"model": "claude-opus-5-6"} if role != "user" else {})}})
    if key == "cart":  # 留下改文件的记录，改动面板才认得出是这条会话改的
        for name in ("checkout.css", "checkout.test.js"):
            use = str(uuid.uuid4())
            at = (start + timedelta(minutes=9)).isoformat().replace("+00:00", "Z")
            rows[3:3] = [
                {"type": "assistant", "uuid": str(uuid.uuid4()), "sessionId": sid(key), "cwd": cwd, "timestamp": at, "message": {
                    "role": "assistant", "content": [{"type": "tool_use", "id": use, "name": "Edit", "input": {"file_path": f"{cwd}/{name}"}}]}},
                {"type": "user", "uuid": str(uuid.uuid4()), "sessionId": sid(key), "cwd": cwd, "timestamp": at, "message": {
                    "role": "user", "content": [{"type": "tool_result", "tool_use_id": use, "content": "ok"}]}}]
    path = home / ".claude/projects/demo" / f"{sid(key)}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def project(path, name):
    """演示项目：一个小仓库，带一处没提交的改动，右边的改动面板才有东西看。"""
    path.mkdir(parents=True)
    page = path / "checkout.css"
    page.write_text(".total { font-size: 16px; }\n.pay { bottom: 0; }\n", encoding="utf-8")
    git = ["git", "-C", str(path), "-c", "user.name=demo", "-c", "user.email=demo@example.com", "-c", "commit.gpgsign=false"]
    old = (datetime.now().astimezone() - timedelta(days=1)).isoformat(timespec="seconds")  # 提交要早于会话里的改动
    env = {**os.environ, "GIT_AUTHOR_DATE": old, "GIT_COMMITTER_DATE": old}
    for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", f"{name}：初始版本"]):
        subprocess.run(git + args, check=True, env=env)
    page.write_text(".total { font-size: 22px; font-weight: 600; }\n.pay { bottom: env(safe-area-inset-bottom); }\n", encoding="utf-8")
    (path / "checkout.test.js").write_text("test('小屏不遮挡', () => {});\n", encoding="utf-8")


def seed(repo, home):
    for proj, (_, label) in WS.items():
        project(home / "Projects" / proj, label)
    panes, tasks, now = [], [], time.strftime("%Y-%m-%dT%H:%M")
    for n, (key, proj, name, agent, status, cat, waiting) in enumerate(LINES, 1):
        ws, pane = WS[proj][0], f"{WS[proj][0]}:p{n}"
        cwd = str(home / "Projects" / proj)
        panes.append({"agent": agent, "agent_session": {"agent": agent, "kind": "id", "value": sid(key)},
                      "scroll": {"offset_from_bottom": 0, "max_offset_from_bottom": 0, "viewport_rows": 40},
                      "agent_status": status, "cwd": cwd, "foreground_cwd": cwd, "focused": False, "label": name,
                      "name": name, "pane_id": pane, "tab_id": f"{ws}:t{n}", "terminal_id": f"term{n}",
                      "terminal_title": name, "terminal_title_stripped": name, "workspace_id": ws})
        if waiting:
            at = (datetime.now().astimezone() - timedelta(minutes=7 * n)).isoformat(timespec="seconds")
            dump(repo / f".local/board-status/{sid(key)}.json", {"session_id": sid(key), "cwd": cwd, "awaiting": waiting,
                 "awaiting_items": [waiting], "awaiting_at": at, "state": "done", "state_at": at, "updated": at})
        transcript(home, key, CHATS.get(key, [("user", name.split(" ", 1)[-1]), ("ai", "**做完了，测试全部通过。**")]), cwd)
        if cat is None:
            continue
        tasks.append({"id": str(n), "state": "waiting" if waiting else "running", "awaiting": waiting, "title": name.split(" ", 1)[1],
                      "created": now, "updated": now, "space": WS[proj][1], "pane": pane, "agent": name, "session": sid(key),
                      "repo": cwd, "runtime": agent, "cat": cat, "company": WS[proj][1], "hub": "personal" if proj in PERSONAL else "work"})
    spaces = [{"workspace_id": w, "label": label, "number": i, "agent_status": "idle", "focused": i == 1,
               "active_tab_id": "", "pane_count": 1, "tab_count": 1} for i, (w, label) in enumerate(WS.values(), 1)]
    data = home / "demo.json"
    dump(data, {"pane list": {"result": {"panes": panes}}, "agent list": {"result": {"agents": panes}},
                "workspace list": {"result": {"workspaces": spaces}},
                "tab list": {"result": {"tabs": [{"tab_id": p["tab_id"], "label": p["label"], "number": i, "pane_count": 1,
                                                  "workspace_id": p["workspace_id"], "agent_status": p["agent_status"],
                                                  "focused": False} for i, p in enumerate(panes, 1)]}}})
    for name in ("herdr", "claude"):
        exe = home / ".local/bin" / name
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text(STUB.format(python=sys.executable, data=str(data), footer=FOOTER), encoding="utf-8")
        exe.chmod(0o755)
    dump(repo / ".local/tasks.json", {"next_id": len(tasks) + 1, "tasks": tasks})
    dump(repo / ".local/features.json", {"issues": False})
    for key, items in TODOS.items():
        dump(repo / f".local/todos/{sid(key)}.json", {"session": sid(key), "updated": int(time.time()), "todos": [
            {"content": c, "status": s, "activeForm": c} for c, s in items]})
    for key, (main, goals) in GOALS.items():
        dump(repo / f".local/goals/{sid(key)}.json", {"updated": now, "main": main, "goals": [
            {"title": t, "done_at": now if done else None, "doing": doing, "waiting": False, "wait_note": "",
             "wait_who": "", "assignee": None} for t, done, doing in goals]})


def main(argv):
    base, port = Path(argv[0]).resolve(), argv[1] if len(argv) > 1 else "18890"
    if base.exists() and any(base.iterdir()):
        sys.exit("目录要空的，免得混进别的数据")
    repo, home = base / "Tower", base / "home"
    repo.mkdir(parents=True)
    home.mkdir()
    pack = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD"], check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(repo)], input=pack, check=True)
    seed(repo, home)
    # 环境只留这几项：本机真实的 TOWER_*、HERDR_* 一个都不带进去
    env = {"HOME": str(home), "PATH": f"{home}/.local/bin:/usr/bin:/bin", "LANG": "zh_CN.UTF-8", "TOWER_PREVIEW": "1",
           "TOWER_PREVIEW_SEND": "0", "TOWER_TG_CHAT": "", "TOWER_PIN_CMD": "", "TOWER_VOICE_WINDOWS": ""}
    key = repo / ".local/ipad-mirror.key"
    key.write_text(uuid.uuid4().hex, encoding="utf-8")
    server = repo / "skills/central-hub/scripts/mirror_server.py"
    print(f"READY http://127.0.0.1:{port}", flush=True)
    os.chdir(repo)
    os.execve("/usr/bin/sandbox-exec", ["sandbox-exec", "-p", sandbox(base), sys.executable, str(server), "--bind", "127.0.0.1", "--port", port], env)


if __name__ == "__main__":
    main(sys.argv[1:])
