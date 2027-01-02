"""public_url.py — 分享链接的公网基础地址与在线状态。
优先级：环境变量 TOWER_SHARE_PUBLIC_BASE（测试/临时覆盖）> 命名隧道固定域名 > .local/tunnel-url。
在线 = 有公网地址且 cloudflared 在跑（覆盖变量存在时只看地址非空）。"""
import os
import subprocess

from tower_app.features.web.core import mirror_plugins


def base_url():
    env = os.environ.get("TOWER_SHARE_PUBLIC_BASE")
    if env is not None:
        return env.strip().rstrip("/")
    return (mirror_plugins.ask("remote.public_base", default="", safe=True) or "").rstrip("/")


def cloudflared_running():
    try:
        return subprocess.run(["pgrep", "-x", "cloudflared"], capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def status():
    """-> {"online": bool, "base_url": str, "warning": str}"""
    base = base_url()
    if not base:
        return {"online": False, "base_url": "", "warning": "没有配置公网地址，分享链接只能在内网打开"}
    if "TOWER_SHARE_PUBLIC_BASE" not in os.environ and not cloudflared_running():
        return {"online": False, "base_url": base, "warning": "公网隧道未运行，外部访客暂时打不开链接"}
    return {"online": True, "base_url": base, "warning": ""}


def share_url(base, token):
    return f"{base.rstrip('/')}/share/{token}"
