"""下载并校验随包的 cua-driver（固定版本 + SHA256），解到 src-tauri/resources/cua/。
用法：python3 fetch_cua.py mac|windows [--from 已下载的包]。打包前跑一次；产物不进仓库。"""
import hashlib
import io
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.76.7"
BASE = f"https://github.com/trycua/cua/releases/download/cua-driver-rs-v{VERSION}/"
PKGS = {
    "mac": (f"cua-driver-rs-{VERSION}-darwin-universal-binary.tar.gz",
            "71958881656f428ef9eb868fc7ef5add47199fdfe432fb942b557714dff6a7da", ["cua-driver", "cua-cursor-theme"]),
    "windows": (f"cua-driver-rs-{VERSION}-windows-x86_64-binary.zip",
                "56dd30a79899235662e46a2d4f7f01339921391a97fa405c92775e8c75546824", ["cua-driver.exe", "cua-driver-uia.exe", "cua-cursor-theme.exe"]),
}
HERE = Path(__file__).resolve().parent
OUT = HERE / "src-tauri" / "resources" / "cua"


def main(argv):
    if not argv or argv[0] not in PKGS:
        sys.exit(__doc__)
    name, sha, keep = PKGS[argv[0]]
    if "--from" in argv:
        data = Path(argv[argv.index("--from") + 1]).read_bytes()
    else:
        print("下载", BASE + name)
        with urllib.request.urlopen(BASE + name, timeout=300) as r:
            data = r.read()
    got = hashlib.sha256(data).hexdigest()
    if got != sha:
        sys.exit(f"校验不符：{got}，应为 {sha}；已中止")
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for k in keep:
                (OUT / k).write_bytes(z.read(k))
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            for k in keep:
                (OUT / k).write_bytes(t.extractfile(k).read())
                (OUT / k).chmod(0o755)
    for f in (HERE / "licenses" / "cua-driver").iterdir():
        shutil.copy(f, OUT / f.name)
    print("已就绪：", ", ".join(sorted(p.name for p in OUT.iterdir())))


if __name__ == "__main__":
    main(sys.argv[1:])
