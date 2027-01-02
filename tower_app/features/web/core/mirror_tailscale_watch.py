"""launchd 旧模块路径转接：实际实现在 tower_plugins/remote_link/mirror_tailscale_watch.py。
常驻任务在插件关掉或文件夹不在时原地等待，不退出（避免 launchd 反复拉起刷屏）。"""
import signal
import sys
import time

from tower_app.features.web.core import fail_log, mirror_features

try:
    import tower_plugins.remote_link.mirror_tailscale_watch as _impl
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.remote_link", "tower_plugins.remote_link.mirror_tailscale_watch"):
        raise
    _impl = None

if _impl is not None and __name__ != "__main__":
    sys.modules[__name__] = _impl
    from tower_plugins.remote_link.mirror_tailscale_watch import *  # noqa: F401,F403


def _wait_until_enabled():
    while True:
        if mirror_features.enabled("remote_link"):
            try:
                import tower_plugins.remote_link.mirror_tailscale_watch as impl
                return impl
            except ModuleNotFoundError as exc:
                if exc.name not in ("tower_plugins", "tower_plugins.remote_link", "tower_plugins.remote_link.mirror_tailscale_watch"):
                    raise
        time.sleep(30)


if __name__ == "__main__":
    fail_log.watch("Tailscale 守护")
    while True:
        rc = _wait_until_enabled().main()
        if mirror_features.enabled("remote_link"):  # 不是因为插件被关才停的：照常退出，由 launchd 处理
            sys.exit(rc)
        for sig in (signal.SIGTERM, signal.SIGINT):  # 刚才那轮装的处理器只会喊停它自己，等着的时候要能被直接停掉
            signal.signal(sig, signal.SIG_DFL)
