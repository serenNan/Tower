"""draft_kick.py — 各端轮末钩子共用的「拉起写手」：ds 模式（全局开关或会话在名单里）才后台脱钩跑 draft_run，
self 模式和任何异常都直接返回，钩子不能因此变慢或失败。"""
import os
import subprocess
import sys
from pathlib import Path
from tower_app.features.web.core import fail_log

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/central-hub/scripts"  # board_status 等平铺 import 要它在 PYTHONPATH 里


def kick(sid, transcript, agent=None):
    try:
        from tower_app.features.web.core import mirror_features as features
        features.reset()
        if not features.enabled("live_progress"):
            return False
        from tower_plugins.live_progress import todo_writer_mode
        if not sid or not transcript or todo_writer_mode.writer_of(sid) != "ds":
            return False
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT), str(SCRIPTS), os.environ.get("PYTHONPATH")]))}
        if agent:
            env["TOWER_DRAFT_AGENT"] = str(agent)
        cmd = [sys.executable, "-m", "tower_plugins.live_progress.draft_run", sid, str(transcript)]
        subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                         start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        fail_log.note()
        return False
