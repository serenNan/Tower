"""ios_signing.py — 苹果免费签名的真实到期日，以及让 Xcode 提前换新的。

免费签名从签发起管 7 天，重装不会续：Xcode 手里那份没过期就一直接着用，到期日不变。
要提前续，得先把旧的挪开，它编译时找不到才会向苹果要新的；要不到再把旧的放回去。
环境变量（调用时读）：TOWER_IOS_PROFILES（Xcode 放签名文件的目录，测试用）。
"""
import os
import plistlib
import shutil
from datetime import timezone
from pathlib import Path
from xml.parsers.expat import ExpatError


def cache_dir():
    env = os.environ.get("TOWER_IOS_PROFILES")
    return Path(env) if env else Path.home() / "Library/Developer/Xcode/UserData/Provisioning Profiles"


def read(path):
    """一份签名文件 -> (归谁, 到期时间戳)；读不出来返回 None。明文 plist 裹在二进制外壳里，直接截出来。"""
    try:
        raw = Path(path).read_bytes()
        info = plistlib.loads(raw[raw.index(b"<?xml"):raw.index(b"</plist>") + len(b"</plist>")])
        return info["Entitlements"]["application-identifier"], info["ExpirationDate"].replace(tzinfo=timezone.utc).timestamp()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ExpatError):
        return None


def app_expiry(app):
    """编好的 App 哪天打不开：主程序和各扩展里最早到期的那份；没有签名或有一份读不出就返回 None。"""
    found = [read(p) for p in Path(app).rglob("embedded.mobileprovision")]
    return min(expires for _, expires in found) if found and all(found) else None


def has_address(app):
    """编好的 App 里带没带电脑地址：地址在不进仓库的本机配置里，worktree 里缺了照样编得过，装上就连不到电脑。"""
    try:
        return bool(plistlib.loads((Path(app) / "Info.plist").read_bytes()).get("TowerDefaultServers", "").strip())
    except (OSError, ValueError, plistlib.InvalidFileException, ExpatError):
        return False


def _ours(app_id):
    for path in sorted(cache_dir().glob("*.mobileprovision")):
        info = read(path)
        if info and (info[0] == app_id or info[0].startswith(app_id + ".")):
            yield path, *info


def set_aside(app_id, before, away):
    """把本 App（含扩展）在 before 之前到期的签名挪进 away，返回挪了几份；编完要调 put_back。

    away 要固定：上次编到一半被杀掉、没来得及放回的，这里先找回来。
    """
    put_back(away)
    old = [path for path, _, expires in _ours(app_id) if expires < before]
    Path(away).mkdir(parents=True, exist_ok=True)
    for path in old:
        shutil.move(path, Path(away) / path.name)
    return len(old)


def put_back(away):
    """有了更晚到期的新签名就丢掉旧的，没有就放回去；返回没换到新签名的归属。"""
    stuck = []
    for old in sorted(Path(away).glob("*.mobileprovision")):
        info = read(old)
        if not info:  # 坏掉的放回去也没用
            old.unlink()
            continue
        owner, expires = info
        if any(who == owner and until > expires for _, who, until in _ours(owner)):
            old.unlink()
            continue
        stuck.append(owner)
        shutil.move(old, cache_dir() / old.name)
    return stuck
