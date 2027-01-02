#!/usr/bin/env python3
"""ios_reinstall.py — Tower iOS App 免费个人团队签名 7 天过期，到期前换新签名重装。

取所有 physical、已配对的 iPhone/iPad；手机上那份签名 3 天内到期、或没记过到期日才装。
重装本身不续期，构建前先让 Xcode 换新签名（见 ios_signing）；换不到就用旧的照装，快到期时推 Bark。
都不需要装就直接退出（不构建）。失败经通知插件推手机，成功不推。

环境变量（调用时读）：TOWER_REPO（构建仓库，默认主树）、
TOWER_IOS_REINSTALL_STATE（状态文件，默认 <repo>/.local/ios-reinstall.json）。
本机配置 .local/tower.env：TOWER_IOS_TEAM（开发团队号）、TOWER_IOS_BUNDLE_ID（App 包名），缺了直接报失败。
参数：--dry-run 只打印；--force 不看到期日，现在就装。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根
from tower_app.features.web.core import mirror_plugins, safe_save  # noqa: E402
from tower_plugins.ios_build import ios_signing as signing, ios_voice_model  # noqa: E402
import argparse, fcntl, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_REPO = str(HERE.parents[1]).split("/.claude/worktrees/")[0]  # 主仓库根；worktree 里截回主仓库
from tower_app import local_config  # noqa: E402
TEAM = local_config.get("TOWER_IOS_TEAM") or ""
_BUNDLE = local_config.get("TOWER_IOS_BUNDLE_ID") or ""
APP_ID = f"{TEAM}.{_BUNDLE}"
DAY = 86400
RENEW_BEFORE = 3 * DAY  # 手机上那份剩这么久就重装：每晚一次，留三次机会
STALE = 6 * DAY         # 本机签名剩不到这么久才换新的，一天内反复重装不重复找苹果要
REUSE_WINDOW = 900      # 15 分钟内刚编好的有效产物，单台续签时直接复用免重复编译
BUSY = 75               # 另一个正在装，没跑
BUILD_TIMEOUT = 3600
CMD_TIMEOUT = 300


def repo_dir():
    return Path(os.environ.get("TOWER_REPO") or DEFAULT_REPO)


def state_path():
    env = os.environ.get("TOWER_IOS_REINSTALL_STATE")
    return Path(env) if env else repo_dir() / ".local" / "ios-reinstall.json"


def derived_dir():
    return Path(tempfile.gettempdir()) / "tower-ios-reinstall-dd"


def load_state():
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    safe_save.write(state_path(), json.dumps(state, ensure_ascii=False, indent=2))


def _sync_device_meta(state, devices):
    """把本机 devicectl 读到的设备名/型号同步进 state['devices']，不覆写已有状态与到期日。"""
    devs = state.setdefault("devices", {})
    changed = False
    for d in devices:
        udid = d["udid"]
        cur = devs.get(udid)
        if not isinstance(cur, dict):
            cur = {}
            devs[udid] = cur
            changed = True
        if d.get("name") and cur.get("name") != d["name"]:
            cur["name"] = d["name"]
            changed = True
        if d.get("product") and cur.get("product") != d["product"]:
            cur["product"] = d["product"]
            changed = True
        if udid in state and isinstance(state[udid], (int, float)) and not cur.get("last_ok_at"):
            cur["last_ok_at"] = state[udid]
            changed = True
        exp = (state.get("expires") or {}).get(udid)
        if exp and not cur.get("expires_at"):
            cur["expires_at"] = exp
            changed = True
    return changed


def _record_device(state, device, status, error="", expires=None, ok_at=None):
    """独立记录单台设备的续签结果；失败时不抹掉它原本的成功时间与到期日。"""
    udid = device["udid"]
    now = time.time()
    devs = state.setdefault("devices", {})
    cur = devs.get(udid) if isinstance(devs.get(udid), dict) else {}
    cur.update({
        "name": device.get("name") or cur.get("name") or udid,
        "status": status,
        "error": error[:200] if error else "",
        "updated_at": now,
    })
    if device.get("product"):
        cur["product"] = device["product"]
    if ok_at is not None:
        cur["last_ok_at"] = ok_at
    if expires is not None:
        cur["expires_at"] = expires
    devs[udid] = cur


def reusable_app():
    """检查是否有近期刚编好且签名足够新的产物，避免给多台设备逐台续签时重复编译。"""
    app = derived_dir() / "Build" / "Products" / "Debug-iphoneos" / "TowerMirror.app"
    try:
        if not app.is_dir():
            return None, None
        age = time.time() - app.stat().st_mtime
        if age < 0 or age > REUSE_WINDOW:
            return None, None
    except OSError:
        return None, None
    expires = signing.app_expiry(app)
    if not expires or expires - time.time() <= STALE or not signing.has_address(app):
        return None, None
    return app, expires


def parse_devices(data):
    """devicectl JSON -> [{udid,name}]，只留 physical、paired 的 iPhone/iPad。"""
    out = []
    for d in (data.get("result") or {}).get("devices") or []:
        hw = d.get("hardwareProperties") or {}
        conn = d.get("connectionProperties") or {}
        if hw.get("reality") != "physical" or hw.get("deviceType") not in ("iPhone", "iPad"):
            continue
        if conn.get("pairingState") != "paired":
            continue
        udid = hw.get("udid") or d.get("identifier")
        if udid:
            name = (d.get("deviceProperties") or {}).get("name") or udid
            out.append({"udid": udid, "name": name, "product": hw.get("productType")})
    return out


def list_devices():
    """返回设备列表；列不出来返回 None（不是空列表）。"""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "devices.json"
            r = subprocess.run(["xcrun", "devicectl", "list", "devices", "--json-output", str(out)],
                               capture_output=True, text=True, timeout=CMD_TIMEOUT)
            if r.returncode != 0:
                return None
            return parse_devices(json.loads(out.read_text(encoding="utf-8")))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def log(text, out=None):
    print(f"{time.strftime('%F %T')} [{os.getpid()}] {text}", file=out or sys.stdout, flush=True)


def expires_at(state, udid):
    """手机上那份签名的到期时间戳；旧记录没记过，返回 None。"""
    return (state.get("expires") or {}).get(udid)


def is_due(state, udid, force=False, now=None):
    expires = expires_at(state, udid)
    return force or expires is None or expires - (now or time.time()) <= RENEW_BEFORE


def clock(ts):
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


def last_text(state, udid):
    if not state.get(udid):
        return "无成功记录"
    expires = expires_at(state, udid)
    return f"上次成功 {int((time.time() - state[udid]) / DAY)} 天前" + (f"，{clock(expires)} 到期" if expires else "")


def fail(device, step, detail, state):
    """推 Bark：哪台、哪步、上次成功几天前。detail 只放输出尾部，不含 key。"""
    name = device["name"] if device else "全部设备"
    last = last_text(state, device["udid"]) if device else ""
    text = f"{name} {step}失败，{last}。{detail}".strip()[:300]
    if not mirror_plugins.tell("notify", {"kind": "ios_build", "title": "iOS 重签重装失败", "body": text, "source": "ios_build", "sync": True}):
        text += "（没推到手机）"
    log(text, sys.stderr)


def why(stdout, stderr):
    """构建失败的原因：先报 error 那几行，没有再取输出尾巴。"""
    lines = f"{stdout}\n{stderr}".splitlines()
    errors = dict.fromkeys(re.sub(r"^\s*(/[^:]*/)?", "", line) for line in lines if "error:" in line)  # 去掉长目录和重复的
    return " ".join(errors)[:200] or (stderr or stdout)[-120:].replace("\n", " ")


def bring_config(repo):
    """地址写在不进仓库的本机配置里；从 worktree 构建时缺了就从主仓库带过来。"""
    own, main = (Path(root) / "ios" / "TowerMirror" / "Local.xcconfig" for root in (repo, DEFAULT_REPO))
    if not own.exists() and main.exists():
        shutil.copy2(main, own)
        log("构建目录缺本机地址配置，已从主仓库带过来")


def make_project(repo):
    """-> (工程名, 原因)。本机有附加源码就带上；生成失败不退回不带的那份，免得手机上的功能悄悄少了。"""
    env = {**os.environ, "PATH": f"/opt/homebrew/bin:/usr/local/bin:{os.environ.get('PATH', '/usr/bin:/bin')}",
           "TOWER_IOS_EXTRAS": local_config.get("TOWER_IOS_EXTRAS") or ""}
    try:
        r = subprocess.run(["sh", "Scripts/project.sh"], cwd=repo / "ios" / "TowerMirror", env=env,
                           capture_output=True, text=True, timeout=CMD_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"生成工程失败 {e}"[-120:]
    name = (r.stdout.split() or [""])[-1]
    if r.returncode or not name.endswith(".xcodeproj"):
        return None, f"生成工程失败 {(r.stderr or r.stdout)[-100:]}".replace("\n", " ")
    log(f"用工程 {name}")
    return name, ""


def build(repo):
    bring_config(repo)
    project, detail = make_project(repo)
    if not project:
        return None, detail
    cmd = ["xcodebuild", "-project", project, "-scheme", "TowerMirror",
           "-destination", "generic/platform=iOS", "-configuration", "Debug",
           "-derivedDataPath", str(derived_dir()), "-jobs", "2", "-allowProvisioningUpdates",
           f"DEVELOPMENT_TEAM={TEAM}", "SWIFT_OPTIMIZATION_LEVEL=-O", "build"]  # 手机上跑听写模型，不优化会慢好几倍
    try:
        r = subprocess.run(cmd, cwd=repo / "ios" / "TowerMirror", capture_output=True,
                           text=True, timeout=BUILD_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)[-120:]
    if r.returncode != 0:
        return None, why(r.stdout, r.stderr)
    return derived_dir() / "Build" / "Products" / "Debug-iphoneos" / "TowerMirror.app", ""


def build_renewed(repo):
    """换新签名再构建，返回 (app, 原因)；app 有、原因也有 = 没换到新签名，用旧的编成了。"""
    away = state_path().with_name("ios-profiles-aside")
    log(f"构建开始，旧签名先挪到 {away}")
    try:
        log(f"挪开 {signing.set_aside(APP_ID, time.time() + STALE, away)} 份")
        app, detail = build(repo)
    finally:
        stuck = signing.put_back(away)
    if app is None and stuck:  # 断网、Xcode 账号掉登录：旧签名还能用就照旧装
        log(f"没换到新签名 {stuck}，改用旧签名重编：{detail}")
        app, again = build(repo)
        detail = detail if app else again
    return app, detail


def install(udid, app):
    try:
        r = subprocess.run(["xcrun", "devicectl", "device", "install", "app", "--device", udid, str(app)],
                           capture_output=True, text=True, timeout=CMD_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)[-120:]
    return r.returncode == 0, (r.stderr or r.stdout)[-120:].replace("\n", " ")


def run(dry_run=False, force=False, device=None):
    state = load_state()
    if not (TEAM and _BUNDLE):  # 空着去签会装不上，还会以为续过了
        fail(None, "读签名配置", "本机配置里没写 TOWER_IOS_TEAM 或 TOWER_IOS_BUNDLE_ID", state)
        return 1
    devices = list_devices()
    if devices is None:
        fail(None, "列设备", "devicectl 取不到设备列表", state)
        return 1
    if not dry_run and _sync_device_meta(state, devices):
        save_state(state)
    if device:
        picked = [d for d in devices if d["udid"] == device]
        if not picked:
            cur_name = ((state.get("devices") or {}).get(device) or {}).get("name") or device
            ghost = {"udid": device, "name": cur_name}
            msg = "设备未连接或未配对，请确认手机解锁并连上电脑或同一局域网"
            if not dry_run:
                _record_device(state, ghost, "failed", error=msg)
                save_state(state)
                fail(ghost, "连接", msg, state)
            else:
                print(f"找不到设备 {cur_name}（{device}）")
            return 1
        due = [d for d in picked if is_due(state, d["udid"], force)]
    else:
        due = [d for d in devices if is_due(state, d["udid"], force)]
    if dry_run:
        for d in due:
            print(f"会装 {d['name']} {d['udid']}（{last_text(state, d['udid'])}）")
        if not due:
            print("无需安装")
        return 0
    if not due:
        log("不用装：" + "；".join(f"{d['name']} {last_text(state, d['udid'])}" for d in devices))
        return 0
    with state_path().with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("另一个正在装，这次不跑", sys.stderr)
            return BUSY
        done = []
        rc = build_and_install(due, state, done, reuse=bool(device))
    for d in done:      # 都装完、放开锁了再送，拷得慢也不耽误续签；没送成听写照旧用电脑，不算装机失败
        log(f"{d['name']} {ios_voice_model.send(d['udid'], d.get('product'))[1]}")
    return rc


def build_and_install(due, state, done, reuse=False):
    app, expires, not_renewed = None, None, ""
    if reuse:
        app, expires = reusable_app()
        if app and expires:
            log(f"复用近期构建产物，签名 {clock(expires)} 到期")
    if not (app and expires):
        app, not_renewed = build_renewed(repo_dir())
        expires = app and signing.app_expiry(app)
        if not expires:
            err = "编好的 App 里读不到签名到期日" if app else not_renewed
            for d in due:
                _record_device(state, d, "failed", error=err)
                fail(d, "构建", err, state)
            save_state(state)
            return 1
        if not signing.has_address(app):
            err = "编好的 App 里没有电脑地址，没装：构建目录缺 Local.xcconfig"
            for d in due:
                _record_device(state, d, "failed", error=err)
                fail(d, "构建", err, state)
            save_state(state)
            return 1
        log(f"构建好了，签名 {clock(expires)} 到期")
    rc = 0
    for d in due:
        _record_device(state, d, "running")
        save_state(state)
        ok, detail = install(d["udid"], app)
        if ok:
            now = time.time()
            state[d["udid"]] = now
            state.setdefault("expires", {})[d["udid"]] = expires
            if expires - now <= RENEW_BEFORE:
                err = f"App 已装上，但没换到新签名。{not_renewed}".strip()
                _record_device(state, d, "failed", error=err, expires=expires, ok_at=now)
                save_state(state)
                log(f"{d['name']} 装好了，但未换到新签名")
                done.append(d)
                fail(d, "续签", err, state)
                rc = 1
            else:
                _record_device(state, d, "ok", error="", expires=expires, ok_at=now)
                save_state(state)
                log(f"{d['name']} 装好了")
                done.append(d)
        else:
            _record_device(state, d, "failed", error=detail or "安装失败")
            save_state(state)
            fail(d, "安装", detail, state)
            rc = 1
    if len(due) > 1:
        log(f"本次续签汇总：{len(done)}/{len(due)} 台成功")
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--device", default="", help="只续签指定 UDID 的单台设备")
    a = ap.parse_args(argv)
    return run(a.dry_run, a.force, device=a.device or None)


if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
