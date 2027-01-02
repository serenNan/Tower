#!/usr/bin/env python3
"""preview_ledger_serve.py — 在独立 worktree 里跑一份「加了台账页」的 Tower 镜像副本。

和 8792 生产服务是同一份代码（本 worktree 分支），只是把数据面和副作用面切到隔离副本：
  TOWER_TASKS_FILE   = <worktree>/.local/preview/tasks.json   （生产台账一次性快照）
  TOWER_FEATURES_FILE= <worktree>/.local/preview/features.json（模块开关独立）
  TOWER_LOCAL_ENV    = <worktree>/.local/preview/tower.env     （空文件：掐断 TOWER_TG_CHAT）
  TOWER_TG_CHAT=""   TOWER_PIN_CMD=""                          （不发 TG、不刷生产置顶）
  TOWER_PREVIEW=1                                              （只放行 POST /ledger/title，不启动后台外发线程）
再加 TOWER_PIN_LOG / TOWER_BOARD_STATUS_DIR 等落到 preview 目录，跑完只用本目录里的东西。

用法：
    python3 skills/central-hub/scripts/preview_ledger_serve.py --port 8793 [--bind 127.0.0.1 ...] [--refresh-ledger]

只读快照：默认不覆盖已存在的预览台账（重启用同一份）；要重新快照加 --refresh-ledger。
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]                    # 本 worktree 根（技能脚本在 <repo>/skills/central-hub/scripts）
MAIN = Path(str(REPO).split("/.claude/worktrees/")[0])  # worktree 里截回主仓库，只用来读生产台账做快照
PREVIEW = REPO / ".local" / "preview"
MIRROR = HERE.parent / "mirror_server.py"


def snapshot_ledger(refresh=False):
    """把生产台账复制到 preview 目录。返回 (目标路径, 动作说明)。"""
    PREVIEW.mkdir(parents=True, exist_ok=True)
    src = MAIN / ".local" / "tasks.json"
    dst = PREVIEW / "tasks.json"
    if dst.exists() and not refresh:
        return dst, f"沿用已有预览台账（{dst}）"
    if not src.exists():
        raise SystemExit(f"生产台账不存在，无法快照：{src}")
    shutil.copy2(src, dst)
    return dst, f"已从生产台账快照到 {dst}"


def environment(ledger, port, binds):
    """预览进程的全部环境变量；任何一个不齐都会让标题写入被拒（见 mirror_ledger_title_api.preview_ready）。"""
    env = dict(os.environ)
    env.update({
        "TOWER_PREVIEW": "1",
        "TOWER_TASKS_FILE": str(ledger),
        "TOWER_FEATURES_FILE": str(PREVIEW / "features.json"),
        "TOWER_LOCAL_ENV": str(PREVIEW / "tower.env"),
        "TOWER_TG_CHAT": "",
        "TOWER_TG_TOKEN": "",
        "TOWER_PIN_CMD": "",
        "TOWER_PIN_LOG": str(PREVIEW / "pin-refresh.log"),
        "TOWER_BOARD_STATUS_DIR": str(PREVIEW / "board-status"),
        "TOWER_MIRROR_WEB": f"http://127.0.0.1:{port}",
        "PYTHONUNBUFFERED": "1",
    })
    (REPO / ".local").mkdir(parents=True, exist_ok=True)
    (PREVIEW / "tower.env").write_text("", encoding="utf-8")
    if not (PREVIEW / "features.json").exists():
        (PREVIEW / "features.json").write_text("{}\n", encoding="utf-8")
    return env


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8793)
    ap.add_argument("--bind", action="append")
    ap.add_argument("--refresh-ledger", action="store_true", help="重新从生产台账快照（默认沿用已有副本）")
    ap.add_argument("--print-env", action="store_true", help="只打印隔离后的关键路径，不启动服务")
    a = ap.parse_args(argv)
    ledger, action = snapshot_ledger(a.refresh_ledger)
    binds = a.bind or ["127.0.0.1", "en0"]
    env = environment(ledger, a.port, binds)
    print(f"[preview] worktree={REPO}", flush=True)
    print(f"[preview] {action}", flush=True)
    print(f"[preview] 台账={env['TOWER_TASKS_FILE']} 开关={env['TOWER_FEATURES_FILE']} 本地配置={env['TOWER_LOCAL_ENV']}", flush=True)
    extra = "；另外放行 /s/<pane>/send（演练「在等你」回车直发）" \
        if env.get("TOWER_PREVIEW_SEND", "").strip().lower() in ("1", "true") else ""
    print(f"[preview] 只放行 POST /ledger/title{extra}；TG/置顶/停放/推送/提醒 全部禁用", flush=True)
    if a.print_env:
        return 0
    os.chdir(REPO)
    os.execve(sys.executable, [sys.executable, str(MIRROR), "--port", str(a.port)] +
              sum((["--bind", b] for b in binds), []), env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
