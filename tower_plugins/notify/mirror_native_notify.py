"""镜像后台线程使用 Tower 的无窗口通知模式；不依赖 App 正在运行。"""
import json
import os
import plistlib
import subprocess
from pathlib import Path


def _executable(version_key="TowerReminderNotifyVersion"):
    # 只信任用户安装的固定 bundle；不从待办、请求或 PATH 获取可执行文件。
    app = Path.home() / "Applications/Tower.app"
    binary = app / "Contents/MacOS/Tower"
    try:
        with (app / "Contents/Info.plist").open("rb") as stream:
            info = plistlib.load(stream)
        if not isinstance(info, dict) or info.get("CFBundleIdentifier") != "com.serennan.towermirror" or info.get(version_key) != 1:
            return None  # 旧版不能识别辅助模式，绝不误启动它的主窗口。
        return binary if binary.is_file() and os.access(binary, os.X_OK) else None
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


def notify(item):
    """成功须收到新 App 的投递回执；旧 App、拒绝权限、超时均返回 False。"""
    binary = _executable()
    if binary is None:
        return False
    try:
        result = subprocess.run(
            [str(binary), "--reminder-notify", json.dumps(item, ensure_ascii=False)],
            capture_output=True, text=True, timeout=10, check=False,
        )
        receipt = f"tower-reminder-posted:{item['id']}"
        return result.returncode == 0 and receipt in result.stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired, KeyError, TypeError, ValueError):
        return False
