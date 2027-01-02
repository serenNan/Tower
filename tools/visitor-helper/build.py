"""出访客助手安装包与便携版：python3 build.py mac|windows|mac-portable|windows-portable。
信任的 Tower 域名取本机分享公网地址（或环境变量 TOWER_HELPER_HOSTS，逗号分隔），编进程序；只有这些域名能唤起/配对。
安装版更新包签名私钥取 TOWER_HELPER_SIGN_KEY（默认 <主仓库>/.local/visitor-helper-updater.key，不进仓库）；
便携版不启用程序内自动更新、无需签名私钥；产物统一放进主仓库 .local/dist/，下载页自动展示。"""
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent


def hosts():
    if os.environ.get("TOWER_HELPER_HOSTS"):
        return os.environ["TOWER_HELPER_HOSTS"]
    sys.path.insert(0, str(HERE.parents[1]))
    from tower_plugins.share.public_url import base_url
    host = urlsplit(base_url()).netloc
    if not host:
        sys.exit("没有分享公网地址；请设置 TOWER_HELPER_HOSTS")
    return host


def sign_key():
    p = Path(os.environ.get("TOWER_HELPER_SIGN_KEY") or str(HERE.parents[1]).split("/.claude/worktrees/")[0] + "/.local/visitor-helper-updater.key")
    if not p.is_file():
        sys.exit(f"缺更新签名私钥：{p}（丢了就只能让访客手动重装一次带新公钥的版本）")
    return p.read_text().strip()


def main(argv):
    if not argv or argv[0] not in ("mac", "windows", "mac-portable", "windows-portable"):
        sys.exit(__doc__)
    target = argv[0]
    portable = target.endswith("-portable")
    platform = target.split("-")[0]
    subprocess.run([sys.executable, str(HERE / "fetch_cua.py"), platform, *argv[1:]], check=True)
    env = {**os.environ, "TOWER_HELPER_HOSTS": hosts()}
    if portable:
        env["TOWER_HELPER_PORTABLE"] = "1"
    else:
        env["TAURI_SIGNING_PRIVATE_KEY"] = sign_key()
        env["TAURI_SIGNING_PRIVATE_KEY_PASSWORD"] = ""
    print("信任域名：", env["TOWER_HELPER_HOSTS"], "（便携版）" if portable else "（安装版）")
    npx = "npx.cmd" if os.name == "nt" else "npx"
    cmd = [npx, "tauri", "build"]
    if portable:
        cmd += ["--config", '{"bundle":{"createUpdaterArtifacts":false}}']
    if target == "mac-portable":
        cmd += ["--bundles", "app"]
    elif target == "windows-portable":
        cmd += ["--no-bundle"]
    subprocess.run(cmd, cwd=HERE, env=env, check=True)
    publish(target)


def publish(kind):
    """把安装包/便携包、更新包和签名按「名字_版本_架构」放进 .local/dist（Windows 上出包时放本机 dist，再拷回 Tower 那台）。"""
    import json
    import shutil
    ver = json.loads((HERE / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))["version"]
    release = HERE / "src-tauri" / "target" / "release"
    out = release / "bundle"
    dist = Path(str(HERE.parents[1]).split("/.claude/worktrees/")[0]) / ".local" / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    if kind == "mac-portable":
        apps = list((out / "macos").glob("*.app"))
        if not apps:
            sys.exit(f"未找到编译产物：{out / 'macos'}/*.app")
        name = f"Tower 访客助手_便携版_{ver}_aarch64-portable.zip"
        dest = dist / name
        if dest.exists():
            dest.unlink()
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(apps[0]), str(dest)], check=True)
        print("已放进下载目录：", name)
        return
    if kind == "windows-portable":
        exes = [p for p in release.glob("*.exe") if not p.name.endswith("-setup.exe")]
        if not exes:
            sys.exit(f"未找到编译产物：{release}/*.exe")
        name = f"Tower 访客助手_便携版_{ver}_x64-portable.exe"
        shutil.copy2(exes[0], dist / name)
        print("已放进下载目录：", name)
        return
    if kind == "mac":
        pairs = [(p, p.name) for p in (out / "dmg").glob(f"*_{ver}_*.dmg")]
        pairs += [(p, p.name.replace(".app.tar.gz", f"_{ver}_aarch64.app.tar.gz")) for p in (out / "macos").glob("*.app.tar.gz*")]
    else:
        pairs = [(p, p.name) for p in (out / "nsis").glob(f"*_{ver}_*-setup.exe*")]
    for src, name in pairs:
        shutil.copy2(src, dist / name)
        print("已放进下载目录：", name)


if __name__ == "__main__":
    main(sys.argv[1:])
