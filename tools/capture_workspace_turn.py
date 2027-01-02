"""由宿主 UserPromptSubmit / Stop 启动，主工作树与非 Tower 终端跳过。"""
import json
import logging
import logging.handlers
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "skills/central-hub/scripts")]


def main():
    if not os.environ.get("HERDR_PANE_ID") or sys.argv[1:] not in (["start"], ["stop"]):
        return
    os.umask(0o077)
    from tower_app.features.web.core import mirror_features
    if not mirror_features.enabled("git_changes"):
        return
    try:
        from tower_plugins.git_changes.workspace_turn_hooks import handle
    except ModuleNotFoundError as error:
        if error.name in ("tower_plugins", "tower_plugins.git_changes", "tower_plugins.git_changes.workspace_turn_hooks"):
            return
        raise
    try:
        data = json.loads(sys.stdin.buffer.read(4 * 1024 * 1024))
        if isinstance(data, dict):
            handle(sys.argv[1], data)
    except Exception as error:
        # 宿主继续正常回答。仅记录步骤和错误类型，排障不落命令正文。
        from tower_app.local_config import env_file
        folder = env_file().parent
        folder.mkdir(exist_ok=True, parents=True)
        handler = logging.handlers.RotatingFileHandler(folder / "workspace-turn.log", maxBytes=512000,
                                                      backupCount=1)
        try:
            handler.emit(logging.LogRecord("workspace-turn", logging.WARNING, __file__, 0,
                         "%s %s failed: %s", (time.strftime("%F %T"), sys.argv[1], type(error).__name__), None))
        finally:
            handler.close()


if __name__ == "__main__":
    main()
