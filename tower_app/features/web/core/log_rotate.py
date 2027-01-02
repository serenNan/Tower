"""log_rotate.py — launchd 直接写的日志（StandardOutPath）没人轮转：服务/定时脚本启动时调一次 rotate_all()，
文件超 20MB 就复制一份到 .1（只留这一份）再原地清空。launchd 持有的是追加句柄，清空后继续写同一个文件，不用改 plist。"""
import os, shutil
from pathlib import Path

LIMIT = 20 * 1024 * 1024
NAMES = ("ipad-mirror.log", "mirror-restart.log", "workbuddy-rotate.stdout.log", "workbuddy-login.log", "cloudflared.log", "phone-bridge.log", "tunnel-watch.log", "nightly-test.log", "nightly-test.err")


def _main_repo():
    """本文件所在仓库根；在 worktree 里则截回主仓库（同 mirror_docs.main_repo，那个 import 太重）。"""
    return Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0])


def log_dir():
    return Path(os.environ.get("TOWER_LOG_DIR") or _main_repo() / ".local")


def rotate(path, limit=None):
    """超限返回 True。copytruncate：先拷到 .1，再清空原文件。
    已知取舍：拷贝到清空之间写入的行会丢；两个进程同时轮转同一文件时后到者可能用清空后的小文件盖掉 .1。
    每个文件只有一个 launchd 服务在写、ThrottleInterval 又拦着重启风暴，概率极低，接受，不加锁。"""
    path = Path(path)
    try:
        if path.stat().st_size <= (limit or LIMIT):
            return False
        shutil.copyfile(path, path.with_name(path.name + ".1"))
        with path.open("r+b") as f:
            f.truncate(0)
    except FileNotFoundError:
        return False
    return True


def rotate_all():
    # 只有 launchd 起的正式服务（label com.tower.*）才轮转；终端手动起的预览不动线上日志。
    if not os.environ.get("XPC_SERVICE_NAME", "").startswith("com.tower."):
        return
    for name in NAMES:
        try:
            rotate(log_dir() / name)
        except OSError:
            pass  # 轮转是顺手活，失败不能拖垮服务启动
