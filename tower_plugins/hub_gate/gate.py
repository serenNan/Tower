"""gate.py — 钩子里的那一小段：这个会话是总管，就看一眼它这一步，命中就记一行。现在只记录、不拦。

挂在现成的全局守卫（share/guard/hook.py）里，不再另装钩子。名单由看板服务写在 <主仓库>/.local/hub-gate/<会话号>，
不在名单里的会话只多查一次文件在不在。这里出任何错都放行：宁可漏记，不能把总管卡住。"""
import os
import re
import time
from pathlib import Path

LOG_MAX = 1 << 20
_SID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")


def home():
    root = Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0])
    return Path(os.environ.get("TOWER_HUB_GATE_DIR") or root / ".local/hub-gate")


def log(*cells):
    """一行一步：时间、谁、工具、类别、对象。对象只有文件名或命令名，不写整条命令。"""
    path = home() / "gate.log"
    if path.exists() and path.stat().st_size > LOG_MAX:
        os.replace(path, path.with_suffix(".log.1"))
    with path.open("a", encoding="utf-8") as out:
        out.write("\t".join([time.strftime("%Y-%m-%d %H:%M:%S"), *(re.sub(r"\s+", " ", str(c))[:160] for c in cells)]) + "\n")


def check(event):
    """event 是 Claude 钩子格式；没有返回值，谁也不拦。"""
    try:
        sid = str(event.get("session_id") or "")
        if not _SID.match(sid) or not (home() / sid).is_file():
            return
        from tower_plugins.hub_gate import policy
        hit = policy.judge(event.get("tool_name"), event.get("tool_input"), str(event.get("cwd") or ""))
        if hit:
            log((home() / sid).read_text(encoding="utf-8").strip(), event.get("tool_name"), hit[0], os.path.basename(hit[1]))
    except Exception as exc:  # noqa: BLE001  出错一律放行，记一行方便查
        try:
            log("-", "-", "出错", type(exc).__name__)
        except OSError:
            pass
