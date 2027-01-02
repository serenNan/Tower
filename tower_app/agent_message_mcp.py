"""旧路径转接：转发到 tower_plugins.messages.mcp_entry；插件不在时提示并退出 1。"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tower_app.mcp_identity import (  # noqa: F401
    HOST_AGENTS,
    RUNTIMES,
    SESSION_ARGS,
    _env_after_argv,
    _is_host,
    _ps_argv,
    _ps_command,
    _ps_env,
    host_pane_id,
    pane_env,
    parent_session_id,
    resolve_session,
)

try:
    import tower_plugins.messages.mcp_entry as _real
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.messages", "tower_plugins.messages.mcp_entry"):
        raise
    _real = None

if _real is not None:
    from tower_plugins.messages.mcp_entry import *  # noqa: F401,F403
else:
    def main(argv=None):
        print("会话互发消息插件没装/没打开，什么都没做", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
