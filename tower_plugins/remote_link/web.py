"""外网连接插件状态接口：GET /remote-link/status。"""
import json
import subprocess

from tower_app.plugin_api import JSON, Reply
from tower_plugins.remote_link import hooks, mirror_tunnel_watch as watch


def _cloudflared_running():
    try:
        return subprocess.run(["pgrep", "-x", "cloudflared"], capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def status_get(_req):
    base = hooks.public_base()
    named = bool(watch.named_tunnel_config())
    running = _cloudflared_running()
    return Reply(json.dumps({
        "online": bool(base) and running,
        "base_url": base,
        "mode": "named" if named else "quick",
        "cloudflared": running,
    }, ensure_ascii=False), 200, JSON)
