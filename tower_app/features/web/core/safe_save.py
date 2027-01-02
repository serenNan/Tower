"""safe_save.py — 全仓库共用的整份保存：先写同目录的临时文件再替换，读的人只会看到旧的或新的，看不到写一半的。

失败时旧文件不动、临时文件删掉，异常照抛，由调用方决定怎么办。只用标准库，哪儿都能引用。
要「读出来改完再写回」的，锁由调用方自己加，这里只管写这一下。
"""
import os
import stat
import tempfile
from pathlib import Path


def write(path, data, *, mode=None, sync=False):
    """data 是字符串或字节。mode 不给就沿用原文件的权限，新文件只有本人可读写；sync=True 断电也不丢（慢，只给要紧的文件用）。"""
    path = Path(path)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        try:
            now = path.lstat().st_mode
            mode = stat.S_IMODE(now) if stat.S_ISREG(now) else 0o600  # 链接会被换成普通文件，别沿用它指向的权限
        except FileNotFoundError:
            mode = 0o600
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name[:40]}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            os.chmod(tmp, mode)
            if sync:
                out.flush()
                os.fsync(out.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
