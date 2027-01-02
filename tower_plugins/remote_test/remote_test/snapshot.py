"""仅同步明确选择的 Python 源码；归档按内容隔离。"""
import hashlib
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath

from .manifest_paths import name as safe_name

MAX_BYTES = 64 * 1024 * 1024


def source_name(value):
    safe_name(value)
    parts = PurePosixPath(value).parts
    if (not parts or "\\" in value or value.startswith("/") or
            any(not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", p)
                or p in {"..", "."} for p in parts)):
        raise ValueError("源码必须是仓库内不含隐藏目录的相对路径")
    return PurePosixPath(value)


def test_name(value):
    if "::" in value:
        path, *selectors = value.split("::")
        source_name(path)
        if not path.endswith(".py") or not selectors or any(
                not item or any(ord(char) < 32 for char in item) for item in selectors):
            raise ValueError("pytest nodeid 必须是 .py 路径及非空选择器")
        return value
    if value.endswith(".py"):
        source_name(value)
        return value
    if not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", value, re.ASCII):
        raise ValueError("测试名必须是模块名或 pytest nodeid")
    return value


def pack(root, sources, output):
    root = Path(root).resolve()
    files = set()
    for item in sources:
        path = root / str(source_name(item))
        if not path.exists():
            raise ValueError(f"源码不存在: {item}")
        candidates = path.rglob("*.py") if path.is_dir() else [path]
        for file in candidates:
            rel = file.relative_to(root)
            if file.suffix != ".py" or any(p.startswith(".") for p in rel.parts):
                continue
            if any((root / Path(*rel.parts[:i])).is_symlink()
                   for i in range(1, len(rel.parts) + 1)):
                continue
            if not file.resolve().is_relative_to(root):
                raise ValueError("源码路径越界")
            source_name(rel.as_posix())
            files.add(file)
    if not files or sum(p.stat().st_size for p in files) > MAX_BYTES:
        raise ValueError("源码为空或超过 64 MiB")
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for file in sorted(files):
            info = zipfile.ZipInfo(file.relative_to(root).as_posix(), (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, file.read_bytes())
    return Path(output), hashlib.sha256(Path(output).read_bytes()).hexdigest()


def unpack(archive, dest):
    dest = Path(dest).resolve()
    with zipfile.ZipFile(archive) as z:
        names = [i.filename.casefold() for i in z.infolist()]
        if len(names) > 10000 or len(names) != len(set(names)):
            raise ValueError("归档文件数量或名称冲突")
        if Path(archive).stat().st_size > MAX_BYTES:
            raise ValueError("压缩包超过 64 MiB")
        if sum(i.file_size for i in z.infolist()) > MAX_BYTES:
            raise ValueError("归档超过 64 MiB")
        for info in z.infolist():
            source_name(info.filename)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode) or not (dest / info.filename).resolve().is_relative_to(dest):
                raise ValueError("归档路径越界")
            if not info.filename.endswith(".py"):
                raise ValueError("归档只能包含 Python 源码")
        z.extractall(dest)
