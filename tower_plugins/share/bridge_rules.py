"""bridge_rules.py — 访客电脑连接的请求与回包规则：路径只许所选文件夹内的相对路径，密钥类文件一律不给，回包按固定形状重建。
访客页里有同一份过滤（bridge_ui），这里是服务器侧再核一次。"""
import fnmatch
import re

MAX_FILE, MAX_LIST, MAX_HITS, MAX_PATH, MAX_QUERY, MAX_LINE = 1 << 20, 500, 100, 1000, 200, 300
OPS = ("list", "search", "read")
SECRET = (".env", ".env.*", "*.env", ".envrc", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
          ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".git", ".ssh", ".aws", ".gnupg", ".kube", ".docker",
          "*.ppk", "*.keychain-db", "*.tfvars", "*.tfstate", "*.tfstate.*", ".pgpass", ".htpasswd", "credentials", "credentials*.json", ".*_history")
# 访客页只回错误代号，说明文字由这里给：不让访客的任意文字以「系统提示」的样子进 Agent
ERRORS = {"secret": "密钥、证书、.env 这类文件不开放", "big": "文件超过 1MB，请访客用上传按钮发送", "binary": "不是文本文件，请访客用上传按钮发送",
          "missing": "找不到这个文件或文件夹", "kind": "类型不对：文件和文件夹弄反了", "denied": "浏览器没有读取权限", "op": "不支持的操作"}
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class BadRequest(ValueError):
    """请求不合规，文字直接给 Agent 看。"""


def secret(path):
    return any(fnmatch.fnmatchcase(seg.lower(), pat) for seg in path.split("/") for pat in SECRET)


def clean_path(path, *, root_ok=False):
    """所选文件夹内的相对路径；根目录用 "."。不合规抛 BadRequest。"""
    if not isinstance(path, str) or len(path) > MAX_PATH or _CTRL.search(path):
        raise BadRequest("路径无效")
    if root_ok and path in ("", "."):
        return "."
    segs = path.split("/")
    if "\\" in path or re.match(r"^[A-Za-z]:", path) or any(s in ("", ".", "..") for s in segs):
        raise BadRequest("只能用所选文件夹内的相对路径，例如 子目录/文件.txt")
    if secret(path):
        raise BadRequest("密钥、证书、.env 这类文件不开放")
    return path


def request(op, args):
    """-> 发给访客页的参数字典。"""
    if op not in OPS or not isinstance(args, dict):
        raise BadRequest("不支持的操作")
    out = {"path": clean_path(args.get("path", "."), root_ok=op != "read")}
    if op == "search":
        q = args.get("query")
        if not isinstance(q, str) or not 1 <= len(q.strip()) <= MAX_QUERY or _CTRL.search(q):
            raise BadRequest(f"搜索词需 1-{MAX_QUERY} 字")
        out["query"] = q.strip()
    return out


def plain(text):
    """访客页传来的文字：去掉编不成 UTF-8 的半个代理字符，免得后面写库、写 socket 时报错。"""
    return text.encode("utf-8", "replace").decode()


def label(text, limit=200):
    """单行短文字（文件夹名、记录里的路径）：再去掉换行等控制字符。"""
    return _CTRL.sub(" ", plain(text))[:limit]


def _num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _visible(path):
    try:
        return bool(clean_path(path))
    except BadRequest:
        return False


def response(op, data):
    """访客页回传的数据按固定形状重建；形状不对抛 BadRequest。"""
    if not isinstance(data, dict):
        raise BadRequest("访客电脑返回的数据无效")
    if op == "read":
        text = data.get("text")
        if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > MAX_FILE * 3 // 2:
            raise BadRequest("访客电脑返回的数据无效或过大")
        return {"text": plain(text)}
    rows = data.get("entries" if op == "list" else "hits")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise BadRequest("访客电脑返回的数据无效")
    cut = bool(data.get("truncated"))
    if op == "list":
        ok = [{"name": plain(r["name"]), "kind": "dir" if r.get("kind") == "dir" else "file", "size": _num(r.get("size"))}
              for r in rows if isinstance(r.get("name"), str) and "/" not in r["name"] and _visible(r["name"])]
        return {"entries": ok[:MAX_LIST], "truncated": cut or len(ok) > MAX_LIST}
    ok = [{"path": plain(r["path"]), "line": _num(r.get("line")), "text": plain(str(r.get("text") or "")[:MAX_LINE])}
          for r in rows if _visible(r.get("path"))]
    return {"hits": ok[:MAX_HITS], "truncated": cut or len(ok) > MAX_HITS}
